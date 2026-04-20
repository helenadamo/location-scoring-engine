"""
build_features.py — feature engineering por hexágono e perfil.

Junta todas as fontes (econômico, mobilidade, regulação, amenidades, bairro/pop)
numa tabela master e deriva 5 features [0,1] que entram no score. Três delas
têm composição diferente por perfil — saúde, conveniência e serviços urbanos
enxergam o território de formas distintas.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))

from config import DATA_PROCESSED, PROFILE_RULES
from utils import normalize_0_1, save_parquet, setup_logging

logger = logging.getLogger(__name__)


def _safe_load(path: Path) -> pd.DataFrame | None:
    if not path.exists():
        logger.warning(f"  fonte ausente: {path.name}")
        return None
    try:
        return pd.read_parquet(path)
    except Exception as e:
        logger.warning(f"  falha em {path.name}: {e}")
        return None


def _col_or_zero(df: pd.DataFrame, col: str, default: float = 0.0) -> pd.Series:
    if col in df.columns:
        return pd.to_numeric(df[col], errors="coerce").fillna(default)
    return pd.Series(default, index=df.index, dtype=float)


def _build_base() -> pd.DataFrame:
    """Master table: 1 linha por hex, todas as colunas enriquecidas."""
    hex_path = DATA_PROCESSED / "hex_grid.geojson"
    if not hex_path.exists():
        raise FileNotFoundError("hex_grid.geojson não encontrado.")
    import geopandas as gpd
    base = gpd.read_file(hex_path)[["hex_id"]].copy()

    hex_bairro = _safe_load(DATA_PROCESSED / "hex_bairro.parquet")
    if hex_bairro is not None and "bairro_nome" in hex_bairro.columns:
        base = base.merge(hex_bairro[["hex_id", "bairro_nome"]].drop_duplicates("hex_id"),
                          on="hex_id", how="left")
    else:
        base["bairro_nome"] = None

    pop = _safe_load(DATA_PROCESSED / "populacao_bairro.parquet")
    if pop is not None:
        pop_clean = pop[["bairro_nome", "populacao", "domicilios"]].drop_duplicates("bairro_nome")
        base = base.merge(pop_clean, on="bairro_nome", how="left")
    base["populacao"] = _col_or_zero(base, "populacao")
    base["domicilios"] = _col_or_zero(base, "domicilios")

    for src in ("hex_economic", "hex_mobility", "hex_regulation", "hex_amenities"):
        df = _safe_load(DATA_PROCESSED / f"{src}.parquet")
        if df is None:
            continue
        df = df.loc[:, ~df.columns.duplicated()].copy()
        cols_new = [c for c in df.columns if c == "hex_id" or c not in base.columns]
        base = base.merge(df[cols_new], on="hex_id", how="left")

    num_cols = base.select_dtypes(include=[np.number]).columns
    base[num_cols] = base[num_cols].fillna(0)

    logger.info(f"  master: {len(base)} hex × {len(base.columns)} colunas")
    return base


def _build_features_for_profile(master: pd.DataFrame, profile: str) -> pd.DataFrame:
    df = master.copy()

    pop_n    = normalize_0_1(_col_or_zero(df, "populacao"))
    dom_n    = normalize_0_1(_col_or_zero(df, "domicilios"))
    emb800_n = normalize_0_1(_col_or_zero(df, "embark_total_800m"))
    comp_n   = normalize_0_1(_col_or_zero(df, f"complementary_count_{profile}"))

    if profile == "convenience_retail":
        df["market_potential"] = (
            0.30 * pop_n + 0.20 * dom_n + 0.30 * emb800_n + 0.20 * comp_n
        ).clip(0, 1).round(4)
    elif profile == "health_services":
        df["market_potential"] = (
            0.45 * pop_n + 0.30 * dom_n + 0.10 * emb800_n + 0.15 * comp_n
        ).clip(0, 1).round(4)
    else:  # urban_services
        df["market_potential"] = (
            0.45 * pop_n + 0.35 * dom_n + 0.10 * emb800_n + 0.10 * comp_n
        ).clip(0, 1).round(4)

    decay    = _col_or_zero(df, "accessibility_decay").clip(0, 1)
    stops_n  = normalize_0_1(_col_or_zero(df, "bus_stop_count_400m"))
    emb400_n = normalize_0_1(_col_or_zero(df, "embark_total_400m"))
    df["accessibility_score"] = (
        0.45 * decay + 0.30 * stops_n + 0.25 * emb400_n
    ).clip(0, 1).round(4)

    perm_n  = _col_or_zero(df, "permissividade_score", 0.5).clip(0, 1)
    cent_sh = _col_or_zero(df, "centrality_share").clip(0, 1)
    road_n  = normalize_0_1(_col_or_zero(df, "road_length_m"))
    amen_n  = _col_or_zero(df, "amenities_score").clip(0, 1)
    if profile == "convenience_retail":
        df["urban_attractiveness"] = (
            0.30 * perm_n + 0.25 * cent_sh + 0.25 * road_n + 0.20 * amen_n
        ).clip(0, 1).round(4)
    elif profile == "health_services":
        df["urban_attractiveness"] = (
            0.40 * perm_n + 0.30 * cent_sh + 0.20 * road_n + 0.10 * amen_n
        ).clip(0, 1).round(4)
    else:
        df["urban_attractiveness"] = (
            0.35 * perm_n + 0.20 * cent_sh + 0.35 * road_n + 0.10 * amen_n
        ).clip(0, 1).round(4)

    if profile == "health_services":
        # saúde concorre com UBS pública e clínicas privadas (CNAE-alvo)
        ubs_n = normalize_0_1(_col_or_zero(df, "ubs_count_800m"))
        target_n = normalize_0_1(_col_or_zero(df, f"target_cnae_count_{profile}"))
        df["competition_pressure"] = (0.55 * ubs_n + 0.45 * target_n).clip(0, 1).round(4)
    else:
        target_n = normalize_0_1(_col_or_zero(df, f"target_cnae_count_{profile}"))
        cint_n   = _col_or_zero(df, f"competition_intensity_{profile}").clip(0, 1)
        df["competition_pressure"] = (0.55 * target_n + 0.45 * cint_n).clip(0, 1).round(4)

    rest_share   = _col_or_zero(df, "restriction_share").clip(0, 1)
    rest_count_n = normalize_0_1(_col_or_zero(df, "restriction_count"))
    summary_score = (
        df.get("regulation_summary", pd.Series("atencao", index=df.index))
        .map({"restrita": 1.0, "atencao": 0.4, "favoravel": 0.0})
        .fillna(0.4)
    )
    df["restriction_penalty"] = (
        0.40 * rest_share + 0.30 * rest_count_n + 0.30 * summary_score
    ).clip(0, 1).round(4)

    df["profile"] = profile
    return df


def build_features(profile: str) -> pd.DataFrame:
    if profile not in PROFILE_RULES:
        raise ValueError(f"perfil desconhecido: {profile}")
    master = _build_base()
    df = _build_features_for_profile(master, profile)
    save_parquet(df, DATA_PROCESSED / f"hex_features_{profile}.parquet")

    means = {
        "market":      df["market_potential"].mean(),
        "comp":        df["competition_pressure"].mean(),
        "access":      df["accessibility_score"].mean(),
        "attract":     df["urban_attractiveness"].mean(),
        "restriction": df["restriction_penalty"].mean(),
    }
    logger.info(f"  {profile}: " + " · ".join(f"{k}={v:.3f}" for k, v in means.items()))
    return df


def run_build_features() -> dict[str, pd.DataFrame]:
    return {p: build_features(p) for p in PROFILE_RULES}


if __name__ == "__main__":
    setup_logging()
    run_build_features()
