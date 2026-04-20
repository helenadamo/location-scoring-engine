"""
export_outputs.py — produtos finais para o front e para análises externas.

Gera `hex_score.geojson` (todos os perfis prefixados), `bairro_score.geojson`
(agregação por bairro) e `top_areas.csv` (relatório executivo). Floats são
arredondados para 4 casas e só colunas relevantes vão para o GeoJSON, para
manter o payload do front leve. Os geojsons também são copiados para
`frontend/data/`.
"""
from __future__ import annotations

import logging
import shutil
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))

from config import (
    CRS_GEO,
    DATA_OUTPUTS,
    DATA_PROCESSED,
    FRONTEND_DATA,
    PROFILE_RULES,
    TOP_N_HEX,
)
from utils import load_geodataframe, setup_logging

logger = logging.getLogger(__name__)

_PROFILE_COLS = [
    "opportunity_score", "opportunity_score_norm", "opportunity_percentile",
    "opportunity_class", "strategic_quadrant", "score_z",
    "market_potential", "accessibility_score", "urban_attractiveness",
    "competition_pressure", "restriction_penalty",
    "top_positive_factor", "second_positive_factor", "top_negative_factor",
    "regulation_summary",
]

_SHARED_COLS = [
    "zona_principal", "zona_descricao",
    "centrality_share", "restriction_share", "permissividade_score",
    "total_estabelecimentos", "cnae_diversity",
    "embark_total_800m", "bus_stop_count_400m",
    "ubs_count_800m", "saude_publica_count", "amenities_score",
    "populacao", "domicilios",
]


def _round_floats(df: pd.DataFrame, n: int = 4) -> pd.DataFrame:
    for c in df.select_dtypes(include="float").columns:
        df[c] = df[c].round(n)
    return df


def _load_hex_grid() -> gpd.GeoDataFrame:
    path = DATA_PROCESSED / "hex_grid.geojson"
    gdf = load_geodataframe(path, crs_target=CRS_GEO)
    if gdf is None:
        raise FileNotFoundError("hex_grid.geojson não encontrado.")
    return gdf


def export_hex_score() -> gpd.GeoDataFrame:
    hex_gdf = _load_hex_grid()
    merged = hex_gdf[["hex_id", "geometry"]].copy()

    shared_added = False
    profile_scores = {}

    for profile in PROFILE_RULES:
        scored_path = DATA_PROCESSED / f"hex_scored_{profile}.parquet"
        if not scored_path.exists():
            logger.warning(f"  {scored_path.name} ausente — perfil pulado")
            continue
        scored = pd.read_parquet(scored_path)

        if not shared_added:
            shared_cols = ["hex_id"] + [c for c in _SHARED_COLS if c in scored.columns]
            shared = _round_floats(scored[shared_cols].copy())
            merged = merged.merge(shared, on="hex_id", how="left")
            shared_added = True

        cols = ["hex_id"] + [c for c in _PROFILE_COLS if c in scored.columns]
        sub = _round_floats(scored[cols].copy())
        sub = sub.rename(columns={c: f"{profile}_{c}" for c in sub.columns if c != "hex_id"})
        merged = merged.merge(sub, on="hex_id", how="left")
        profile_scores[profile] = scored.set_index("hex_id")["opportunity_score"]

    if profile_scores:
        scores_df = pd.DataFrame(profile_scores).reindex(merged["hex_id"].values)
        merged["best_profile"] = scores_df.idxmax(axis=1).values
        merged["best_score"] = scores_df.max(axis=1).round(4).values

    hb_path = DATA_PROCESSED / "hex_bairro.parquet"
    if hb_path.exists():
        hb = pd.read_parquet(hb_path)
        merged = merged.merge(hb, on="hex_id", how="left")

    DATA_OUTPUTS.mkdir(parents=True, exist_ok=True)
    out_path = DATA_OUTPUTS / "hex_score.geojson"
    gdf_out = gpd.GeoDataFrame(merged, geometry="geometry", crs=CRS_GEO)

    if out_path.exists():
        out_path.unlink()
    gdf_out.to_file(out_path, driver="GeoJSON")
    size_kb = out_path.stat().st_size // 1024
    logger.info(f"  hex_score.geojson: {len(gdf_out)} hexágonos · {size_kb} KB")

    FRONTEND_DATA.mkdir(parents=True, exist_ok=True)
    shutil.copy(out_path, FRONTEND_DATA / "hex_score.geojson")
    return gdf_out


def export_bairro_score() -> gpd.GeoDataFrame | None:
    bairro_path = DATA_PROCESSED / "bairro_oficial.geojson"
    hb_path = DATA_PROCESSED / "hex_bairro.parquet"
    if not bairro_path.exists() or not hb_path.exists():
        logger.warning("  bairro: dados ausentes — pulando")
        return None

    bairro_gdf = load_geodataframe(bairro_path, crs_target=CRS_GEO)
    hb = pd.read_parquet(hb_path)
    if bairro_gdf is None:
        return None

    merged = bairro_gdf[["bairro_nome", "geometry"]].copy()

    for profile in PROFILE_RULES:
        scored_path = DATA_PROCESSED / f"hex_scored_{profile}.parquet"
        if not scored_path.exists():
            continue
        scored = pd.read_parquet(scored_path)
        if "bairro_nome" not in scored.columns:
            scored = scored.merge(hb, on="hex_id", how="left")
        scored = scored.dropna(subset=["bairro_nome"])
        agg = (
            scored.groupby("bairro_nome")
            .agg(
                score_mean=("opportunity_score", "mean"),
                score_max=("opportunity_score", "max"),
                hex_count=("hex_id", "count"),
                high_count=("opportunity_class", lambda x: (x == "alta").sum()),
                sweet_count=("strategic_quadrant", lambda x: (x == "sweet_spot").sum()),
            )
            .reset_index()
        )
        agg = agg.rename(columns={
            "score_mean":  f"{profile}_score_mean",
            "score_max":   f"{profile}_score_max",
            "hex_count":   f"{profile}_hex_count",
            "high_count":  f"{profile}_high_count",
            "sweet_count": f"{profile}_sweet_count",
        })
        merged = merged.merge(agg, on="bairro_nome", how="left")

    merged = _round_floats(merged)
    out_path = DATA_OUTPUTS / "bairro_score.geojson"
    gdf_out = gpd.GeoDataFrame(merged, geometry="geometry", crs=CRS_GEO)
    if out_path.exists():
        out_path.unlink()
    gdf_out.to_file(out_path, driver="GeoJSON")
    logger.info(f"  bairro_score.geojson: {len(gdf_out)} bairros")

    shutil.copy(out_path, FRONTEND_DATA / "bairro_score.geojson")
    return gdf_out


def export_top_areas() -> pd.DataFrame:
    rows = []
    hb_path = DATA_PROCESSED / "hex_bairro.parquet"
    hb = pd.read_parquet(hb_path) if hb_path.exists() else pd.DataFrame()

    for profile in PROFILE_RULES:
        scored_path = DATA_PROCESSED / f"hex_scored_{profile}.parquet"
        if not scored_path.exists():
            continue
        scored = pd.read_parquet(scored_path)
        if not hb.empty:
            scored = scored.merge(hb, on="hex_id", how="left")
        else:
            scored["bairro_nome"] = "—"

        cols = ["hex_id", "bairro_nome", "opportunity_score", "opportunity_percentile",
                "opportunity_class", "strategic_quadrant",
                "market_potential", "accessibility_score", "urban_attractiveness",
                "competition_pressure", "restriction_penalty",
                "top_positive_factor", "top_negative_factor"]
        cols = [c for c in cols if c in scored.columns]
        top = scored.nlargest(TOP_N_HEX * 2, "opportunity_score")[cols].copy()
        top["profile"] = profile
        rows.append(top)

    if not rows:
        logger.warning("  nenhum dado scored para top_areas")
        return pd.DataFrame()

    result = _round_floats(pd.concat(rows, ignore_index=True))
    out = DATA_OUTPUTS / "top_areas.csv"
    result.to_csv(out, index=False, encoding="utf-8")
    logger.info(f"  top_areas.csv: {len(result)} linhas")
    return result


def run_export_outputs() -> None:
    export_hex_score()
    export_bairro_score()
    export_top_areas()


if __name__ == "__main__":
    setup_logging()
    run_export_outputs()
