"""Owner-facing reports in Turkish (docs/versions/v0.md §11): the daily report, incl. the calibration section.

Reports read the database only; they never call Finviz or an LLM. Numbers that do not exist are shown as "—".
"""
from __future__ import annotations

import datetime as dt
import math
from pathlib import Path
from typing import Any, Sequence
from zoneinfo import ZoneInfo

from sqlalchemy import select

from company.core.clock import NY
from company.llm.pricing import Price, estimate_tokens, worst_case_usd
from company.services.database.engine import Database
from company.services.database.tables import (AssessmentRow, BaselineRow, CandidateRow, DecisionRow, LlmCallRow,
                                              OutcomeRow, PredictionRow, PriceCaptureRow, RunRow, RunStepRow,
                                              ScreenRow)

IST = ZoneInfo("Europe/Istanbul")
FAR_FUTURE = dt.datetime(9999, 1, 1, tzinfo=dt.timezone.utc)
SCHEDULED_ISTANBUL = dt.time(15, 5)                     # Task Scheduler time (docs/how-to/schedule-daily-run.md)
STEP_NAMES = {0: "Ön kontrol", 1: "Fiyat yakalama", 2: "Sonuç ölçümü", 3: "Tarama ve adaylar", 6: "Rastgele kıyas grubu",
              4: "Değerlendirmeler", 5: "CEO kararı", 7: "Rapor"}
STATUS_TR = {"done": "tamam", "failed": "hata", "skipped": "atlandı", "late": "geç kalındı", "blocked": "engellendi",
             "budget_reached": "bütçe doldu", "pending": "bekliyor", "running": "yarım kaldı",
             "completed": "tamamlandı", "completed_with_issues": "sorunlarla tamamlandı",
             "preflight_failed": "ön kontrolde durdu", "assessed": "değerlendirildi", "refused": "model reddetti",
             "truncated": "çıktı kesildi", "budget_skipped": "bütçe nedeniyle atlandı", "proposed": "önerildi",
             "made": "karar verildi", "insufficient_input": "yetersiz girdi (3'ten az değerlendirme)",
             "measured": "ölçüldü", "missing_data": "veri eksik", "ticker_missing": "hisse bulunamadı"}
VERDICT_TR = {"genuine": "gerçek", "promotional": "promosyon", "mixed": "karışık", "no_recent_news": "yeni haber yok"}
DIRECTION_TR = {"up": "yukarı", "down": "aşağı", "unclear": "belirsiz"}
MOVE_TR = {"small": "küçük (<%5)", "medium": "orta (%5–15)", "large": "büyük (>%15)"}
CALIBRATION_CANDIDATES = 15
CALIBRATION_CAP = 4.0
PLANNING_CHARS = {"screener_specialist": 40_000, "news_analyst": 25_000, "ceo": 40_000}


def tr(value: Any) -> str:
    return STATUS_TR.get(str(value), str(value))


def pct(x: float | None) -> str:
    return "—" if x is None else f"%{x * 100:+.2f}"


def usd(x: float | None) -> str:
    return "—" if x is None else f"${x:.4f}"


def cell(text: Any) -> str:
    return str(text).replace("|", "/").replace("\n", " ")


def percentile(values: Sequence[float], q: float) -> float | None:
    """Nearest-rank percentile; None for no values."""
    v = sorted(values)
    if not v:
        return None
    return v[max(0, math.ceil(q / 100 * len(v)) - 1)]


def write_daily(db: Database, reports_dir: Path, run_id: str, calendar: Any,
                prices: dict[str, Price] | None = None, chars_per_token: float = 2.5) -> Path:
    text = daily_report(db, run_id, calendar, prices, chars_per_token)
    with db.session() as s:
        day = s.get(RunRow, run_id).trading_date
    reports_dir.mkdir(parents=True, exist_ok=True)
    path = reports_dir / f"daily-{day.isoformat()}.md"
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def daily_report(db: Database, run_id: str, calendar: Any, prices: dict[str, Price] | None = None,
                 chars_per_token: float = 2.5) -> str:
    with db.session() as s:
        run = s.get(RunRow, run_id)
        steps = {r.step: r for r in s.scalars(select(RunStepRow).where(RunStepRow.run_id == run_id))}
        decision = s.scalars(select(DecisionRow).where(DecisionRow.run_id == run_id)).first()
        picks = list(s.scalars(select(PredictionRow).where(PredictionRow.run_id == run_id)
                               .order_by(PredictionRow.rank)))
        cands = list(s.scalars(select(CandidateRow).where(CandidateRow.run_id == run_id).order_by(CandidateRow.id)))
        assessed = {a.ticker: a for a in s.scalars(select(AssessmentRow).where(AssessmentRow.run_id == run_id))}
        screens = {r.id: r for r in s.scalars(select(ScreenRow).where(ScreenRow.run_id == run_id))}
        baseline = s.scalars(select(BaselineRow).where(BaselineRow.run_id == run_id)).first()
        captures = list(s.scalars(select(PriceCaptureRow).where(PriceCaptureRow.run_id == run_id)))
        until = run.ended_at or FAR_FUTURE
        measured = list(s.scalars(select(OutcomeRow).where(OutcomeRow.measured_at >= run.started_at,
                                                           OutcomeRow.measured_at <= until)
                                  .order_by(OutcomeRow.subject_type, OutcomeRow.ticker, OutcomeRow.horizon)))
        calls = list(s.scalars(select(LlmCallRow).where(LlmCallRow.run_id == run_id).order_by(LlmCallRow.id)))
        lines = _header(run, steps)
        lines += _predictions(decision, picks)
        lines += _candidates(cands, assessed, screens)
        lines += _baseline(baseline)
        lines += _measurements(measured, captures)
        lines += _problems(run, steps, cands)
        lines += _spend(run, calls)
        if run.calibration:
            lines += _calibration(run, steps, calls, calendar, prices or {}, chars_per_token)
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------------------- sections
def _header(run: RunRow, steps: dict[int, RunStepRow]) -> list[str]:
    started = run.started_at.astimezone(NY)
    out = [f"# Günlük rapor — {run.trading_date} seansı", "",
           f"- Çalıştırma: `{run.id}` ({'deneme / dry run' if run.kind == 'dryrun' else run.kind}) — durum: "
           f"**{tr(run.status)}**",
           f"- Başlangıç: {started:%H:%M} New York ({run.started_at.astimezone(IST):%H:%M} İstanbul)",
           f"- Kohort anahtarı: `{run.cohort_key or '—'}`" + (" — **kalibrasyon çalıştırması**" if run.calibration
                                                               else ""),
           "- Not: v0 işlem yapmaz; bu rapor yalnızca tahminleri ve ölçümleri gösterir.", "", "## Adımlar", "",
           "| Adım | Durum | Not |", "|---|---|---|"]
    for sid in (0, 1, 2, 3, 6, 4, 5):
        r = steps.get(sid)
        out.append(f"| {sid} {STEP_NAMES[sid]} | {tr(r.status) if r else 'çalışmadı'} | {cell(r.note) if r else ''} |")
    return out + [""]


def _predictions(decision: DecisionRow | None, picks: list[PredictionRow]) -> list[str]:
    out = ["## Bugünün tahminleri", ""]
    if decision is None:
        return out + ["CEO adımı bu çalıştırmada karar üretmedi.", ""]
    if decision.status != "made":
        return out + [f"Karar yok: {tr(decision.status)}. {cell(decision.no_pick_reason)}", ""]
    if not picks:
        return out + [f"Bugün tahmin yok. Gerekçe: {cell(decision.no_pick_reason)}", ""]
    out += ["Tahminler yükseliş yönlüdür, 5 seans için; giriş fiyatı karar anından sonraki ilk açılıştır.", "",
            "| Sıra | Hisse | Kanaat (1–5) | Gerekçe |", "|---|---|---|---|"]
    out += [f"| {p.rank} | {p.ticker} | {p.conviction} | {cell(p.rationale_tr)} |" for p in picks]
    return out + ["", f"Karar zamanı: {decision.decided_at.astimezone(NY):%H:%M:%S} New York", ""]


def _candidates(cands: list[CandidateRow], assessed: dict[str, AssessmentRow],
                screens: dict[int, ScreenRow]) -> list[str]:
    out = ["## Adaylar ve değerlendirmeler", ""]
    if not cands:
        return out + ["Bu çalıştırmada aday önerilmedi.", ""]
    out += ["| Hisse | Tarama | Durum | Yön | Güven | Beklenen hareket | Haber | Özet |",
            "|---|---|---|---|---|---|---|---|"]
    for c in cands:
        a = assessed.get(c.ticker)
        sc = screens.get(c.screen_id)
        screen = (sc.preset or ", ".join(sc.filters) or "—") if sc else "—"
        if a:
            out.append(f"| {c.ticker} | {cell(screen)} | {tr(c.status)} | {DIRECTION_TR[a.direction]} | "
                       f"{a.confidence} | {MOVE_TR[a.expected_move]} | {VERDICT_TR[a.news_verdict]} | "
                       f"{cell(a.summary)} |")
        else:
            out.append(f"| {c.ticker} | {cell(screen)} | {tr(c.status)} | — | — | — | — | — |")
    return out + [""]


def _baseline(b: BaselineRow | None) -> list[str]:
    if b is None:
        return ["## Rastgele kıyas grubu", "", "Bu çalıştırmada kıyas grubu çekilmedi.", ""]
    return ["## Rastgele kıyas grubu", "",
            f"{', '.join(b.tickers) or '—'} (taramaların {b.universe_size} hissesinden, tohum {b.seed}).", ""]


def _measurements(measured: list[OutcomeRow], captures: list[PriceCaptureRow]) -> list[str]:
    out = ["## Fiyatlar ve ölçümler", ""]
    for c in captures:
        missing = sorted(set(c.requested) - set(c.returned) - set(c.failed_chunks))
        out.append(f"- Fiyat yakalama ({c.session}): {len(c.returned)}/{len(c.requested)} hisse"
                   + (f"; bulunamayan: {', '.join(missing)}" if missing else "")
                   + (f"; **yüklenemeyen: {', '.join(c.failed_chunks)}**" if c.failed_chunks else ""))
    if not captures:
        out.append("- Bu çalıştırmada fiyat yakalanmadı.")
    done = [o for o in measured if o.status == "measured"]
    gaps = [o for o in measured if o.status in ("missing_data", "ticker_missing")]
    out.append(f"- Bu çalıştırmada ölçülen sonuç: {len(done)}; veri eksik: "
               f"{sum(o.status == 'missing_data' for o in gaps)}; hisse bulunamadı: "
               f"{sum(o.status == 'ticker_missing' for o in gaps)}")
    if done:
        out += ["", "| Grup | Hisse | Ufuk (seans) | Getiri | SPY | Fazla getiri | İşaret |", "|---|---|---|---|---|---|---|"]
        group = {"prediction": "CEO", "candidate": "aday", "baseline": "rastgele"}
        out += [f"| {group[o.subject_type]} | {o.ticker} | {o.horizon} | {pct(o.ret)} | {pct(o.spy_return)} | "
                f"{pct(o.excess)} | {', '.join(o.flags) or ''} |" for o in done]
    return out + [""]


def _problems(run: RunRow, steps: dict[int, RunStepRow], cands: list[CandidateRow]) -> list[str]:
    items = list(run.notes)
    items += [f"Aday {c.ticker}: {tr(c.status)}" for c in cands
              if c.status in ("failed", "refused", "truncated", "late", "budget_skipped")]
    out = ["## Sorunlar", ""]
    return out + ([f"- {cell(i)}" for i in dict.fromkeys(items)] or ["Sorun yok."]) + [""]


def _spend(run: RunRow, calls: list[LlmCallRow]) -> list[str]:
    out = ["## Harcama ve token", "", "| Ajan | Çağrı | Girdi | Çıktı | Düşünme* | Önbellek yazma | Önbellek okuma | "
           "Maliyet | Gecikme (ort.) |", "|---|---|---|---|---|---|---|---|---|"]
    for agent in dict.fromkeys(c.agent for c in calls):
        rows = [c for c in calls if c.agent == agent]
        total = lambda f: sum(getattr(c, f) or 0 for c in rows)     # noqa: E731
        thinking = [c.thinking_tokens for c in rows if c.thinking_tokens is not None]
        lat = [c.latency_ms for c in rows if c.latency_ms is not None]
        cost = sum(c.cost_usd if c.cost_usd is not None else c.reserved_usd for c in rows)
        mean = f"{sum(lat) / len(lat) / 1000:.1f} sn" if lat else "—"
        out.append(f"| {agent} | {len(rows)} | {total('input_tokens')} | {total('output_tokens')} | "
                   f"{sum(thinking) if thinking else '—'} | {total('cache_write_tokens')} | "
                   f"{total('cache_read_tokens')} | {usd(cost)} | {mean} |")
    if not calls:
        out.append("| — | 0 | — | — | — | — | — | — | — |")
    out += ["", f"Çalıştırmanın toplam maliyeti: {usd(run.cost_usd)}; Finviz sayfa yüklemesi: {run.finviz_requests}.",
            "*Düşünme token'ları çıktının içindedir ve yalnızca API bildirdiğinde gösterilir.", ""]
    return out


def _calibration(run: RunRow, steps: dict[int, RunStepRow], calls: list[LlmCallRow], calendar: Any,
                 prices: dict[str, Price], chars_per_token: float) -> list[str]:
    out = ["## Kalibrasyon", "", "Bu çalıştırma, ajan başına token ve süre ölçmek içindir (sahip kararı 2026-10-08).",
           "", "| Ajan | Gecikme p50 / p95 / maks (sn) | Çıktı token p50 / p95 / maks | Önerilen max_tokens | "
           "Önerilen zaman aşımı |", "|---|---|---|---|---|"]
    suggested: dict[str, tuple[str, int]] = {}
    for agent in dict.fromkeys(c.agent for c in calls):
        rows = [c for c in calls if c.agent == agent and c.status in ("ok", "invalid_output")]
        lat = [c.latency_ms / 1000 for c in rows if c.latency_ms is not None]
        outp = [c.output_tokens for c in rows if c.output_tokens is not None]
        p95_out, p95_lat = percentile(outp, 95), percentile(lat, 95)
        tokens = int(math.ceil(1.5 * p95_out / 1000) * 1000) if p95_out else None
        timeout = int(math.ceil(2 * p95_lat)) if p95_lat else None
        if tokens:
            suggested[agent] = (rows[0].model, tokens)
        f = lambda v: "—" if v is None else f"{v:.0f}"          # noqa: E731
        out.append(f"| {agent} | {f(percentile(lat, 50))} / {f(p95_lat)} / {f(max(lat) if lat else None)} | "
                   f"{f(percentile(outp, 50))} / {f(p95_out)} / {f(max(outp) if outp else None)} | "
                   f"{tokens or '—'} | {timeout or '—'} sn |")
    lat_a = [c.latency_ms / 1000 for c in calls if c.agent == "news_analyst" and c.latency_ms is not None]
    if lat_a and run.trading_date:
        start = dt.datetime.combine(run.trading_date, SCHEDULED_ISTANBUL, IST).astimezone(NY)
        s4 = steps.get(4)
        before4 = ((s4.started_at - run.started_at).total_seconds() / 60) if s4 and s4.started_at else 0.0
        cutoff_time = dt.time.fromisoformat(str(run.config_snapshot.get("company", {}).get("run", {})
                                                .get("analyst_cutoff", "09:00")))
        cutoff = dt.datetime.combine(run.trading_date, cutoff_time, NY)
        available = (cutoff - start).total_seconds() / 60 - before4
        p50, p95 = percentile(lat_a, 50), percentile(lat_a, 95)
        out += ["", f"Adım 4 için {CALIBRATION_CANDIDATES} adayla tahmini süre: p50 ile "
                f"{CALIBRATION_CANDIDATES * p50 / 60:.0f} dk, p95 ile {CALIBRATION_CANDIDATES * p95 / 60:.0f} dk. "
                f"Planlanan başlangıç {start:%H:%M} New York, analist son saati {cutoff:%H:%M}; adım 0–3 bu çalıştırmada "
                f"{before4:.0f} dk sürdü, adım 4'e kalan süre yaklaşık {available:.0f} dk."]
    if suggested and prices:
        need = {"screener_specialist": 2, "news_analyst": 3, "ceo": 1}
        total = 0.0
        for agent, (model, tokens) in suggested.items():
            if agent in need and model in prices:
                est = estimate_tokens(PLANNING_CHARS[agent], chars_per_token)
                total += need[agent] * worst_case_usd(prices[model], est, tokens, model)
        verdict = "sığar" if total <= CALIBRATION_CAP else "sığmaz"
        out += ["", f"Önerilen max_tokens ile en küçük faydalı gün (2 tarama çağrısı, 3 analist, CEO) en kötü "
                f"durumda {usd(total)}: ${CALIBRATION_CAP:.0f} günlük tavana **{verdict}**."]
    return out + ["", "Bu değerler sahibin onayıyla `config/llm.yaml` ve ajan dosyalarına işlenir; değişiklik yeni "
                      "bir kohort başlatır.", ""]
