"""
build_insights.py — agregações pré-computadas para a UI.

Gera `data/outputs/insights.json` com KPIs da cidade, KPIs e distribuições
por perfil, top hex, top "melhor oportunidade", ranking por bairro,
melhor perfil por bairro e correlações entre features. É essa camada que
transforma o mapa em respostas — não obriga o usuário a ler o dado bruto.
"""
from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))

from config import (
    DATA_OUTPUTS,
    DATA_PROCESSED,
    FRONTEND_DATA,
    H3_RESOLUTION,
    PROFILE_RULES,
    QUADRANT_LABELS,
    TOP_N_BAIRRO,
    TOP_N_HEX,
)
from utils import setup_logging

logger = logging.getLogger(__name__)


def _load_scored(profile: str) -> pd.DataFrame | None:
    p = DATA_PROCESSED / f"hex_scored_{profile}.parquet"
    if not p.exists():
        return None
    return pd.read_parquet(p)


def _load_hex_bairro() -> pd.DataFrame:
    p = DATA_PROCESSED / "hex_bairro.parquet"
    if not p.exists():
        return pd.DataFrame(columns=["hex_id", "bairro_nome"])
    return pd.read_parquet(p)


def _round(v, n=4):
    try:
        if v is None or (isinstance(v, float) and (np.isnan(v) or np.isinf(v))):
            return None
        return round(float(v), n)
    except (TypeError, ValueError):
        return v


def _city_kpis(scored_by_profile: dict[str, pd.DataFrame],
               hex_bairro: pd.DataFrame) -> dict:
    any_df = next(iter(scored_by_profile.values()), None)
    total_hex = int(len(any_df)) if any_df is not None else 0
    total_bairros = int(hex_bairro["bairro_nome"].nunique()) if not hex_bairro.empty else 0
    return {
        "total_hex": total_hex,
        "total_bairros": total_bairros,
        "h3_resolution": H3_RESOLUTION,
        "profiles": list(PROFILE_RULES.keys()),
    }


def _profile_kpis(df: pd.DataFrame) -> dict:
    cls = df["opportunity_class"].value_counts().to_dict()
    qd = df["strategic_quadrant"].value_counts().to_dict()
    return {
        "score_mean": _round(df["opportunity_score"].mean()),
        "score_std":  _round(df["opportunity_score"].std()),
        "score_p25":  _round(df["opportunity_score"].quantile(0.25)),
        "score_p50":  _round(df["opportunity_score"].quantile(0.50)),
        "score_p75":  _round(df["opportunity_score"].quantile(0.75)),
        "score_p90":  _round(df["opportunity_score"].quantile(0.90)),
        "class_counts": {
            "alta":  int(cls.get("alta", 0)),
            "media": int(cls.get("media", 0)),
            "baixa": int(cls.get("baixa", 0)),
        },
        "quadrant_counts": {
            "sweet_spot": int(qd.get("sweet_spot", 0)),
            "saturated":  int(qd.get("saturated", 0)),
            "emerging":   int(qd.get("emerging", 0)),
            "avoid":      int(qd.get("avoid", 0)),
        },
        "feature_means": {
            "market_potential":     _round(df["market_potential"].mean()),
            "accessibility_score":  _round(df["accessibility_score"].mean()),
            "urban_attractiveness": _round(df["urban_attractiveness"].mean()),
            "competition_pressure": _round(df["competition_pressure"].mean()),
            "restriction_penalty":  _round(df["restriction_penalty"].mean()),
            "cnae_diversity":       _round(df.get("cnae_diversity", pd.Series([0])).mean()),
        },
        "context_means": {
            "ubs_count_800m":         _round(df.get("ubs_count_800m",         pd.Series([0])).mean()),
            "embark_total_800m":      _round(df.get("embark_total_800m",      pd.Series([0])).mean()),
            "total_estabelecimentos": _round(df.get("total_estabelecimentos", pd.Series([0])).mean()),
            "amenities_score":        _round(df.get("amenities_score",        pd.Series([0])).mean()),
        },
    }


def _hex_to_dict(row: pd.Series) -> dict:
    def _g(k, default=None):
        v = row.get(k, default)
        return v if pd.notna(v) else default
    return {
        "hex_id": str(_g("hex_id")),
        "bairro": _g("bairro_nome"),
        "opportunity_score": _round(_g("opportunity_score")),
        "opportunity_percentile": _round(_g("opportunity_percentile")),
        "opportunity_class": str(_g("opportunity_class", "")),
        "strategic_quadrant": str(_g("strategic_quadrant", "")),
        "market_potential":     _round(_g("market_potential")),
        "accessibility_score":  _round(_g("accessibility_score")),
        "urban_attractiveness": _round(_g("urban_attractiveness")),
        "competition_pressure": _round(_g("competition_pressure")),
        "restriction_penalty":  _round(_g("restriction_penalty")),
        "top_positive_factor":  _g("top_positive_factor"),
        "top_negative_factor":  _g("top_negative_factor"),
        "regulation_summary":   _g("regulation_summary"),
        "zona_principal":       _g("zona_principal"),
        # Contexto rico
        "total_estabelecimentos": int(_g("total_estabelecimentos", 0) or 0),
        "embark_total_800m":      int(_g("embark_total_800m", 0) or 0),
        "ubs_count_800m":         int(_g("ubs_count_800m", 0) or 0),
        "amenities_score":        _round(_g("amenities_score")),
        "populacao":              int(_g("populacao", 0) or 0),
    }


def _top_hex(df: pd.DataFrame, hex_bairro: pd.DataFrame, n: int) -> list[dict]:
    if "bairro_nome" not in df.columns and not hex_bairro.empty:
        df = df.merge(hex_bairro, on="hex_id", how="left")
    top = df.nlargest(n, "opportunity_score")
    return [_hex_to_dict(r) for _, r in top.iterrows()]


def _top_sweet_spots(df: pd.DataFrame, hex_bairro: pd.DataFrame, n: int) -> list[dict]:
    if "bairro_nome" not in df.columns and not hex_bairro.empty:
        df = df.merge(hex_bairro, on="hex_id", how="left")
    sweet = df[df["strategic_quadrant"] == "sweet_spot"]
    return [_hex_to_dict(r) for _, r in sweet.nlargest(n, "opportunity_score").iterrows()]


def _top_bairros(df: pd.DataFrame, hex_bairro: pd.DataFrame, n: int) -> list[dict]:
    if hex_bairro.empty and "bairro_nome" not in df.columns:
        return []
    if "bairro_nome" in df.columns:
        merged = df.dropna(subset=["bairro_nome"])
    else:
        merged = df.merge(hex_bairro, on="hex_id", how="left").dropna(subset=["bairro_nome"])
    agg = (
        merged.groupby("bairro_nome")
        .agg(
            score_mean=("opportunity_score", "mean"),
            score_max=("opportunity_score", "max"),
            score_p75=("opportunity_score", lambda s: s.quantile(0.75)),
            hex_count=("hex_id", "count"),
            high_count=("opportunity_class", lambda s: (s == "alta").sum()),
            sweet_count=("strategic_quadrant", lambda s: (s == "sweet_spot").sum()),
        )
        .reset_index()
    )
    # bairros com ≥2 hex evitam viés de bairros minúsculos
    agg = agg[agg["hex_count"] >= 2]
    top = agg.nlargest(n, "score_mean")
    return [
        {
            "bairro_nome": str(r["bairro_nome"]),
            "score_mean": _round(r["score_mean"]),
            "score_max": _round(r["score_max"]),
            "score_p75": _round(r["score_p75"]),
            "hex_count": int(r["hex_count"]),
            "high_count": int(r["high_count"]),
            "sweet_count": int(r["sweet_count"]),
        }
        for _, r in top.iterrows()
    ]


def _best_fit_by_bairro(scored_by_profile: dict[str, pd.DataFrame],
                        hex_bairro: pd.DataFrame) -> list[dict]:
    """Para cada bairro, qual perfil tem o maior score médio."""
    if hex_bairro.empty:
        return []
    rows = []
    for profile, df in scored_by_profile.items():
        if "bairro_nome" in df.columns:
            merged = df.dropna(subset=["bairro_nome"])
        else:
            merged = df.merge(hex_bairro, on="hex_id", how="left").dropna(subset=["bairro_nome"])
        agg = merged.groupby("bairro_nome")["opportunity_score"].mean().reset_index()
        agg["profile"] = profile
        rows.append(agg)
    if not rows:
        return []
    long = pd.concat(rows, ignore_index=True)
    idx = long.groupby("bairro_nome")["opportunity_score"].idxmax()
    best = long.loc[idx].reset_index(drop=True)
    return [
        {
            "bairro_nome": str(r["bairro_nome"]),
            "best_profile": str(r["profile"]),
            "score_mean": _round(r["opportunity_score"]),
        }
        for _, r in best.iterrows()
    ]


def _feature_correlations(df: pd.DataFrame) -> dict:
    cols = ["market_potential", "accessibility_score", "urban_attractiveness",
            "competition_pressure", "restriction_penalty",
            "opportunity_score"]
    cols = [c for c in cols if c in df.columns]
    corr = df[cols].corr().round(3)
    return {c: corr[c].dropna().to_dict() for c in cols}


def build_insights() -> dict:
    hex_bairro = _load_hex_bairro()
    scored_by_profile = {p: _load_scored(p) for p in PROFILE_RULES}
    scored_by_profile = {p: d for p, d in scored_by_profile.items() if d is not None}

    if not scored_by_profile:
        raise RuntimeError("Nenhum hex_scored_{profile}.parquet encontrado.")

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "city_kpis": _city_kpis(scored_by_profile, hex_bairro),
        "quadrant_labels": QUADRANT_LABELS,
        "by_profile": {},
    }

    for profile, df in scored_by_profile.items():
        payload["by_profile"][profile] = {
            "label": PROFILE_RULES[profile]["label"],
            "kpis": _profile_kpis(df),
            "top_hex": _top_hex(df, hex_bairro, TOP_N_HEX),
            "top_sweet_spots": _top_sweet_spots(df, hex_bairro, TOP_N_HEX),
            "top_bairros": _top_bairros(df, hex_bairro, TOP_N_BAIRRO),
            "feature_correlations": _feature_correlations(df),
        }

    payload["best_fit_by_bairro"] = _best_fit_by_bairro(scored_by_profile, hex_bairro)

    DATA_OUTPUTS.mkdir(parents=True, exist_ok=True)
    out_path = DATA_OUTPUTS / "insights.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info(f"  insights.json: {out_path.stat().st_size // 1024} KB")

    # versão minificada para o front (mesma estrutura, sem indent)
    FRONTEND_DATA.mkdir(parents=True, exist_ok=True)
    (FRONTEND_DATA / "insights.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    return payload


def run_build_insights() -> dict:
    payload = build_insights()
    n_profiles = len(payload.get("by_profile", {}))
    logger.info(
        f"  {n_profiles} perfis · {payload['city_kpis']['total_hex']} hex · "
        f"{payload['city_kpis']['total_bairros']} bairros"
    )
    return payload


if __name__ == "__main__":
    setup_logging()
    run_build_insights()
