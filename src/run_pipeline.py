"""
run_pipeline.py — orquestrador do ETL.

Executa em ordem: extract → standardize → generate_grid → enrich (econômico,
mobilidade, regulatório, amenidades) → build_features → calculate_score →
build_insights → export_outputs. Falhas em uma etapa não derrubam as
posteriores se houver dado processado válido.

Uso:
  python src/run_pipeline.py
  python src/run_pipeline.py --skip-extract
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from utils import setup_logging

setup_logging()
logger = logging.getLogger("pipeline")


def _run_step(name: str, func) -> tuple[bool, float]:
    logger.info(f"\n── {name}")
    t0 = time.time()
    try:
        func()
        elapsed = time.time() - t0
        logger.info(f"   ok ({elapsed:.1f}s)")
        return True, elapsed
    except Exception as e:
        elapsed = time.time() - t0
        logger.error(f"   FALHOU em {elapsed:.1f}s: {e}", exc_info=True)
        return False, elapsed


def main() -> None:
    parser = argparse.ArgumentParser(description="BH Investment Score — pipeline ETL")
    parser.add_argument("--skip-extract", action="store_true",
                        help="usa data/raw já presente no disco")
    args = parser.parse_args()

    from extract import run_extract
    from standardize import run_standardize
    from generate_grid import run_generate_grid
    from enrich_economic import run_enrich_economic
    from enrich_mobility import run_enrich_mobility
    from enrich_regulation import run_enrich_regulation
    from enrich_amenities import run_enrich_amenities
    from build_features import run_build_features
    from calculate_score import run_calculate_score
    from build_insights import run_build_insights
    from export_outputs import run_export_outputs

    steps = []
    if not args.skip_extract:
        steps.append(("1. extração",                    run_extract))
    steps.extend([
        ("2. padronização",                  run_standardize),
        ("3. grade hexagonal H3",            run_generate_grid),
        ("4. enriquecimento econômico",      run_enrich_economic),
        ("5. enriquecimento mobilidade",     run_enrich_mobility),
        ("6. enriquecimento regulatório",    run_enrich_regulation),
        ("7. enriquecimento amenidades",     run_enrich_amenities),
        ("8. feature engineering",           run_build_features),
        ("9. cálculo de score",              run_calculate_score),
        ("10. insights",                     run_build_insights),
        ("11. exportação",                   run_export_outputs),
    ])

    t_total = time.time()
    results: list[tuple[str, bool, float]] = []
    for name, func in steps:
        ok, elapsed = _run_step(name, func)
        results.append((name, ok, elapsed))

    logger.info(f"\nconcluído em {time.time() - t_total:.1f}s")
    for name, ok, dur in results:
        logger.info(f"  {'ok ' if ok else 'err'}  {name:<38s} {dur:>6.1f}s")

    failed = [n for n, ok, _ in results if not ok]
    if failed:
        logger.warning(f"\n{len(failed)} etapa(s) com falha. Verifique os logs.")
        sys.exit(1)
    logger.info("\noutputs em data/outputs/. front: cd frontend && python -m http.server 8000")


if __name__ == "__main__":
    main()
