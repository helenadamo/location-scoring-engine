"""
standardize.py — limpeza e padronização dos datasets brutos.

Cada dataset PBH tem encoding/separador/colunas próprios (declarados em
`config.PBH_CSV_SCHEMAS`). Aqui carregamos o CSV, renomeamos colunas para
nomes canônicos snake_case, reprojetamos para EPSG:31983 e salvamos em
data/processed/ (parquet para qualquer coisa usada em sjoin).
"""
from __future__ import annotations

import logging
import re
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))

from config import (
    CRS_GEO,
    CRS_PROJ,
    DATA_PROCESSED,
    PBH_CSV_SCHEMAS,
    PROCESSED_SCHEMAS,
    RAW_DIRS,
)
from utils import (
    find_file,
    load_geodataframe,
    load_pbh_csv,
    save_geojson,
    save_parquet,
    setup_logging,
    validate_columns,
)

logger = logging.getLogger(__name__)
DATA_PROCESSED.mkdir(parents=True, exist_ok=True)

_CNAE_RE = re.compile(r"\D")


def _norm_cnae(val) -> str | None:
    if val is None or pd.isna(val):
        return None
    s = _CNAE_RE.sub("", str(val))
    if not s:
        return None
    return s.zfill(7)[:7]


def _norm_text(val) -> str | None:
    if val is None or pd.isna(val):
        return None
    s = str(val).strip()
    return s if s and s.lower() not in ("nan", "none", "null") else None


def _to_int(val) -> int:
    try:
        if val is None or pd.isna(val):
            return 0
        return int(float(str(val).replace(",", ".")))
    except (ValueError, TypeError):
        return 0


def _to_num(val) -> float:
    try:
        if val is None or pd.isna(val):
            return 0.0
        return float(str(val).replace(",", "."))
    except (ValueError, TypeError):
        return 0.0


def _ensure_proj(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    if gdf.crs is None:
        gdf = gdf.set_crs(CRS_PROJ)
    elif str(gdf.crs).upper() != CRS_PROJ.upper():
        try:
            gdf = gdf.to_crs(CRS_PROJ)
        except Exception as e:
            logger.warning(f"  ! Falha ao reprojetar para {CRS_PROJ}: {e}")
    return gdf


def _load_pbh(name: str, *, allow_geojson: bool = True):
    """Carrega arquivo bruto do dataset usando o schema centralizado."""
    raw_dir = RAW_DIRS[name]
    schema = PBH_CSV_SCHEMAS.get(name, {})

    exts = ["csv", "geojson", "shp", "json"] if allow_geojson else ["csv"]
    path = find_file(raw_dir, exts)
    if path is None:
        logger.warning(f"  {name}: arquivo bruto não encontrado em {raw_dir}")
        return None

    if path.suffix.lower() in (".geojson", ".shp", ".json") and allow_geojson:
        gdf = load_geodataframe(path, crs_target=CRS_PROJ)
        return gdf

    return load_pbh_csv(
        path,
        encoding=schema.get("encoding"),
        sep=schema.get("sep"),
        geometry_col=schema.get("geometry_col"),
        x_col=schema.get("x_col"),
        y_col=schema.get("y_col"),
        crs=CRS_PROJ,
    )


# atividade econômica: ponto por estabelecimento + CNAE/porte/área utilizada

def standardize_atividade_economica() -> Path | None:
    df = _load_pbh("atividade_economica", allow_geojson=False)
    if df is None:
        return None

    rename = {
        "ID_ATIV_ECON_ESTABELECIMENTO": "id",
        "CNAE": "cnae",
        "CNAE_PRINCIPAL": "cnae_principal",
        "DESCRICAO_CNAE_PRINCIPAL": "cnae_descricao",
        "PORTE_EMPRESA": "porte_empresa",
        "IND_MEI": "ind_mei",
        "IND_SIMPLES": "ind_simples",
        "IND_POSSUI_ALVARA": "ind_alvara",
        "AREA_UTILIZADA": "area_utilizada",
        "NOME_BAIRRO": "bairro_nome",
        "DATA_INICIO_ATIVIDADE": "data_inicio_atividade",
    }
    df = df.rename(columns={k: v for k, v in rename.items() if k in df.columns})

    if "id" not in df.columns:
        df["id"] = range(len(df))
    df["cnae"] = df["cnae"].map(_norm_cnae) if "cnae" in df.columns else None
    if "cnae_principal" in df.columns:
        df["cnae_principal"] = df["cnae_principal"].map(_norm_cnae)
        # Se cnae estiver vazio, usa cnae_principal
        df["cnae"] = df["cnae"].fillna(df["cnae_principal"])

    df["porte_empresa"] = df.get("porte_empresa", pd.Series([None]*len(df))).map(_norm_text)
    df["is_microempresa"] = df["porte_empresa"].fillna("").str.upper().str.contains("MICRO|ME$|^ME ", regex=True).astype(int)
    df["is_mei"] = df.get("ind_mei", pd.Series([None]*len(df))).fillna("N").astype(str).str.upper().str.startswith("S").astype(int)
    df["is_simples"] = df.get("ind_simples", pd.Series([None]*len(df))).fillna("N").astype(str).str.upper().str.startswith("S").astype(int)
    df["area_utilizada"] = df.get("area_utilizada", pd.Series([0]*len(df))).map(_to_num)
    df["bairro_nome"] = df.get("bairro_nome", pd.Series([None]*len(df))).map(_norm_text)
    if "bairro_nome" in df.columns:
        df["bairro_nome"] = df["bairro_nome"].str.title()

    keep = ["id", "cnae", "cnae_principal", "cnae_descricao", "porte_empresa",
            "is_microempresa", "is_mei", "is_simples", "area_utilizada",
            "bairro_nome", "data_inicio_atividade"]
    keep = [c for c in keep if c in df.columns]

    if isinstance(df, gpd.GeoDataFrame):
        df = _ensure_proj(df)
        keep.append("geometry")
        out_df = df[keep].dropna(subset=["geometry"])
    else:
        out_df = df[keep]

    out = DATA_PROCESSED / "atividade_economica.parquet"
    save_parquet(out_df, out)
    validate_columns(out_df, PROCESSED_SCHEMAS[out.name], out.name)
    return out


# bairros oficiais — polígonos por bairro

def standardize_bairro_oficial() -> Path | None:
    gdf = _load_pbh("bairro_oficial")
    if gdf is None or not isinstance(gdf, gpd.GeoDataFrame):
        return None

    # PBH costuma usar NOME ou NOME_BAIRRO ou NOME_BAIRRO_POPULAR
    cols_l = {c.upper(): c for c in gdf.columns}
    nome_col = (cols_l.get("NOME_BAIRRO_POPULAR") or cols_l.get("NOME_BAIRRO")
                or cols_l.get("NOME") or cols_l.get("BAIRRO"))
    if nome_col is None:
        gdf["bairro_nome"] = "desconhecido"
    else:
        gdf = gdf.rename(columns={nome_col: "bairro_nome"})

    gdf["bairro_nome"] = gdf["bairro_nome"].astype(str).str.strip().str.title()
    gdf = _ensure_proj(gdf)
    gdf = gdf[["bairro_nome", "geometry"]].dropna(subset=["geometry"]).drop_duplicates(subset=["bairro_nome"])

    out = DATA_PROCESSED / "bairro_oficial.geojson"
    if str(gdf.crs).upper() != "EPSG:4326":
        gdf = gdf.to_crs(CRS_GEO)
    save_geojson(gdf, out)
    validate_columns(gdf, PROCESSED_SCHEMAS[out.name], out.name)
    return out


# população e domicílios por bairro

def standardize_populacao() -> Path | None:
    df = _load_pbh("populacao_domicilios", allow_geojson=False)
    if df is None:
        return None
    if isinstance(df, gpd.GeoDataFrame):
        df = pd.DataFrame(df.drop(columns=["geometry"], errors="ignore"))

    cols_u = {c.upper(): c for c in df.columns}

    nome_col = (cols_u.get("NOME_BAIRRO_POPULAR") or cols_u.get("NOME_BAIRRO")
                or cols_u.get("BAIRRO") or cols_u.get("NOME"))
    pop_col = next((cols_u[k] for k in cols_u if "POP" in k and "DOM" not in k), None) \
              or next((cols_u[k] for k in cols_u if "POPULA" in k), None) \
              or next((cols_u[k] for k in cols_u if k.startswith("ID_POP") and "DOMIC" in k), None)
    dom_col = next((cols_u[k] for k in cols_u if "DOMIC" in k), None)

    rename = {}
    if nome_col: rename[nome_col] = "bairro_nome"
    if pop_col: rename[pop_col] = "populacao"
    if dom_col: rename[dom_col] = "domicilios"
    df = df.rename(columns=rename)

    for c, default in (("bairro_nome", "desconhecido"), ("populacao", 0), ("domicilios", 0)):
        if c not in df.columns:
            df[c] = default

    df["bairro_nome"] = df["bairro_nome"].astype(str).str.strip().str.title()
    df["populacao"] = df["populacao"].map(_to_int)
    df["domicilios"] = df["domicilios"].map(_to_int)
    agg = df.groupby("bairro_nome", as_index=False).agg({"populacao": "sum", "domicilios": "sum"})

    out = DATA_PROCESSED / "populacao_bairro.parquet"
    save_parquet(agg, out)
    validate_columns(agg, PROCESSED_SCHEMAS[out.name], out.name)
    return out


# pontos de ônibus

def standardize_ponto_onibus() -> Path | None:
    gdf = _load_pbh("ponto_onibus")
    if gdf is None or not isinstance(gdf, gpd.GeoDataFrame):
        return None

    cols_u = {c.upper(): c for c in gdf.columns}
    id_col = (cols_u.get("ID_PONTO_PARADA") or cols_u.get("ID_PED")
              or cols_u.get("CODIGO") or cols_u.get("ID"))
    if id_col:
        gdf = gdf.rename(columns={id_col: "ponto_id"})
    else:
        gdf["ponto_id"] = range(len(gdf))
    gdf["ponto_id"] = gdf["ponto_id"].astype(str)

    gdf = _ensure_proj(gdf)
    gdf = gdf[["ponto_id", "geometry"]].dropna(subset=["geometry"])

    out = DATA_PROCESSED / "pontos_onibus.parquet"
    save_parquet(gdf, out)
    validate_columns(gdf, PROCESSED_SCHEMAS[out.name], out.name)
    return out


# embarque diário por ponto — agregado por (SIU, PC), com geometria de X/Y

def standardize_embarque() -> Path | None:
    gdf_or_df = _load_pbh("embarque", allow_geojson=False)
    if gdf_or_df is None:
        return None

    # gdf_or_df deve ser GeoDataFrame (X/Y configurados em PBH_CSV_SCHEMAS)
    if not isinstance(gdf_or_df, gpd.GeoDataFrame):
        logger.warning("  ! embarque sem geometria — abortando")
        return None
    gdf = gdf_or_df

    # Total geral pode ter coluna "Total geral" (espaço!) ou "Total_geral"
    cols_u = {c.upper().strip(): c for c in gdf.columns}
    total_col = (cols_u.get("TOTAL GERAL") or cols_u.get("TOTAL_GERAL")
                 or cols_u.get("TOTAL"))
    if total_col is None:
        # soma das 24 colunas horárias se "Total geral" não estiver presente
        hour_cols = [cols_u[str(h)] for h in range(24) if str(h) in cols_u]
        if hour_cols:
            gdf["embarque_estimado"] = gdf[hour_cols].apply(
                lambda r: pd.to_numeric(r, errors="coerce").fillna(0).sum(), axis=1
            )
        else:
            logger.warning("  embarque: sem 'Total geral' nem 0..23")
            gdf["embarque_estimado"] = 0
    else:
        gdf["embarque_estimado"] = pd.to_numeric(
            gdf[total_col].astype(str).str.replace(",", ".", regex=False),
            errors="coerce",
        ).fillna(0)

    siu = cols_u.get("SIU")
    pc = cols_u.get("PC")
    if siu and pc:
        gdf["ponto_id"] = gdf[siu].astype(str) + "-" + gdf[pc].astype(str)
    elif siu:
        gdf["ponto_id"] = gdf[siu].astype(str)
    else:
        gdf["ponto_id"] = range(len(gdf))
        gdf["ponto_id"] = gdf["ponto_id"].astype(str)

    gdf = _ensure_proj(gdf)
    agg = (
        gdf.groupby("ponto_id", as_index=False)
        .agg(embarque_estimado=("embarque_estimado", "sum"),
             geometry=("geometry", "first"))
    )
    agg = gpd.GeoDataFrame(agg, geometry="geometry", crs=CRS_PROJ)
    agg = agg[agg.geometry.notna()]

    out = DATA_PROCESSED / "embarque.parquet"
    save_parquet(agg, out)
    validate_columns(agg, PROCESSED_SCHEMAS[out.name], out.name)
    logger.info(f"  embarque: {len(agg)} pontos · ∑{agg['embarque_estimado'].sum():.0f} embarques/dia")
    return out


# zoneamento (Lei 11.181) — polígonos por sigla

def standardize_zoneamento() -> Path | None:
    gdf = _load_pbh("zoneamento")
    if gdf is None or not isinstance(gdf, gpd.GeoDataFrame):
        return None

    cols_u = {c.upper(): c for c in gdf.columns}
    sigla_col = cols_u.get("SIGLA_TIPO_ZONEAMENTO") or cols_u.get("SIGLA")
    desc_col = cols_u.get("DESC_TIPO_ZONEAMENTO") or cols_u.get("DESCRICAO")

    rename = {}
    if sigla_col: rename[sigla_col] = "zona_sigla"
    if desc_col: rename[desc_col] = "zona_descricao"
    gdf = gdf.rename(columns=rename)
    for c in ("zona_sigla", "zona_descricao"):
        if c not in gdf.columns:
            gdf[c] = None

    gdf["zona_sigla"] = gdf["zona_sigla"].map(_norm_text)
    gdf["zona_descricao"] = gdf["zona_descricao"].map(_norm_text)
    gdf = _ensure_proj(gdf)
    gdf = gdf[["zona_sigla", "zona_descricao", "geometry"]].dropna(subset=["geometry"])

    out = DATA_PROCESSED / "zoneamento.parquet"
    save_parquet(gdf, out)
    logger.info(f"  zoneamento: {gdf['zona_sigla'].nunique()} siglas distintas")
    validate_columns(gdf, PROCESSED_SCHEMAS[out.name], out.name)
    return out


# permissividade (Lei 11.181) — linhas por sigla de via

def standardize_permissividade() -> Path | None:
    gdf = _load_pbh("permissividade")
    if gdf is None or not isinstance(gdf, gpd.GeoDataFrame):
        return None

    cols_u = {c.upper(): c for c in gdf.columns}
    sigla_col = cols_u.get("SIGLA_TIPO_PERMISSIVIDADE") or cols_u.get("SIGLA")
    desc_col = cols_u.get("DESCRICAO_PERMISSIVIDADE") or cols_u.get("DESCRICAO")

    rename = {}
    if sigla_col: rename[sigla_col] = "perm_sigla"
    if desc_col: rename[desc_col] = "perm_descricao"
    gdf = gdf.rename(columns=rename)
    for c in ("perm_sigla", "perm_descricao"):
        if c not in gdf.columns:
            gdf[c] = None
    gdf["perm_sigla"] = gdf["perm_sigla"].map(_norm_text)

    gdf = _ensure_proj(gdf)
    gdf = gdf[["perm_sigla", "perm_descricao", "geometry"]].dropna(subset=["geometry"])

    out = DATA_PROCESSED / "permissividade.parquet"
    save_parquet(gdf, out)
    logger.info(f"  permissividade: {gdf['perm_sigla'].nunique()} tipos")
    validate_columns(gdf, PROCESSED_SCHEMAS[out.name], out.name)
    return out


# trecho logradouro — linhas viárias com comprimento

def standardize_trecho_logradouro() -> Path | None:
    gdf = _load_pbh("trecho_logradouro")
    if gdf is None or not isinstance(gdf, gpd.GeoDataFrame):
        return None

    cols_u = {c.upper(): c for c in gdf.columns}
    rename = {}
    if "COMPRIMENTO" in cols_u: rename[cols_u["COMPRIMENTO"]] = "comprimento"
    if "LARGURA" in cols_u: rename[cols_u["LARGURA"]] = "largura"
    if "SITUACAO" in cols_u: rename[cols_u["SITUACAO"]] = "situacao"
    gdf = gdf.rename(columns=rename)

    if "comprimento" in gdf.columns:
        gdf["comprimento"] = gdf["comprimento"].map(_to_num)
    else:
        gdf["comprimento"] = gdf.geometry.length
    if "largura" in gdf.columns:
        gdf["largura"] = gdf["largura"].map(_to_num)

    gdf = _ensure_proj(gdf)
    keep = ["comprimento"]
    if "largura" in gdf.columns: keep.append("largura")
    if "situacao" in gdf.columns: keep.append("situacao")
    keep.append("geometry")
    gdf = gdf[keep].dropna(subset=["geometry"])

    out = DATA_PROCESSED / "trecho_logradouro.parquet"
    save_parquet(gdf, out)
    validate_columns(gdf, PROCESSED_SCHEMAS[out.name], out.name)
    return out


# rede pública de saúde (UBS, CTA, …)

def standardize_rede_saude() -> Path | None:
    gdf = _load_pbh("rede_saude")
    if gdf is None or not isinstance(gdf, gpd.GeoDataFrame):
        return None

    cols_u = {c.upper(): c for c in gdf.columns}
    rename = {}
    if "CATEGORIA" in cols_u: rename[cols_u["CATEGORIA"]] = "categoria"
    if "SIGLA_CATEGORIA" in cols_u: rename[cols_u["SIGLA_CATEGORIA"]] = "sigla_categoria"
    if "NOME" in cols_u: rename[cols_u["NOME"]] = "nome"
    if "NOME_BAIRRO_POPULAR" in cols_u: rename[cols_u["NOME_BAIRRO_POPULAR"]] = "bairro_nome"
    gdf = gdf.rename(columns=rename)

    for c in ("categoria", "sigla_categoria", "nome", "bairro_nome"):
        if c in gdf.columns:
            gdf[c] = gdf[c].map(_norm_text)

    gdf = _ensure_proj(gdf)
    keep = [c for c in ["categoria", "sigla_categoria", "nome", "bairro_nome", "geometry"] if c in gdf.columns]
    gdf = gdf[keep].dropna(subset=["geometry"])

    out = DATA_PROCESSED / "rede_saude.parquet"
    save_parquet(gdf, out)
    logger.info(f"  rede_saude: {len(gdf)} unidades")
    validate_columns(gdf, PROCESSED_SCHEMAS[out.name], out.name)
    return out


# praças georreferenciadas

def standardize_praca() -> Path | None:
    raw_dir = RAW_DIRS["praca"]
    path = find_file(raw_dir, ["geojson", "json"])
    if path is None:
        path = find_file(raw_dir, ["csv"])
        if path is None:
            logger.warning("  praca: sem arquivo")
            return None

    if path.suffix.lower() in (".geojson", ".json"):
        gdf = load_geodataframe(path, crs_target=CRS_PROJ)
    else:
        gdf = _load_pbh("praca")
    if gdf is None or not isinstance(gdf, gpd.GeoDataFrame):
        return None

    cols_u = {c.upper(): c for c in gdf.columns}
    if "NOME_LOGRADOURO" in cols_u:
        gdf = gdf.rename(columns={cols_u["NOME_LOGRADOURO"]: "nome"})

    gdf = _ensure_proj(gdf)
    keep = [c for c in ["nome", "geometry"] if c in gdf.columns]
    if "nome" not in keep:
        keep = ["geometry"]
    gdf = gdf[keep].dropna(subset=["geometry"])

    out = DATA_PROCESSED / "praca.parquet"
    save_parquet(gdf, out)
    validate_columns(gdf, PROCESSED_SCHEMAS[out.name], out.name)
    return out


# equipamentos culturais / esportivos (mesmo schema)

def _standardize_equipamento(name: str) -> Path | None:
    gdf = _load_pbh(name)
    if gdf is None or not isinstance(gdf, gpd.GeoDataFrame):
        return None

    cols_u = {c.upper(): c for c in gdf.columns}
    rename = {}
    if "NOME" in cols_u: rename[cols_u["NOME"]] = "nome"
    if "TIPO" in cols_u: rename[cols_u["TIPO"]] = "tipo"
    if "NOME_BAIRRO_POPULAR" in cols_u: rename[cols_u["NOME_BAIRRO_POPULAR"]] = "bairro_nome"
    gdf = gdf.rename(columns=rename)
    for c in ("nome", "tipo", "bairro_nome"):
        if c in gdf.columns:
            gdf[c] = gdf[c].map(_norm_text)

    gdf = _ensure_proj(gdf)
    keep = [c for c in ["nome", "tipo", "bairro_nome", "geometry"] if c in gdf.columns]
    gdf = gdf[keep].dropna(subset=["geometry"])

    out = DATA_PROCESSED / f"{name}.parquet"
    save_parquet(gdf, out)
    if out.name in PROCESSED_SCHEMAS:
        validate_columns(gdf, PROCESSED_SCHEMAS[out.name], out.name)
    return out


def standardize_equip_cultural() -> Path | None:
    return _standardize_equipamento("equip_cultural")


def standardize_equip_esportivo() -> Path | None:
    return _standardize_equipamento("equip_esportivo")


_STEPS = [
    ("atividade_economica",   standardize_atividade_economica),
    ("bairro_oficial",        standardize_bairro_oficial),
    ("populacao",             standardize_populacao),
    ("ponto_onibus",          standardize_ponto_onibus),
    ("embarque",              standardize_embarque),
    ("zoneamento",            standardize_zoneamento),
    ("permissividade",        standardize_permissividade),
    ("trecho_logradouro",     standardize_trecho_logradouro),
    ("rede_saude",            standardize_rede_saude),
    ("praca",                 standardize_praca),
    ("equip_cultural",        standardize_equip_cultural),
    ("equip_esportivo",       standardize_equip_esportivo),
]


def run_standardize() -> None:
    for name, fn in _STEPS:
        try:
            fn()
        except Exception as e:
            logger.error(f"  {name}: falhou — {e}", exc_info=True)


if __name__ == "__main__":
    setup_logging()
    run_standardize()
