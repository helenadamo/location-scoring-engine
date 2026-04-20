"""
enrich_regulation.py — métricas regulatórias por hexágono.

Combina zoneamento (polígonos) e permissividade viária (linhas) em sinais
por hex: zona predominante, presença de centralidade/restrição, frações de
área cobertas, score de permissividade ponderado por buffer e uma síntese
qualitativa (favorável / atenção / restrita).
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))

from config import (
    CRS_PROJ,
    DATA_PROCESSED,
    PERMISSIVIDADE_BUFFER_M,
    PERMISSIVIDADE_DEFAULT,
    PERMISSIVIDADE_SCORES,
    ZONEAMENTO_CENTRALIDADE,
    ZONEAMENTO_RESTRITIVA,
)
from utils import load_geodataframe, save_parquet, setup_logging

logger = logging.getLogger(__name__)


def _read_geoparquet(path: Path) -> gpd.GeoDataFrame | None:
    if not path.exists():
        return None
    try:
        gdf = gpd.read_parquet(path)
        if gdf.crs is None:
            gdf = gdf.set_crs(CRS_PROJ)
        elif str(gdf.crs).upper() != CRS_PROJ.upper():
            gdf = gdf.to_crs(CRS_PROJ)
        return gdf[gdf.geometry.notna() & gdf.geometry.is_valid].copy()
    except Exception as e:
        logger.warning(f"  falha em {path.name}: {e}")
        return None


def _is_centralidade(sigla) -> bool:
    if sigla is None or pd.isna(sigla):
        return False
    s = str(sigla).strip().upper()
    return s in ZONEAMENTO_CENTRALIDADE or any(s.startswith(z) for z in ZONEAMENTO_CENTRALIDADE)


def _is_restritiva(sigla) -> bool:
    if sigla is None or pd.isna(sigla):
        return False
    s = str(sigla).strip().upper()
    return s in ZONEAMENTO_RESTRITIVA or any(s.startswith(z) for z in ZONEAMENTO_RESTRITIVA)


def _perm_score(sigla) -> float:
    if sigla is None or pd.isna(sigla):
        return PERMISSIVIDADE_DEFAULT
    s = str(sigla).strip().upper()
    if s in PERMISSIVIDADE_SCORES:
        return PERMISSIVIDADE_SCORES[s]
    for k, v in PERMISSIVIDADE_SCORES.items():
        if s.startswith(k):
            return v
    return PERMISSIVIDADE_DEFAULT


def enrich_regulation() -> pd.DataFrame:
    hex_gdf = load_geodataframe(DATA_PROCESSED / "hex_grid.geojson", crs_target=CRS_PROJ)
    if hex_gdf is None:
        raise FileNotFoundError("hex_grid.geojson não encontrado.")

    result = hex_gdf[["hex_id"]].copy()
    result["zona_principal"] = None
    result["zona_descricao"] = None
    result["has_centrality"] = 0
    result["has_restriction"] = 0
    result["restriction_count"] = 0
    result["centrality_share"] = 0.0
    result["restriction_share"] = 0.0
    result["permissividade_score"] = PERMISSIVIDADE_DEFAULT
    result["regulation_summary"] = "atencao"

    hex_area = hex_gdf[["hex_id"]].copy()
    hex_area["hex_area_m2"] = hex_gdf.geometry.area

    # zoneamento (polígono × polígono)
    zon_gdf = _read_geoparquet(DATA_PROCESSED / "zoneamento.parquet")
    if zon_gdf is not None and "zona_sigla" in zon_gdf.columns and len(zon_gdf) > 0:
        try:
            zon_proj = zon_gdf[["zona_sigla", "zona_descricao", "geometry"]].copy()
            ov = gpd.overlay(
                hex_gdf[["hex_id", "geometry"]],
                zon_proj,
                how="intersection",
                keep_geom_type=False,
            )
            ov["area_int"] = ov.geometry.area

            idx_max = ov.groupby("hex_id")["area_int"].idxmax()
            zona_pred = (
                ov.loc[idx_max, ["hex_id", "zona_sigla", "zona_descricao"]]
                .rename(columns={"zona_sigla": "zona_principal_new",
                                 "zona_descricao": "zona_descricao_new"})
                .reset_index(drop=True)
            )

            ov["_is_cent"] = ov["zona_sigla"].map(_is_centralidade)
            ov["_is_rest"] = ov["zona_sigla"].map(_is_restritiva)

            cent_area = ov[ov["_is_cent"]].groupby("hex_id")["area_int"].sum().rename("cent_area")
            rest_area = ov[ov["_is_rest"]].groupby("hex_id")["area_int"].sum().rename("rest_area")
            rest_count = (
                ov[ov["_is_rest"]]
                .groupby("hex_id")["zona_sigla"]
                .nunique()
                .rename("rest_count_new")
            )

            agg = (
                hex_area.merge(zona_pred, on="hex_id", how="left")
                .merge(cent_area, on="hex_id", how="left")
                .merge(rest_area, on="hex_id", how="left")
                .merge(rest_count, on="hex_id", how="left")
            )
            agg["cent_area"] = agg["cent_area"].fillna(0.0)
            agg["rest_area"] = agg["rest_area"].fillna(0.0)
            agg["rest_count_new"] = agg["rest_count_new"].fillna(0).astype(int)
            agg["centrality_share_new"] = (agg["cent_area"] / agg["hex_area_m2"]).clip(0, 1).round(4)
            agg["restriction_share_new"] = (agg["rest_area"] / agg["hex_area_m2"]).clip(0, 1).round(4)
            # 5% de cobertura é o gatilho mínimo para considerar "presente"
            agg["has_centrality_new"] = (agg["centrality_share_new"] > 0.05).astype(int)
            agg["has_restriction_new"] = (agg["restriction_share_new"] > 0.05).astype(int)

            result = result.drop(columns=[
                "zona_principal", "zona_descricao", "has_centrality",
                "has_restriction", "restriction_count", "centrality_share", "restriction_share",
            ]).merge(agg[[
                "hex_id", "zona_principal_new", "zona_descricao_new",
                "centrality_share_new", "restriction_share_new",
                "has_centrality_new", "has_restriction_new", "rest_count_new",
            ]], on="hex_id", how="left").rename(columns={
                "zona_principal_new": "zona_principal",
                "zona_descricao_new": "zona_descricao",
                "centrality_share_new": "centrality_share",
                "restriction_share_new": "restriction_share",
                "has_centrality_new": "has_centrality",
                "has_restriction_new": "has_restriction",
                "rest_count_new": "restriction_count",
            })

            n_cent = int((result["has_centrality"] == 1).sum())
            n_rest = int((result["has_restriction"] == 1).sum())
            logger.info(f"  zoneamento: {n_cent} hex centralidade · {n_rest} hex restrição")
        except Exception as e:
            logger.warning(f"  zoneamento overlay falhou: {e}", exc_info=True)
    else:
        logger.warning("  zoneamento ausente — fallback neutro")

    # permissividade (linhas → buffer fino → overlay com hex)
    perm_gdf = _read_geoparquet(DATA_PROCESSED / "permissividade.parquet")
    if perm_gdf is not None and "perm_sigla" in perm_gdf.columns and len(perm_gdf) > 0:
        try:
            perm_proj = perm_gdf[["perm_sigla", "geometry"]].copy()
            perm_proj["perm_score"] = perm_proj["perm_sigla"].map(_perm_score)
            perm_proj["geometry"] = perm_proj.geometry.buffer(PERMISSIVIDADE_BUFFER_M)

            ov = gpd.overlay(
                hex_gdf[["hex_id", "geometry"]],
                perm_proj[["perm_score", "geometry"]],
                how="intersection",
                keep_geom_type=False,
            )
            ov["area_int"] = ov.geometry.area
            ov["perm_w"] = ov["perm_score"] * ov["area_int"]

            agg = ov.groupby("hex_id").agg(
                perm_w=("perm_w", "sum"),
                area_t=("area_int", "sum"),
            ).reset_index()
            # média ponderada pela área de cada via dentro do hex
            agg["permissividade_score_new"] = (agg["perm_w"] / agg["area_t"].replace(0, 1)).round(4)

            result = result.drop(columns=["permissividade_score"]).merge(
                agg[["hex_id", "permissividade_score_new"]],
                on="hex_id", how="left",
            ).rename(columns={"permissividade_score_new": "permissividade_score"})
            result["permissividade_score"] = result["permissividade_score"].fillna(PERMISSIVIDADE_DEFAULT)

            cov = float((result["permissividade_score"] != PERMISSIVIDADE_DEFAULT).mean()) * 100
            logger.info(
                f"  permissividade: {cov:.1f}% dos hex com via · "
                f"μ={result['permissividade_score'].mean():.3f}"
            )
        except Exception as e:
            logger.warning(f"  permissividade overlay falhou: {e}", exc_info=True)
    else:
        logger.warning("  permissividade ausente — usando 0.5")

    for col, default in (
        ("has_centrality", 0),
        ("has_restriction", 0),
        ("restriction_count", 0),
        ("centrality_share", 0.0),
        ("restriction_share", 0.0),
        ("permissividade_score", PERMISSIVIDADE_DEFAULT),
    ):
        if col in result.columns:
            result[col] = pd.to_numeric(result[col], errors="coerce").fillna(default)
        else:
            result[col] = default

    def _summary(row: pd.Series) -> str:
        perm = row["permissividade_score"]
        rest = row["restriction_share"]
        cent = row["has_centrality"]
        if rest > 0.5 or (rest > 0.2 and perm < 0.4):
            return "restrita"
        if (cent and perm >= 0.6) or perm >= 0.7:
            return "favoravel"
        if perm < 0.3:
            return "restrita"
        return "atencao"

    result["regulation_summary"] = result.apply(_summary, axis=1)

    save_parquet(result, DATA_PROCESSED / "hex_regulation.parquet")
    logger.info(
        f"  regulação: favoraveis={(result.regulation_summary=='favoravel').sum()} · "
        f"atencao={(result.regulation_summary=='atencao').sum()} · "
        f"restritas={(result.regulation_summary=='restrita').sum()}"
    )
    return result


def run_enrich_regulation() -> pd.DataFrame:
    return enrich_regulation()


if __name__ == "__main__":
    setup_logging()
    run_enrich_regulation()
