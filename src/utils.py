"""utilitários de IO, geo, normalização e validação."""
from __future__ import annotations

import json
import logging
import shutil
import subprocess
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import geopandas as gpd
import pandas as pd
import requests

from config import (
    CRS_FALLBACK_NO_CRS,
    CRS_GEO,
    CRS_PROJ,
    DOWNLOAD_BACKOFF_SECONDS,
    DOWNLOAD_RETRIES,
    DOWNLOAD_TIMEOUT,
)

logger = logging.getLogger(__name__)


def setup_logging(level: int = logging.INFO) -> None:
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
        datefmt="%H:%M:%S",
    )


# HTTP — PBH bloqueia o User-Agent padrão de python-requests; mascaramos como browser.
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
    "Connection": "keep-alive",
}

_session: requests.Session | None = None


def http_session() -> requests.Session:
    global _session
    if _session is None:
        _session = requests.Session()
        _session.headers.update(DEFAULT_HEADERS)
    return _session


# curl é usado como fallback porque a CDN da PBH faz fingerprinting TLS em python-requests.
_CURL_PATH = shutil.which("curl") or shutil.which("curl.exe")


def has_curl() -> bool:
    return _CURL_PATH is not None


def curl_download(url: str, dest: Path, timeout: int = DOWNLOAD_TIMEOUT) -> bool:
    if not has_curl():
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    cmd = [
        _CURL_PATH, "-sSL", "--fail",
        "-A", DEFAULT_HEADERS["User-Agent"],
        "-H", f"Accept-Language: {DEFAULT_HEADERS['Accept-Language']}",
        "--max-time", str(timeout),
        "-o", str(tmp),
        url,
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 5)
        if result.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0:
            tmp.replace(dest)
            logger.info(f"  baixado (curl): {dest.name} ({dest.stat().st_size // 1024} KB)")
            return True
        logger.warning(f"  curl rc={result.returncode}: {result.stderr.strip()[:200]}")
        if tmp.exists():
            tmp.unlink()
        return False
    except Exception as e:
        logger.warning(f"  curl exception: {e}")
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        return False


def curl_get_json(url: str, timeout: int = DOWNLOAD_TIMEOUT) -> dict | None:
    if not has_curl():
        return None
    cmd = [
        _CURL_PATH, "-sSL", "--fail",
        "-A", DEFAULT_HEADERS["User-Agent"],
        "-H", "Accept: application/json",
        "-H", f"Accept-Language: {DEFAULT_HEADERS['Accept-Language']}",
        "--max-time", str(timeout),
        url,
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 5)
        if result.returncode == 0 and result.stdout:
            return json.loads(result.stdout)
        return None
    except Exception:
        return None


def download_file(url: str, dest: Path, timeout: int = DOWNLOAD_TIMEOUT,
                  retries: int = DOWNLOAD_RETRIES) -> bool:
    """Baixa com retry exponencial. Em 403 (CDN block) cai para curl."""
    sess = http_session()
    blocked_403 = False
    for attempt in range(1, retries + 1):
        try:
            resp = sess.get(url, timeout=timeout, stream=True, allow_redirects=True)
            if resp.status_code == 403:
                blocked_403 = True
                resp.close()
                break
            resp.raise_for_status()
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_suffix(dest.suffix + ".part")
            with open(tmp, "wb") as f:
                for chunk in resp.iter_content(chunk_size=65536):
                    if chunk:
                        f.write(chunk)
            tmp.replace(dest)
            logger.info(f"  baixado: {dest.name} ({dest.stat().st_size // 1024} KB)")
            return True
        except Exception as e:
            wait = DOWNLOAD_BACKOFF_SECONDS ** attempt
            if attempt < retries:
                logger.warning(f"  tentativa {attempt}/{retries} falhou ({e}). retry em {wait}s")
                time.sleep(wait)
            else:
                logger.warning(f"  requests falhou: {e}")

    if blocked_403 or has_curl():
        if curl_download(url, dest, timeout):
            return True
    return False


def extract_zip(zip_path: Path, extract_to: Path) -> list[Path]:
    extracted: list[Path] = []
    try:
        with zipfile.ZipFile(zip_path, "r") as z:
            z.extractall(extract_to)
            extracted = [extract_to / n for n in z.namelist()]
        logger.info(f"  extraído: {zip_path.name} → {len(extracted)} arquivos")
    except Exception as e:
        logger.warning(f"  falha ao extrair {zip_path}: {e}")
    return extracted


def find_file(directory: Path, extensions: list[str]) -> Path | None:
    """Primeiro arquivo (busca recursiva) com uma das extensões dadas."""
    for ext in extensions:
        for p in directory.rglob(f"*.{ext}"):
            if p.is_file() and not p.name.startswith("FAILED_"):
                return p
    return None


# geo

def load_geodataframe(path: Path, crs_target: str = CRS_PROJ) -> gpd.GeoDataFrame | None:
    """Carrega shapefile/geojson e reprojeta. CRS ausente → assume EPSG:31983 (PBH)."""
    try:
        gdf = gpd.read_file(path)
        if gdf.crs is None:
            logger.warning(f"  CRS ausente em {path.name} — assumindo {CRS_FALLBACK_NO_CRS}")
            gdf = gdf.set_crs(CRS_FALLBACK_NO_CRS)
        gdf = gdf.to_crs(crs_target)
        gdf = gdf[gdf.geometry.notna() & gdf.geometry.is_valid].copy()
        logger.info(f"  {path.name}: {len(gdf)} registros (crs={crs_target})")
        return gdf
    except Exception as e:
        logger.warning(f"  falha ao carregar {path}: {e}")
        return None


def load_dataframe(path: Path) -> pd.DataFrame | None:
    """Carrega CSV ou parquet. Para CSV, tenta combinações de encoding/sep."""
    try:
        if path.suffix.lower() == ".parquet":
            df = pd.read_parquet(path)
            logger.info(f"  {path.name}: {len(df)} linhas, {df.shape[1]} colunas")
            return df

        attempts = [
            ("utf-8-sig", ","), ("utf-8-sig", ";"),
            ("utf-8", ","),     ("utf-8", ";"),
            ("latin-1", ","),   ("latin-1", ";"),
            ("utf-8-sig", "\t"),("utf-8", "|"),
        ]
        df = None
        last_err = None
        for enc, sep in attempts:
            try:
                df = pd.read_csv(path, dtype=str, encoding=enc, sep=sep,
                                 low_memory=False, on_bad_lines="skip")
                if df.shape[1] >= 2:
                    break
                df = None
            except Exception as e:
                last_err = e
                continue

        if df is None:
            raise RuntimeError(f"não foi possível parsear CSV (último erro: {last_err})")

        logger.info(f"  {path.name}: {len(df)} linhas, {df.shape[1]} colunas")
        return df
    except Exception as e:
        logger.warning(f"  falha ao carregar {path}: {e}")
        return None


def load_pbh_csv(
    path: Path,
    *,
    encoding: str | None = None,
    sep: str | None = None,
    geometry_col: str | None = None,
    x_col: str | None = None,
    y_col: str | None = None,
    crs: str = CRS_PROJ,
) -> "pd.DataFrame | gpd.GeoDataFrame | None":
    """Loader determinístico para CSVs PBH com encoding/sep explícitos.

    Converte para GeoDataFrame se houver coluna WKT ou X/Y.
    """
    if not path.exists():
        return None
    if encoding is None or sep is None:
        return load_csv_smart(path, default_crs=crs)
    try:
        df = pd.read_csv(path, dtype=str, encoding=encoding, sep=sep,
                         low_memory=False, on_bad_lines="skip")
    except Exception as e:
        logger.warning(f"  falha em {path.name} (enc={encoding} sep={sep!r}): {e}")
        return load_csv_smart(path, default_crs=crs)

    logger.info(f"  {path.name}: {len(df)} linhas, {df.shape[1]} colunas")

    if geometry_col and geometry_col in df.columns:
        from shapely import wkt as _wkt
        def _safe(s):
            try:
                if s is None or pd.isna(s) or not str(s).strip():
                    return None
                return _wkt.loads(str(s))
            except Exception:
                return None
        geoms = df[geometry_col].map(_safe)
        if geoms.notna().sum() > 0:
            gdf = gpd.GeoDataFrame(
                df.drop(columns=[geometry_col]),
                geometry=geoms.values,
                crs=crs,
            )
            gdf = gdf[gdf.geometry.notna() & gdf.geometry.is_valid].copy()
            logger.info(f"    → {len(gdf)} geometrias válidas (WKT em '{geometry_col}')")
            return gdf
        logger.warning(f"  WKT em '{geometry_col}' inválido — devolvendo como DataFrame")

    if x_col and y_col and x_col in df.columns and y_col in df.columns:
        x = pd.to_numeric(df[x_col].astype(str).str.replace(",", ".", regex=False), errors="coerce")
        y = pd.to_numeric(df[y_col].astype(str).str.replace(",", ".", regex=False), errors="coerce")
        mask = x.notna() & y.notna()
        if mask.sum() > 0:
            gdf = gpd.GeoDataFrame(
                df[mask].copy(),
                geometry=gpd.points_from_xy(x[mask], y[mask]),
                crs=crs,
            )
            logger.info(f"    → {len(gdf)} pontos via X/Y")
            return gdf

    return df


def load_csv_smart(path: Path, default_crs: str = CRS_PROJ) -> "pd.DataFrame | gpd.GeoDataFrame | None":
    """Fallback: tenta detectar coluna WKT ou lat/lon automaticamente."""
    df = load_dataframe(path)
    if df is None:
        return None

    cols_lower = {c.lower(): c for c in df.columns}
    wkt_col = next((cols_lower[c] for c in ("geometria", "geometry", "geom", "wkt", "the_geom")
                    if c in cols_lower), None)

    if wkt_col is not None:
        try:
            from shapely import wkt as _wkt
            def _safe_load(s):
                try:
                    if s is None or pd.isna(s) or not str(s).strip():
                        return None
                    return _wkt.loads(str(s))
                except Exception:
                    return None
            geoms = df[wkt_col].map(_safe_load)
            if geoms.notna().sum() > 0:
                gdf = gpd.GeoDataFrame(
                    df.drop(columns=[wkt_col]),
                    geometry=geoms.values,
                    crs=default_crs,
                )
                gdf = gdf[gdf.geometry.notna() & gdf.geometry.is_valid].copy()
                logger.info(f"  WKT em '{wkt_col}': {len(gdf)} geometrias")
                return gdf
        except Exception as e:
            logger.warning(f"  falha no parse WKT: {e}")

    lat_col = next((cols_lower[k] for k in cols_lower if "lat" in k and "plata" not in k), None)
    lon_col = next((cols_lower[k] for k in cols_lower
                    if k.startswith("lon") or k.startswith("lng") or "longi" in k), None)
    if lat_col and lon_col:
        try:
            lat = pd.to_numeric(df[lat_col].str.replace(",", ".", regex=False), errors="coerce")
            lon = pd.to_numeric(df[lon_col].str.replace(",", ".", regex=False), errors="coerce")
            mask = lat.notna() & lon.notna()
            if mask.sum() > 0:
                gdf = gpd.GeoDataFrame(
                    df[mask].copy(),
                    geometry=gpd.points_from_xy(lon[mask], lat[mask]),
                    crs=CRS_GEO,
                ).to_crs(default_crs)
                logger.info(f"  lat/lon: {len(gdf)} pontos")
                return gdf
        except Exception as e:
            logger.warning(f"  falha lat/lon: {e}")

    return df


def save_geojson(gdf: gpd.GeoDataFrame, path: Path, crs: str = CRS_GEO) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    out = gdf.to_crs(crs) if gdf.crs and gdf.crs.to_string() != crs else gdf
    out.to_file(path, driver="GeoJSON")
    logger.info(f"  → {path.name} ({len(out)} registros)")


def save_parquet(df: pd.DataFrame | gpd.GeoDataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(df, gpd.GeoDataFrame):
        df.to_parquet(path)
    else:
        df.to_parquet(path, index=False)
    logger.info(f"  → {path.name} ({len(df)} registros)")


# normalização

def normalize_0_1(series: pd.Series) -> pd.Series:
    """Min-max para [0, 1], resiliente a NaN e séries constantes."""
    s = pd.to_numeric(series, errors="coerce")
    mn, mx = s.min(), s.max()
    if pd.isna(mn) or pd.isna(mx) or mn == mx:
        return s.fillna(0) * 0
    return ((s - mn) / (mx - mn)).fillna(0)


def percentile_rank(series: pd.Series) -> pd.Series:
    """Rank percentil em [0, 1]. NaN viram 0."""
    s = pd.to_numeric(series, errors="coerce")
    return s.rank(pct=True, method="average").fillna(0)


def validate_columns(df: pd.DataFrame | gpd.GeoDataFrame, required: Iterable[str],
                     name: str = "dataset") -> bool:
    missing = [c for c in required if c not in df.columns]
    if missing:
        logger.warning(f"  [{name}] colunas ausentes: {missing}")
        return False
    return True


def log_failed(dataset_key: str, reason: str, log_dir: Path) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / f"FAILED_{dataset_key}.log").write_text(
        f"Dataset: {dataset_key}\nMotivo: {reason}\n"
        f"Timestamp: {datetime.now(timezone.utc).isoformat()}\n",
        encoding="utf-8",
    )
