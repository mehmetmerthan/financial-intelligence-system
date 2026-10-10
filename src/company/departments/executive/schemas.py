"""Executive validators: code checks the CEO's PredictionSet (docs/versions/v0.md §5.3).

Exact rules: 0-5 picks, only today's successfully assessed tickers that the analyst rated `up` (the CEO has no data
beyond the assessments, so it cannot overrule the direction), each ticker once, ranks 1..n without gaps, a reason
when there is no pick. Word limits are nominal (core/limits.py).
"""
from __future__ import annotations

from company.core.contracts import PredictionSet
from company.core.limits import check_words

MAX_PICKS = 5
PICK_NOMINAL = {"thesis": 60, "invalidation": 40, "rationale_tr": 60}
DAY_NOMINAL = {"rejected_note": 40, "no_pick_reason": 60}


def prediction_set_validator(directions: dict[str, str]):
    """`directions`: today's successfully assessed tickers -> the analyst's direction."""
    assessed = {t.upper(): d for t, d in directions.items()}
    rated_up = sorted(t for t, d in assessed.items() if d == "up")

    def validate(v: PredictionSet) -> list[str]:
        errors: list[str] = []
        picks = v.predictions
        if len(picks) > MAX_PICKS:
            errors.append(f"predictions: {len(picks)} given; at most {MAX_PICKS}")
        tickers = [p.ticker.upper() for p in picks]
        for t in tickers:
            if t not in assessed:
                errors.append(f"prediction {t}: not one of today's assessed candidates {sorted(assessed)}")
            elif assessed[t] != "up":
                errors.append(f"prediction {t}: the analyst rated it {assessed[t]}; only candidates rated up can be "
                              f"picked ({', '.join(rated_up) or 'none today'})")
        if len(tickers) != len(set(tickers)):
            errors.append("predictions: each ticker once")
        if sorted(p.rank for p in picks) != list(range(1, len(picks) + 1)):
            errors.append("predictions: ranks must be 1, 2, 3, ... without gaps or repeats")
        for p in picks:
            for name, nominal in PICK_NOMINAL.items():
                check_words(errors, f"prediction {p.ticker} {name}", getattr(p, name), nominal)
        if not picks and not v.no_pick_reason.strip():
            errors.append("no_pick_reason: explain why there is no pick today")
        for name, nominal in DAY_NOMINAL.items():
            check_words(errors, name, getattr(v, name), nominal)
        return errors
    return validate
