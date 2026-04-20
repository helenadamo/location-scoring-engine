"""
extract.py — download dos datasets abertos da PBH.

Fluxo:
1. Se já existem arquivos válidos em data/raw/{key}/ → pula (idempotente).
2. CKAN API (`package_show`) — tenta dados.pbh.gov.br e ckan.pbh.gov.br.
3. Seleciona até 2 melhores recursos por formato preferido.
4. Baixa com retry exponencial (User-Agent de browser); extrai se ZIP.
5. Se CKAN falhar, tenta URLs diretas; se tudo falhar, grava FAILED_{key}.log.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from config import (
    CKAN_PACKAGE_IDS,
    DATASET_URLS,
    DOWNLOAD_TIMEOUT,
    PREFERRED_FORMATS,
    RAW_DIRS,
)
from utils import (
    curl_get_json,
    download_file,
    extract_zip,
    has_curl,
    http_session,
    log_failed,
    setup_logging,
)

logger = logging.getLogger(__name__)


CKAN_HOSTS = [
    "https://dados.pbh.gov.br",
    "https://ckan.pbh.gov.br",
]


def _ckan_resources(package_id: str) -> list[dict]:
    """Lista recursos de um pacote CKAN (requests, com fallback curl)."""
    sess = http_session()
    for host in CKAN_HOSTS:
        try:
            resp = sess.get(f"{host}/api/3/action/package_show",
                            params={"id": package_id}, timeout=DOWNLOAD_TIMEOUT)
            if resp.status_code == 200:
                data = resp.json()
                if data.get("success"):
                    resources = data["result"].get("resources", [])
                    if resources:
                        logger.info(f"    CKAN {host}: {len(resources)} recurso(s)")
                        return resources
            elif resp.status_code != 403:
                logger.warning(f"    CKAN {host} HTTP {resp.status_code}")
        except Exception as e:
            logger.debug(f"    requests falhou em {host}: {e}")

        if has_curl():
            data = curl_get_json(f"{host}/api/3/action/package_show?id={package_id}")
            if data and data.get("success"):
                resources = data["result"].get("resources", [])
                if resources:
                    logger.info(f"    CKAN {host} (curl): {len(resources)} recurso(s)")
                    return resources
    return []


def _rank_resources(resources: list[dict], max_picks: int = 2) -> list[dict]:
    """Ordena por formato preferido e retorna no máximo `max_picks`."""
    by_fmt: dict[str, list[dict]] = {}
    for r in resources:
        by_fmt.setdefault((r.get("format") or "").upper(), []).append(r)

    picked: list[dict] = []
    for fmt in PREFERRED_FORMATS:
        for r in by_fmt.get(fmt, []):
            if r not in picked:
                picked.append(r)
                if len(picked) >= max_picks:
                    return picked
    return picked or resources[:max_picks]


def _filename_from_resource(resource: dict, dest_dir: Path) -> Path:
    name = resource.get("name") or resource.get("id", "resource")
    fmt = (resource.get("format") or "bin").lower()
    safe = "".join(c if c.isalnum() or c in "_-." else "_" for c in name)[:80]
    if not Path(safe).suffix:
        safe = f"{safe}.{fmt}"
    return dest_dir / safe


def _has_existing_data(dest_dir: Path) -> bool:
    if not dest_dir.exists():
        return False
    valid_exts = {".geojson", ".shp", ".csv", ".json", ".zip", ".xlsx", ".xls", ".parquet"}
    for p in dest_dir.rglob("*"):
        if p.is_file() and p.suffix.lower() in valid_exts and not p.name.startswith("FAILED_"):
            return True
    return False


def download_dataset(key: str, force: bool = False) -> tuple[bool, list[Path]]:
    """Baixa um dataset. Retorna (sucesso, arquivos)."""
    dest_dir: Path = RAW_DIRS[key]
    dest_dir.mkdir(parents=True, exist_ok=True)

    if not force and _has_existing_data(dest_dir):
        existing = [p for p in dest_dir.rglob("*") if p.is_file() and not p.name.startswith("FAILED_")]
        logger.info(f"\n[{key}] já presente: {len(existing)} arquivo(s) — pulando download.")
        return True, existing

    logger.info(f"\n[{key}] baixando...")

    package_id = CKAN_PACKAGE_IDS.get(key)
    if package_id:
        for resource in _rank_resources(_ckan_resources(package_id), max_picks=2):
            url = resource.get("url", "")
            if not url:
                continue
            dest = _filename_from_resource(resource, dest_dir)
            if download_file(url, dest):
                if dest.suffix.lower() == ".zip":
                    extract_zip(dest, dest_dir)
                return True, [dest]

    for url in DATASET_URLS.get(key, []):
        if "dados.pbh.gov.br/dataset/" in url and "resource" not in url:
            continue  # página de catálogo, não baixável direto
        fname = url.split("/")[-1].split("?")[0] or f"{key}.bin"
        dest = dest_dir / fname
        if download_file(url, dest):
            if dest.suffix.lower() == ".zip":
                extract_zip(dest, dest_dir)
            return True, [dest]

    log_failed(key, "CKAN e URLs diretas falharam.", dest_dir)
    logger.warning(f"  [{key}] FALHOU")
    return False, []


def run_extract(force: bool = False) -> None:
    datasets = list(RAW_DIRS.keys())
    results: dict[str, str] = {}

    for key in datasets:
        ok, _ = download_dataset(key, force=force)
        results[key] = "OK" if ok else "FALHOU"

    n_ok = sum(1 for v in results.values() if v == "OK")
    n_fail = len(results) - n_ok

    logger.info(f"\nresumo extração: {n_ok} OK · {n_fail} FALHOU")
    for k, v in results.items():
        logger.info(f"  {v:6s}  {k}")

    if n_fail == len(datasets):
        logger.warning(
            "\nnenhum dataset baixado. "
            "Verifique conexão ou baixe manualmente em https://dados.pbh.gov.br/ "
            "e coloque os arquivos em data/raw/{nome_do_dataset}/. "
            "Depois rode: python src/run_pipeline.py --skip-extract"
        )


if __name__ == "__main__":
    setup_logging()
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="re-baixa mesmo se já existe")
    args = parser.parse_args()
    run_extract(force=args.force)
