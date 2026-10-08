"""Executive validators: code checks the CEO's PredictionSet (docs/versions/v0.md §5.3).

Exact rules: 0-5 picks, only today's successfully assessed tickers, each ticker once, ranks 1..n without gaps,
a reason when there is no pick. Word limits are nominal (core/limits.py).
"""
from __future__ import annotations

from company.core.contracts import PredictionSet
from company.core.limits import check_words

MAX_PICKS = 5
NOMINAL = {"thesis": 60, "invalidation": 40, "rejected_note": 30, "rationale_tr": 60, "no_pick_reason": 60}


def prediction_set_validator(assessed: set[str]):
    def validate(v: PredictionSet) -> list[str]:
        errors: list[str] = []
        picks = v.predictions
        if len(picks) > MAX_PICKS:
            errors.append(f"predictions: {len(picks)} given; at most {MAX_PICKS}")
        tickers = [p.ticker.upper() for p in picks]
        for t in tickers:
            if t not in assessed:
                errors.append(f"prediction {t}: not one of today's assessed candidates {sorted(assessed)}")
        if len(tickers) != len(set(tickers)):
            errors.append("predictions: each ticker once")
        if sorted(p.rank for p in picks) != list(range(1, len(picks) + 1)):
            errors.append("predictions: ranks must be 1, 2, 3, ... without gaps or repeats")
        for p in picks:
            for name, nominal in NOMINAL.items():
                if name != "no_pick_reason":
                    check_words(errors, f"prediction {p.ticker} {name}", getattr(p, name), nominal)
        if not picks and not v.no_pick_reason.strip():
            errors.append("no_pick_reason: explain why there is no pick today")
        check_words(errors, "no_pick_reason", v.no_pick_reason, NOMINAL["no_pick_reason"])
        return errors
    return validate
