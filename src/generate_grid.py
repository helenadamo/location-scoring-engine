"""
generate_grid.py — grade hexagonal H3 sobre Belo Horizonte.

Carrega o limite municipal a partir de `bairro_oficial`, gera hexágonos H3
na resolução configurada, recorta ao limite, calcula área em metros e
associa cada hex ao bairro predominante por área. Compatível com h3-py v3 e v4.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import geopandas as gpd
import h3
from shapely.geometry import Polygon, mapping

sys.path.insert(0, str(Path(__file__).parent))

from config import CRS_GEO, CRS_PROJ, DATA_PROCESSED, H3_RESOLUTION
from utils import load_geodataframe, save_geojson, save_parquet, setup_logging

logger = logging.getLogger(__name__)


# detecção da versão do h3 (a v4 expôs cell_to_boundary; a v3 não)
_H3_V4 = hasattr(h3, "cell_to_boundary") and not hasattr(h3, "h3_to_geo_boundary")


def _polyfill(geojson_dict: dict, res: int) -> list[str]:
    if _H3_V4:
        try:
            return list(h3.geo_to_cells(geojson_dict, res))
        except Exception:
            from h3 import LatLngPoly  # type: ignore[attr-defined]
            coords = geojson_dict["coordinates"][0]
            poly = LatLngPoly([(lat, lng) for lng, lat in coords])
            return list(h3.polygon_to_cells(poly, res))
    return list(h3.polyfill_geojson(geojson_dict, res))


def _hex_polygon(hex_id: str) -> Polygon:
    if _H3_V4:
        return Polygon([(lng, lat) for lat, lng in h3.cell_to_boundary(hex_id)])
    return Polygon(h3.h3_to_geo_boundary(hex_id, geo_json=True))


def generate_grid(bairro_gdf: gpd.GeoDataFrame | None = None) -> gpd.GeoDataFrame:
    if bairro_gdf is None:
        path = DATA_PROCESSED / "bairro_oficial.geojson"
        if not path.exists():
            raise FileNotFoundError(
                f"{path} não encontrado — rode standardize primeiro."
            )
        bairro_gdf = load_geodataframe(path, crs_target=CRS_GEO)
        if bairro_gdf is None:
            raise RuntimeError("falha ao carregar bairro_oficial.")

    municipio_geo = bairro_gdf.to_crs(CRS_GEO).geometry.union_all()

    logger.info(f"  H3 res {H3_RESOLUTION} (h3 v{'4' if _H3_V4 else '3'})")
    hex_ids: list[str] = []
    geoms = list(municipio_geo.geoms) if municipio_geo.geom_type == "MultiPolygon" else [municipio_geo]
    for part in geoms:
        hex_ids.extend(_polyfill(mapping(part), H3_RESOLUTION))
    hex_ids = list(dict.fromkeys(hex_ids))

    polys = [_hex_polygon(hid) for hid in hex_ids]
    gdf = gpd.GeoDataFrame({"hex_id": hex_ids, "geometry": polys}, crs=CRS_GEO)
    gdf = gdf[gdf.geometry.intersects(municipio_geo)].reset_index(drop=True)
    gdf["area_m2"] = gdf.to_crs(CRS_PROJ).geometry.area.round(1).values

    logger.info(f"  {len(gdf)} hexágonos após recorte ao município")
    save_geojson(gdf, DATA_PROCESSED / "hex_grid.geojson")

    _build_hex_bairro(gdf, bairro_gdf)
    return gdf


def _build_hex_bairro(hex_gdf: gpd.GeoDataFrame, bairro_gdf: gpd.GeoDataFrame) -> None:
    """hex_id → bairro_nome predominante (maior área de intersecção)."""
    try:
        hex_proj = hex_gdf.to_crs(CRS_PROJ)[["hex_id", "geometry"]].copy()
        bairro_proj = bairro_gdf.to_crs(CRS_PROJ)[["bairro_nome", "geometry"]].copy()
        joined = gpd.overlay(hex_proj, bairro_proj, how="intersection")
        joined["area_int"] = joined.geometry.area
        idx_max = joined.groupby("hex_id")["area_int"].idxmax()
        hex_bairro = joined.loc[idx_max, ["hex_id", "bairro_nome"]].reset_index(drop=True)
        save_parquet(hex_bairro, DATA_PROCESSED / "hex_bairro.parquet")
        logger.info(f"  hex_bairro: {len(hex_bairro)} associações")
    except Exception as e:
        logger.warning(f"  hex_bairro falhou: {e}")


def run_generate_grid() -> gpd.GeoDataFrame:
    return generate_grid()


if __name__ == "__main__":
    setup_logging()
    run_generate_grid()
