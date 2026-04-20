"""
enrich_mobility.py — métricas de mobilidade por hexágono.

Combina paradas de ônibus, embarque diário e malha viária para gerar
distância à parada mais próxima, contagem em buffers de 400/800m,
embarque agregado por raio, decaimento exponencial de acessibilidade e
extensão viária total dentro do hex.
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

from config import (
    ACCESSIBILITY_DECAY_M,
    BUFFER_400M,
    BUFFER_800M,
    CRS_PROJ,
    DATA_PROCESSED,
)
from utils import load_geodataframe, save_parquet, setup_logging

logger = logging.getLogger(__name__)


def _load_hex_centroids() -> tuple[gpd.GeoDataFrame, np.ndarray]:
    gdf = load_geodataframe(DATA_PROCESSED / "hex_grid.geojson", crs_target=CRS_PROJ)
    if gdf is None:
        raise FileNotFoundError("hex_grid.geojson não encontrado.")
    centroids = np.array([(g.centroid.x, g.centroid.y) for g in gdf.geometry])
    return gdf, centroids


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


def enrich_mobility() -> pd.DataFrame:
    hex_gdf, centroids = _load_hex_centroids()
    stops_gdf = _read_geoparquet(DATA_PROCESSED / "pontos_onibus.parquet")
    embarque_gdf = _read_geoparquet(DATA_PROCESSED / "embarque.parquet")
    trecho_gdf = _read_geoparquet(DATA_PROCESSED / "trecho_logradouro.parquet")

    result = hex_gdf[["hex_id"]].copy()

    if stops_gdf is not None and len(stops_gdf) > 0:
        stop_coords = np.array([(g.x, g.y) for g in stops_gdf.geometry])
        tree = cKDTree(stop_coords)

        dist_nearest, _ = tree.query(centroids, k=1)
        result["dist_to_nearest_bus_stop"] = dist_nearest.round(1)
        result["accessibility_decay"] = np.exp(-dist_nearest / ACCESSIBILITY_DECAY_M).round(4)

        result["bus_stop_count_400m"] = [len(x) for x in tree.query_ball_point(centroids, BUFFER_400M)]
        result["bus_stop_count_800m"] = [len(x) for x in tree.query_ball_point(centroids, BUFFER_800M)]
    else:
        logger.warning("  paradas ausentes — métricas zeradas")
        result["dist_to_nearest_bus_stop"] = np.nan
        result["accessibility_decay"] = 0.0
        result["bus_stop_count_400m"] = 0
        result["bus_stop_count_800m"] = 0

    if embarque_gdf is not None and "embarque_estimado" in embarque_gdf.columns and len(embarque_gdf) > 0:
        try:
            joined = gpd.sjoin(
                embarque_gdf[["embarque_estimado", "geometry"]],
                hex_gdf[["hex_id", "geometry"]],
                how="left", predicate="within",
            ).dropna(subset=["hex_id"])
            emb_hex = joined.groupby("hex_id")["embarque_estimado"].sum().rename("embark_total_hex")
            result = result.merge(emb_hex, on="hex_id", how="left")
            result["embark_total_hex"] = result["embark_total_hex"].fillna(0.0).round(0)

            emb_coords = np.array([(g.x, g.y) for g in embarque_gdf.geometry])
            emb_vals = embarque_gdf["embarque_estimado"].values.astype(float)
            tree_emb = cKDTree(emb_coords)
            i_400 = tree_emb.query_ball_point(centroids, BUFFER_400M)
            i_800 = tree_emb.query_ball_point(centroids, BUFFER_800M)
            result["embark_total_400m"] = [float(emb_vals[ix].sum()) for ix in i_400]
            result["embark_total_800m"] = [float(emb_vals[ix].sum()) for ix in i_800]

            logger.info(f"  embarque: ∑{result['embark_total_800m'].sum():,.0f}/dia em raio 800m")
        except Exception as e:
            logger.warning(f"  embarque sjoin falhou: {e}")
            result["embark_total_hex"] = 0.0
            result["embark_total_400m"] = 0.0
            result["embark_total_800m"] = 0.0
    else:
        result["embark_total_hex"] = 0.0
        result["embark_total_400m"] = 0.0
        result["embark_total_800m"] = 0.0

    if trecho_gdf is not None and len(trecho_gdf) > 0:
        try:
            trecho_proj = trecho_gdf[["geometry"]].copy()
            trecho_proj["road_len"] = trecho_proj.geometry.length
            joined_t = gpd.sjoin(trecho_proj, hex_gdf[["hex_id", "geometry"]],
                                 how="left", predicate="intersects")
            road_len = joined_t.groupby("hex_id")["road_len"].sum().reset_index()
            road_len.columns = ["hex_id", "road_length_m"]
            result = result.merge(road_len, on="hex_id", how="left")
            result["road_length_m"] = result["road_length_m"].fillna(0).round(1)
        except Exception as e:
            logger.warning(f"  extensão viária falhou: {e}")
            result["road_length_m"] = 0.0
    else:
        result["road_length_m"] = 0.0

    save_parquet(result, DATA_PROCESSED / "hex_mobility.parquet")
    return result


def run_enrich_mobility() -> pd.DataFrame:
    return enrich_mobility()


if __name__ == "__main__":
    setup_logging()
    run_enrich_mobility()
