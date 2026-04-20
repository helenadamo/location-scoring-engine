"""
calculate_score.py — opportunity score por perfil.

Combina as 5 features do `build_features` em um score (soma ponderada),
deriva versões normalizadas e em percentil, classifica em alta/media/baixa,
posiciona o hex no quadrante estratégico (BCG-style com mediana dinâmica)
e marca os fatores que mais empurram score pra cima e pra baixo.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))

from config import (
    DATA_PROCESSED,
    PROFILE_RULES,
    QUADRANT_C_THRESHOLD,
    QUADRANT_M_THRESHOLD,
    SCORE_LABELS,
    SCORE_PERCENTILE_HIGH,
    SCORE_PERCENTILE_LOW,
    SCORE_WEIGHTS_BY_PROFILE,
)
from utils import normalize_0_1, percentile_rank, save_parquet, setup_logging

logger = logging.getLogger(__name__)

FEATURE_LABELS = {
    "market_potential":     "Potencial de Mercado",
    "accessibility_score":  "Acessibilidade",
    "urban_attractiveness": "Atratividade Urbana",
    "competition_pressure": "Pressão Competitiva",
    "restriction_penalty":  "Penalidade Regulatória",
}


def _classify_by_percentile(pct: pd.Series) -> pd.Series:
    bins = pd.Series(SCORE_LABELS[1], index=pct.index)
    bins[pct >= SCORE_PERCENTILE_HIGH] = SCORE_LABELS[2]
    bins[pct < SCORE_PERCENTILE_LOW] = SCORE_LABELS[0]
    return bins


def _strategic_quadrant(market: float, competition: float,
                        m_thr: float = QUADRANT_M_THRESHOLD,
                        c_thr: float = QUADRANT_C_THRESHOLD) -> str:
    high_m = market >= m_thr
    high_c = competition >= c_thr
    if high_m and not high_c:
        return "sweet_spot"
    if high_m and high_c:
        return "saturated"
    if not high_m and not high_c:
        return "emerging"
    return "avoid"


def _explainability(row: pd.Series, weights: dict[str, float]) -> tuple[str, str, str]:
    """Top 2 fatores positivos + 1 negativo, ranqueados por |peso| × valor."""
    pos = sorted(((f, abs(w) * row.get(f, 0)) for f, w in weights.items() if w > 0),
                 key=lambda x: x[1], reverse=True)
    neg = sorted(((f, abs(w) * row.get(f, 0)) for f, w in weights.items() if w < 0),
                 key=lambda x: x[1], reverse=True)
    return (
        FEATURE_LABELS.get(pos[0][0], pos[0][0]) if pos else "—",
        FEATURE_LABELS.get(pos[1][0], pos[1][0]) if len(pos) > 1 else "—",
        FEATURE_LABELS.get(neg[0][0], neg[0][0]) if neg else "—",
    )


def calculate_score(profile: str) -> pd.DataFrame:
    feat_path = DATA_PROCESSED / f"hex_features_{profile}.parquet"
    if not feat_path.exists():
        raise FileNotFoundError(f"features não encontradas: {feat_path}")

    df = pd.read_parquet(feat_path)
    weights = SCORE_WEIGHTS_BY_PROFILE[profile]

    raw_score = pd.Series(0.0, index=df.index)
    for feat, w in weights.items():
        if feat in df.columns:
            raw_score += w * pd.to_numeric(df[feat], errors="coerce").fillna(0)
        else:
            logger.warning(f"  feature ausente em {profile}: {feat}")

    df["opportunity_score"] = raw_score.round(4)
    df["opportunity_score_norm"] = normalize_0_1(raw_score).round(4)
    df["opportunity_percentile"] = percentile_rank(raw_score).round(4)

    mu, sd = raw_score.mean(), raw_score.std() or 1.0
    df["score_z"] = ((raw_score - mu) / sd).round(3)
    df["opportunity_class"] = _classify_by_percentile(df["opportunity_percentile"]).astype(str)

    # mediana do próprio perfil → comparação justa (perfis têm distribuições diferentes)
    m_thr = float(df["market_potential"].median())
    c_thr = float(df["competition_pressure"].median())
    df["strategic_quadrant"] = df.apply(
        lambda r: _strategic_quadrant(
            r.get("market_potential", 0), r.get("competition_pressure", 0),
            m_thr=m_thr, c_thr=c_thr,
        ),
        axis=1,
    )

    expl = df.apply(lambda r: _explainability(r, weights), axis=1, result_type="expand")
    df["top_positive_factor"]    = expl[0]
    df["second_positive_factor"] = expl[1]
    df["top_negative_factor"]    = expl[2]

    if "regulation_summary" not in df.columns:
        df["regulation_summary"] = "atencao"

    df["profile"] = profile
    save_parquet(df, DATA_PROCESSED / f"hex_scored_{profile}.parquet")

    logger.info(
        f"  {profile}: μ={raw_score.mean():.3f} σ={raw_score.std():.3f} · "
        f"classes={df['opportunity_class'].value_counts().to_dict()}"
    )
    return df


def run_calculate_score() -> dict[str, pd.DataFrame]:
    return {p: calculate_score(p) for p in PROFILE_RULES}


if __name__ == "__main__":
    setup_logging()
    run_calculate_score()
