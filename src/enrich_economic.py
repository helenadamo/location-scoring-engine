"""
enrich_economic.py — métricas econômicas por hexágono.

Para cada hex, agrega estabelecimentos (atividade econômica) e produz métricas
gerais (total, diversidade CNAE, porte, MEI/Simples, área utilizada) e
métricas por perfil de investimento (contagem do CNAE-alvo, complementares,
densidade e intensidade de concorrência).
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))

from config import CRS_PROJ, DATA_PROCESSED, PROFILE_RULES
from utils import load_geodataframe, save_parquet, setup_logging

logger = logging.getLogger(__name__)


def _load_hex_grid() -> gpd.GeoDataFrame:
    gdf = load_geodataframe(DATA_PROCESSED / "hex_grid.geojson", crs_target=CRS_PROJ)
    if gdf is None:
        raise FileNotFoundError("hex_grid.geojson não encontrado.")
    return gdf


def _load_atividade() -> gpd.GeoDataFrame | None:
    path = DATA_PROCESSED / "atividade_economica.parquet"
    if not path.exists():
        logger.warning("  atividade_economica.parquet ausente")
        return None
    try:
        gdf = gpd.read_parquet(path)
        if "geometry" not in gdf.columns:
            return None
        if gdf.crs is None:
            gdf = gdf.set_crs(CRS_PROJ)
        elif str(gdf.crs).upper() != CRS_PROJ.upper():
            gdf = gdf.to_crs(CRS_PROJ)
        gdf = gdf[gdf.geometry.notna() & gdf.geometry.is_valid]
        logger.info(f"  atividade_economica: {len(gdf)} estabelecimentos")
        return gdf
    except Exception as e:
        logger.warning(f"  falha ao carregar atividade: {e}")
        return None


def _empty_result(hex_gdf: gpd.GeoDataFrame) -> pd.DataFrame:
    """Saída zerada quando não há estabelecimentos — preserva schema."""
    result = hex_gdf[["hex_id"]].copy()
    for col in ("total_estabelecimentos", "cnae_diversity", "microempresa_count",
                "mei_count", "simples_count"):
        result[col] = 0
    for col in ("area_utilizada_total", "area_utilizada_p50"):
        result[col] = 0.0
    for profile in PROFILE_RULES:
        result[f"target_cnae_count_{profile}"] = 0
        result[f"complementary_count_{profile}"] = 0
        result[f"competition_density_{profile}"] = 0.0
        result[f"competition_intensity_{profile}"] = 0.0
    save_parquet(result, DATA_PROCESSED / "hex_economic.parquet")
    return result


def enrich_economic(hex_gdf: gpd.GeoDataFrame | None = None) -> pd.DataFrame:
    if hex_gdf is None:
        hex_gdf = _load_hex_grid()

    atv_gdf = _load_atividade()
    if atv_gdf is None or len(atv_gdf) == 0:
        return _empty_result(hex_gdf)

    for col, default in (("is_microempresa", 0), ("is_mei", 0),
                         ("is_simples", 0), ("area_utilizada", 0.0)):
        if col not in atv_gdf.columns:
            atv_gdf[col] = default

    logger.info(f"  sjoin: {len(atv_gdf)} pontos × {len(hex_gdf)} hex")
    joined = gpd.sjoin(atv_gdf, hex_gdf[["hex_id", "geometry"]],
                       how="left", predicate="within")
    joined = joined.dropna(subset=["hex_id"])
    joined["cnae"] = joined["cnae"].astype(str).str.strip().str[:7]

    base = (
        joined.groupby("hex_id")
        .agg(
            total_estabelecimentos=("id", "count"),
            cnae_diversity=("cnae", "nunique"),
            microempresa_count=("is_microempresa", "sum"),
            mei_count=("is_mei", "sum"),
            simples_count=("is_simples", "sum"),
            area_utilizada_total=("area_utilizada", "sum"),
            area_utilizada_p50=("area_utilizada", "median"),
        )
        .reset_index()
    )

    for profile, rules in PROFILE_RULES.items():
        target = {str(c)[:7] for c in rules["target_cnaes"]}
        comp = {str(c)[:7] for c in rules["complementary_cnaes"]}

        target_counts = (
            joined[joined["cnae"].isin(target)]
            .groupby("hex_id").size()
            .rename(f"target_cnae_count_{profile}")
        )
        comp_counts = (
            joined[joined["cnae"].isin(comp)]
            .groupby("hex_id").size()
            .rename(f"complementary_count_{profile}")
        )
        target_area = (
            joined[joined["cnae"].isin(target)]
            .groupby("hex_id")["area_utilizada"].sum()
            .rename(f"target_area_{profile}")
        )

        base = (
            base.merge(target_counts, on="hex_id", how="left")
                .merge(comp_counts,   on="hex_id", how="left")
                .merge(target_area,   on="hex_id", how="left")
        )
        base[f"target_cnae_count_{profile}"]  = base[f"target_cnae_count_{profile}"].fillna(0).astype(int)
        base[f"complementary_count_{profile}"] = base[f"complementary_count_{profile}"].fillna(0).astype(int)
        base[f"target_area_{profile}"]        = base[f"target_area_{profile}"].fillna(0.0)

        # densidade = % do mix do hex que é do CNAE-alvo
        base[f"competition_density_{profile}"] = (
            base[f"target_cnae_count_{profile}"] /
            base["total_estabelecimentos"].replace(0, 1)
        ).round(4)

        # intensidade = combinação contagem-relativa (60%) + área-relativa (40%);
        # captura tanto número quanto tamanho dos concorrentes
        norm_count = base[f"target_cnae_count_{profile}"] / max(1, base[f"target_cnae_count_{profile}"].max())
        norm_area  = base[f"target_area_{profile}"]      / max(1.0, base[f"target_area_{profile}"].max())
        base[f"competition_intensity_{profile}"] = (
            (0.6 * norm_count + 0.4 * norm_area).clip(0, 1).round(4)
        )

    result = hex_gdf[["hex_id"]].merge(base, on="hex_id", how="left")
    numeric_cols = [c for c in result.columns if c != "hex_id"]
    result[numeric_cols] = result[numeric_cols].fillna(0)

    save_parquet(result, DATA_PROCESSED / "hex_economic.parquet")

    for profile in PROFILE_RULES:
        col = f"target_cnae_count_{profile}"
        logger.info(
            f"    {profile}: ∑target={result[col].sum():.0f} · "
            f"max/hex={result[col].max():.0f} · "
            f"hex≥1={int((result[col]>0).sum())}"
        )
    return result


def run_enrich_economic() -> pd.DataFrame:
    return enrich_economic()


if __name__ == "__main__":
    setup_logging()
    run_enrich_economic()
