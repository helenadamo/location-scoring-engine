"""
enrich_amenities.py — equipamentos urbanos (saúde, praças, cultura, esporte).

Conta UBS/rede pública dentro e em raio (concorrência para o perfil saúde),
área de praças sobreposta ao hex e equipamentos culturais/esportivos
dentro e em buffer de 400m. Produz `amenities_score` (0-1) como atratividade
urbana extra e `public_health_pressure` como pressão competitiva para saúde.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).parent))

from config import BUFFER_400M, BUFFER_800M, CRS_PROJ, DATA_PROCESSED
from utils import load_geodataframe, normalize_0_1, save_parquet, setup_logging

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


def _count_within(points: gpd.GeoDataFrame | None, hex_gdf: gpd.GeoDataFrame, col_out: str) -> pd.DataFrame:
    if points is None or len(points) == 0:
        return pd.DataFrame({"hex_id": hex_gdf["hex_id"], col_out: 0})
    j = gpd.sjoin(
        points[["geometry"]],
        hex_gdf[["hex_id", "geometry"]],
        how="left", predicate="within",
    ).dropna(subset=["hex_id"])
    return j.groupby("hex_id").size().reset_index(name=col_out)


def _count_in_radius(points: gpd.GeoDataFrame | None, centroids: np.ndarray,
                     radius_m: float, col_out: str, hex_ids: pd.Series) -> pd.DataFrame:
    if points is None or len(points) == 0:
        return pd.DataFrame({"hex_id": hex_ids, col_out: 0})
    pts = np.array([(g.x, g.y) for g in points.geometry if hasattr(g, "x")])
    if len(pts) == 0:
        return pd.DataFrame({"hex_id": hex_ids, col_out: 0})
    counts = cKDTree(pts).query_ball_point(centroids, radius_m)
    return pd.DataFrame({"hex_id": hex_ids, col_out: [len(c) for c in counts]})


def enrich_amenities() -> pd.DataFrame:
    hex_gdf = load_geodataframe(DATA_PROCESSED / "hex_grid.geojson", crs_target=CRS_PROJ)
    if hex_gdf is None:
        raise FileNotFoundError("hex_grid.geojson não encontrado.")

    centroids = np.array([(g.centroid.x, g.centroid.y) for g in hex_gdf.geometry])
    hex_ids = hex_gdf["hex_id"]
    result = hex_gdf[["hex_id"]].copy()

    # saúde pública (UBS + restante da rede)
    saude = _read_geoparquet(DATA_PROCESSED / "rede_saude.parquet")
    if saude is not None and "sigla_categoria" in saude.columns and len(saude) > 0:
        ubs = saude[
            saude["sigla_categoria"].astype(str).str.upper()
                 .str.contains("UBS|CS|CENTRO", regex=True, na=False)
        ]
        logger.info(f"  rede_saude: {len(saude)} unidades · {len(ubs)} UBS/CS")
    else:
        ubs = saude

    result = (
        result.merge(_count_within(saude, hex_gdf, "saude_publica_count"), on="hex_id", how="left")
              .merge(_count_within(ubs, hex_gdf, "ubs_count"),             on="hex_id", how="left")
              .merge(_count_in_radius(ubs, centroids, BUFFER_800M, "ubs_count_800m", hex_ids),
                     on="hex_id", how="left")
    )
    for c in ("saude_publica_count", "ubs_count", "ubs_count_800m"):
        result[c] = result[c].fillna(0).astype(int)

    # praças (polígonos — mede área dentro do hex)
    praca = _read_geoparquet(DATA_PROCESSED / "praca.parquet")
    if praca is not None and len(praca) > 0:
        try:
            ov = gpd.overlay(
                hex_gdf[["hex_id", "geometry"]],
                praca[["geometry"]],
                how="intersection",
                keep_geom_type=False,
            )
            ov["area_int"] = ov.geometry.area
            agg = ov.groupby("hex_id").agg(
                praca_area_m2=("area_int", "sum"),
                praca_count=("area_int", "count"),
            ).reset_index()
            result = result.merge(agg, on="hex_id", how="left")
        except Exception as e:
            logger.warning(f"  praça overlay falhou: {e}")
            result["praca_area_m2"] = 0.0
            result["praca_count"] = 0
    else:
        result["praca_area_m2"] = 0.0
        result["praca_count"] = 0
    result["praca_area_m2"] = result["praca_area_m2"].fillna(0)
    result["praca_count"] = result["praca_count"].fillna(0).astype(int)

    cult = _read_geoparquet(DATA_PROCESSED / "equip_cultural.parquet")
    esp = _read_geoparquet(DATA_PROCESSED / "equip_esportivo.parquet")
    result = (
        result.merge(_count_within(cult, hex_gdf, "equip_cultural_count"), on="hex_id", how="left")
              .merge(_count_in_radius(cult, centroids, BUFFER_400M, "equip_cultural_400m", hex_ids),
                     on="hex_id", how="left")
              .merge(_count_within(esp, hex_gdf, "equip_esportivo_count"), on="hex_id", how="left")
              .merge(_count_in_radius(esp, centroids, BUFFER_400M, "equip_esportivo_400m", hex_ids),
                     on="hex_id", how="left")
    )
    for c in ("equip_cultural_count", "equip_cultural_400m",
              "equip_esportivo_count", "equip_esportivo_400m"):
        result[c] = result[c].fillna(0).astype(int)

    # mais UBS no entorno → mais saturação para o perfil saúde
    result["public_health_pressure"] = normalize_0_1(result["ubs_count_800m"]).round(4)

    cult_n  = normalize_0_1(result["equip_cultural_400m"])
    esp_n   = normalize_0_1(result["equip_esportivo_400m"])
    praca_n = normalize_0_1(result["praca_area_m2"])
    result["amenities_score"] = (0.4 * cult_n + 0.3 * esp_n + 0.3 * praca_n).round(4)

    save_parquet(result, DATA_PROCESSED / "hex_amenities.parquet")
    return result


def run_enrich_amenities() -> pd.DataFrame:
    return enrich_amenities()


if __name__ == "__main__":
    setup_logging()
    run_enrich_amenities()
