"""Owner-facing reports in Turkish (docs/versions/v0.md §11): the daily report, incl. the calibration section.

Reports read the database only; they never call Finviz or an LLM. Numbers that do not exist are shown as "—".
"""
from __future__ import annotations

import datetime as dt
import math
import statistics
from pathlib import Path
from typing import Any, Sequence
from zoneinfo import ZoneInfo

from sqlalchemy import select

from company.core.clock import NY
from company.llm.budget import BudgetGuard, full_day_worst_case
from company.llm.pricing import Price, estimate_tokens, worst_case_usd
from company.services.database.engine import Database
from company.services.database.tables import (AssessmentRow, BaselineRow, CandidateRow, DecisionRow, InsiderSignalRow, LlmCallRow,
                                              MessageRow, NewsItemRow, OpenOutcomeRow, OutcomeRow, PredictionRow,
                                              PriceCaptureRow, RunRow, RunStepRow, ScreenRow, TradeOutcomeRow)

IST = ZoneInfo("Europe/Istanbul")
GROUPS = ("ceo", "candidates", "baseline")
FAR_FUTURE = dt.datetime(9999, 1, 1, tzinfo=dt.timezone.utc)
SCHEDULED_ISTANBUL = dt.time(15, 5)                     # Task Scheduler time (docs/how-to/schedule-daily-run.md)
STEP_NAMES = {0: "Ön kontrol", 1: "Fiyat yakalama", 2: "Sonuç ölçümü", 3: "Tarama ve adaylar", 6: "Rastgele kıyas grubu",
              4: "Değerlendirmeler", 5: "CEO kararı", 7: "Rapor", 8: "Risk kontrolü", 9: "İçeriden alımlar"}
STATUS_TR = {"done": "tamam", "failed": "hata", "skipped": "atlandı", "late": "geç kalındı", "blocked": "engellendi",
             "budget_reached": "bütçe doldu", "pending": "bekliyor", "running": "yarım kaldı",
             "completed": "tamamlandı", "completed_with_issues": "sorunlarla tamamlandı",
             "preflight_failed": "ön kontrolde durdu", "assessed": "değerlendirildi", "refused": "model reddetti",
             "truncated": "çıktı kesildi", "budget_skipped": "bütçe nedeniyle atlandı", "vetoed": "risk vetosu", "proposed": "önerildi",
             "made": "karar verildi", "insufficient_input": "yetersiz girdi (3'ten az değerlendirme)",
             "measured": "ölçüldü", "missing_data": "veri eksik", "ticker_missing": "hisse bulunamadı",
             "no_entry": "giriş yok"}
EXIT_TR = {"stop": "zarar kes", "target": "kâr al", "time": "süre doldu", "last_close": "son kapanış"}
VERDICT_TR = {"genuine": "gerçek", "promotional": "promosyon", "mixed": "karışık", "no_recent_news": "yeni haber yok"}
DIRECTION_TR = {"up": "yukarı", "down": "aşağı", "unclear": "belirsiz"}
KIND_TR = {"dryrun": "deneme / dry run", "rehearsal": "prova: gerçek modeller, ölçülmez ve karneye girmez",
           "ask": "istek: sahibin talebi (company ask), ölçülür, günlük karneye girmez"}
MOVE_TR = {"small": "küçük (<%5)", "medium": "orta (%5–15)", "large": "büyük (>%15)"}
PRICING_TR = {"under_reaction": "az tepki", "over_reaction": "aşırı tepki", "fully_priced": "tam fiyatlanmış",
              "no_catalyst": "katalizör yok", "": "—"}
CALIBRATION_CANDIDATES = 15
DRIFT_FACTOR, DRIFT_RUNS, DRIFT_MIN_RUNS = 2.0, 10, 3      # cost drift: above 2 x the median of the previous 10 runs
CREDIT_TR = ("**API kredisi bitti.** Anthropic Console'da (platform.claude.com → Billing) kredi yükleyin. Bugünkü LLM "
             "adımları durdu; kredi yüklendikten sonraki çalıştırmalar normal devam eder.")
FUSE_TR = ("**Günlük sigorta devreye girdi** (`budget.daily_fuse_usd`): bu, olağan dışı bir harcamaya işaret eder; "
           "`logs/company.log` dosyasını inceleyin.")
MONTH_TR = ("**Aylık bütçe sınırı devreye girdi** (`budget.monthly_cap_usd`): bu ayın kalan bütçesi tam bir güne "
            "yetmedi; LLM adımları çalışmadı ya da daha az adayla bitti. Sınır, yeni ayın ilk günü (New York) yenilenir.")
PLANNING_CHARS = {"screener_specialist": 40_000, "news_analyst": 73_000, "ceo": 50_000}   # as in app.py (D46)
SUBJECT_TR = {"prediction": "CEO", "candidate": "aday", "baseline": "rastgele"}
# News reading (D46): where texts came from and why some were not found
SOURCE_KIND_TR = {"wire": "bülten servisi", "finviz": "Finviz kopyası", "free": "ücretsiz kopya", "other": "diğer site",
                  "sec": "SEC eki"}
NO_TEXT_TR = {"bot_check": "bot kontrolü", "paywall": "abonelik duvarı", "login_wall": "giriş duvarı",
              "error": "hata", "wrong_page": "başka sayfa", "too_short": "metin çok kısa", "no_text": "metin yok",
              "connection_error": "bağlantı hatası",
              "site_stopped": "bu çalıştırmada atlandı", "finviz_blocked": "Finviz engeli", "finviz_budget": "Finviz bütçesi",
              "browser_unavailable": "tarayıcı açılamadı", "reader_unavailable": "okuyucu yok",
              "parse_error": "sayfa okunamadı", "no link": "bağlantı yok", "no_match": "eşleşme yok",
              "same text as an earlier article": "aynı metin"}
BLOCK_OUTCOMES = ("paywall", "login_wall", "bot_check", "connection_error")   # what a site gave instead of the article


def tr(value: Any) -> str:
    return STATUS_TR.get(str(value), str(value))


def pct(x: float | None) -> str:
    return "—" if x is None else f"%{x * 100:+.2f}"


def cost_pct(x: float | None) -> str:
    """A cost: no sign."""
    return "—" if x is None else f"%{x * 100:.2f}"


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
                prices: dict[str, Price] | None = None, chars_per_token: float = 2.5,
                fuse_usd: float | None = None, name: str | None = None,
                monthly_cap_usd: float | None = None, budget_shared: Sequence[Path] = ()) -> Path:
    text = daily_report(db, run_id, calendar, prices, chars_per_token, fuse_usd, monthly_cap_usd, budget_shared)
    with db.session() as s:
        day = s.get(RunRow, run_id).trading_date
    reports_dir.mkdir(parents=True, exist_ok=True)
    path = reports_dir / (name or f"daily-{day.isoformat()}.md")
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def daily_report(db: Database, run_id: str, calendar: Any, prices: dict[str, Price] | None = None,
                 chars_per_token: float = 2.5, fuse_usd: float | None = None,
                 monthly_cap_usd: float | None = None, budget_shared: Sequence[Path] = ()) -> str:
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
        captures = [c for c in s.scalars(select(PriceCaptureRow).where(PriceCaptureRow.run_id == run_id))
                    if not c.source.startswith("alpaca")]
        until = run.ended_at or FAR_FUTURE
        measured = list(s.scalars(select(OutcomeRow).where(OutcomeRow.measured_at >= run.started_at,
                                                           OutcomeRow.measured_at <= until)
                                  .order_by(OutcomeRow.subject_type, OutcomeRow.ticker, OutcomeRow.horizon)))
        opened = list(s.scalars(select(OpenOutcomeRow).where(OpenOutcomeRow.measured_at >= run.started_at,
                                                             OpenOutcomeRow.measured_at <= until)
                                .order_by(OpenOutcomeRow.subject_type, OpenOutcomeRow.ticker, OpenOutcomeRow.horizon)))
        traded = list(s.scalars(select(TradeOutcomeRow).where(TradeOutcomeRow.measured_at >= run.started_at,
                                                              TradeOutcomeRow.measured_at <= until)
                                .order_by(TradeOutcomeRow.subject_type, TradeOutcomeRow.ticker, TradeOutcomeRow.rule)))
        risk_msg = s.scalars(select(MessageRow.payload).where(MessageRow.run_id == run_id,
                                                              MessageRow.type == "risk.assessed")).first()
        book_msg = s.scalars(select(MessageRow.payload).where(MessageRow.run_id == run_id,
                                                              MessageRow.type == "insiders.scanned")).first()
        book = list(s.scalars(select(InsiderSignalRow).order_by(InsiderSignalRow.entry_session,
                                                                InsiderSignalRow.ticker)))
        price_msg = s.scalars(select(MessageRow.payload).where(MessageRow.run_id == run_id,
                                                               MessageRow.type == "prices.captured")).first()
        calls = list(s.scalars(select(LlmCallRow).where(LlmCallRow.run_id == run_id).order_by(LlmCallRow.id)))
        quality = s.scalars(select(MessageRow.payload).where(MessageRow.run_id == run_id,
                                                             MessageRow.type == "assessments.completed")).first()
        previous = [r.cost_usd for r in s.scalars(      # runs of the same kind that paid (not a $0 failure or dry run)
            select(RunRow).where(RunRow.kind == run.kind, RunRow.cost_usd > 0, RunRow.id != run_id,
                                 RunRow.started_at < run.started_at).order_by(RunRow.started_at.desc())
            .limit(DRIFT_RUNS))]
        drift = cost_drift(run.cost_usd, previous)
        lines = _header(run, steps)
        lines += _predictions(decision, picks)
        lines += _candidates(cands, assessed, screens)
        lines += _screens(screens)
        lines += _quality(quality)
        lines += _news(quality)
        lines += _baseline(baseline)
        lines += _risk(risk_msg)
        lines += _insider_book(book_msg, book, run_id)
        lines += _measurements(measured, captures, (price_msg or {}).get("alpaca"), opened, traded,
                               skipped=(price_msg or {}).get("status") == "skipped")
        lines += _problems(run, steps, cands, calls, drift, decision)
        spend = BudgetGuard(db, fuse_usd or 0.0, monthly_cap_usd, budget_shared).spend(run.ended_at or run.started_at,
                                                                                     run_id)
        lines += _spend(run, calls, spend, fuse_usd, drift, len(previous), monthly_cap_usd)
        if run.calibration:
            lines += _calibration(run, steps, calls, calendar, prices or {}, chars_per_token, fuse_usd)
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------------------- sections
def cost_drift(cost: float, previous: list[float]) -> str:
    """A line when a run costs more than 2 x the median of the previous 10 runs (owner decision 2026-10-09)."""
    if len(previous) < DRIFT_MIN_RUNS:
        return ""
    median = statistics.median(previous)
    if cost > DRIFT_FACTOR * median and cost > 0:
        return (f"**Maliyet sapması:** bu çalıştırma {usd(cost)}, önceki {len(previous)} çalıştırmanın medyanı "
                f"{usd(median)}; {DRIFT_FACTOR:.0f} katından fazla. Sigortadan çok önce fark edilsin diye işaretlendi.")
    return ""


def _screens(screens: dict[int, ScreenRow]) -> list[str]:
    """Every executed screen with its row counts: nothing is dropped silently (desk, 2026-10-10)."""
    out = ["## Taramalar", ""]
    if not screens:
        return out + ["Bu çalıştırmada tarama yapılmadı.", ""]
    out += ["| No | Tarama | Finviz toplamı | Yüklenen satır | Sınırla atılan (boş değer) | Kalan "
            "| Kabul edilen deneme |", "|---|---|---|---|---|---|---|"]
    for sc in sorted(screens.values(), key=lambda r: (r.attempt, r.n)):
        name = sc.preset or ", ".join(sc.filters) or "—"
        if sc.signal and not sc.preset:
            name += f" (sinyal {sc.signal})"
        dropped = "—" if sc.rows_dropped is None else f"{sc.rows_dropped} ({sc.rows_dropped_empty or 0})"
        loaded = "—" if sc.rows_loaded is None else str(sc.rows_loaded)
        out.append(f"| {sc.attempt}.{sc.n} | {cell(name)} | {sc.total if sc.total is not None else '—'} | {loaded} | "
                   f"{dropped} | {len(sc.rows)} | {'evet' if sc.accepted else 'hayır'} |")
    return out + ["", "Sınır: config/finviz_rules.yaml içindeki satır sınırı (row_bounds); değeri boş satırlar "
                      "da atılır. Finviz toplamı atılan satırları da sayar.", ""]


def _quality(q: dict | None) -> list[str]:
    out = ["## Veri kalitesi", ""]
    if not q:
        return out + ["Bu çalıştırmada değerlendirme adımı çalışmadı.", ""]
    warn = q.get("parse_warnings") or {}
    missing = q.get("news_table_missing") or []
    out.append(f"- Yüklenen quote sayfası: {q.get('quote_pages', 0)}")
    out.append(f"- Ayrıştırma uyarısı: {sum(len(v) for v in warn.values())}"
               + (" (" + "; ".join(f"{t}: {', '.join(f)}" for t, f in sorted(warn.items())) + ")" if warn else "")
               + " — bu hücreler LLM'e Finviz'in gösterdiği ham metinle gitti.")
    out.append(f"- Haber tablosu olmayan sayfa: {len(missing)}" + (f" ({', '.join(missing)})" if missing else ""))
    if q.get("note", "").startswith("probable Finviz layout change"):
        out.append(f"- **Olası Finviz düzen değişikliği:** {cell(q['note'])}; adım durduruldu.")
    return out + [""]


def _header(run: RunRow, steps: dict[int, RunStepRow]) -> list[str]:
    started = run.started_at.astimezone(NY)
    out = [f"# Günlük rapor — {run.trading_date} seansı", "",
           f"- Çalıştırma: `{run.id}` ({KIND_TR.get(run.kind, run.kind)}) — durum: "
           f"**{tr(run.status)}**",
           f"- Başlangıç: {started:%H:%M} New York ({run.started_at.astimezone(IST):%H:%M} İstanbul)",
           f"- Kohort anahtarı: `{run.cohort_key or '—'}`" + (" — **kalibrasyon çalıştırması**" if run.calibration
                                                               else ""),
           "- Paketler: " + (", ".join(f"{k} {v}" for k, v in sorted(run.config_snapshot.get("packages", {})
                                                                         .items())) or "—"),
           "- Not: v0 işlem yapmaz; bu rapor yalnızca tahminleri ve ölçümleri gösterir.", "", "## Adımlar", "",
           "| Adım | Durum | Not |", "|---|---|---|"]
    for sid in (0, 1, 2, 9, 3, 6, 8, 4, 5):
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
    out += ["Tahminler yükseliş yönlüdür. Ana ölçüt işlemdir (config/measurement.yaml): giriş, karar anından sonraki "
            "ilk normal seansın açılışı; çıkış, zarar durdurma, hedef ya da süre sonundaki kapanış; tahmini maliyetler "
            "düşülür. Kapanıştan kapanışa sonuçlar ikincil tablolardadır.", "",
            "| Sıra | Hisse | Kanaat (1–5) | Gerekçe |", "|---|---|---|---|"]
    out += [f"| {p.rank} | {p.ticker} | {p.conviction} | {cell(p.rationale_tr)} |" for p in picks]
    if decision.rejected_note.strip():
        out += ["", f"Seçilmeyen güçlü adaylar (CEO'nun notu, İngilizce): {cell(decision.rejected_note)}"]
    return out + ["", f"Karar zamanı: {decision.decided_at.astimezone(NY):%H:%M:%S} New York", ""]


def _candidates(cands: list[CandidateRow], assessed: dict[str, AssessmentRow],
                screens: dict[int, ScreenRow]) -> list[str]:
    out = ["## Adaylar ve değerlendirmeler", ""]
    if not cands:
        return out + ["Bu çalıştırmada aday önerilmedi.", ""]
    out += ["| Hisse | Tarama | Durum | Yön | Güven | Fiyatlama | Beklenen hareket | Haber | Özet |",
            "|---|---|---|---|---|---|---|---|---|"]
    for c in cands:
        a = assessed.get(c.ticker)
        sc = screens.get(c.screen_id)
        screen = (sc.preset or ", ".join(sc.filters) or "—") if sc else "—"
        ticker = f"{c.ticker} (kod ekledi)" if c.added_by_code else c.ticker
        if a:
            out.append(f"| {ticker} | {cell(screen)} | {tr(c.status)} | {DIRECTION_TR[a.direction]} | "
                       f"{a.confidence} | {PRICING_TR.get(a.pricing_case, a.pricing_case)} | "
                       f"{MOVE_TR[a.expected_move]} | {VERDICT_TR[a.news_verdict]} | "
                       f"{cell(a.summary)} |")
        else:
            out.append(f"| {ticker} | {cell(screen)} | {tr(c.status)} | — | — | — | — | — |")
    added = [c.ticker for c in cands if c.added_by_code]
    if added:
        out += ["", f"Kodun eklediği adaylar: {', '.join(added)}. Uzman, aday sınırı ile son 7 günde haberi olan "
                    "kullanılabilir satır sayısının küçüğünden az aday önerdi; kalan satırlar tarama sırasıyla eklendi."]
    return out + [""]


def _baseline(b: BaselineRow | None) -> list[str]:
    if b is None:
        return ["## Rastgele kıyas grubu", "", "Bu çalıştırmada kıyas grubu çekilmedi.", ""]
    return ["## Rastgele kıyas grubu", "",
            f"{', '.join(b.tickers) or '—'} (taramaların {b.universe_size} hissesinden, tohum {b.seed}).", ""]


FLAG_TR = {"offering": "hisse satışı (SEC kaydı)", "unregistered_sale": "özel satış (8-K 3.02)",
           "delisting_notice": "borsa kotu uyarısı (8-K 3.01)", "reverse_split": "ters bölünme",
           "thin_liquidity": "düşük işlem hacmi"}


def _insider_book(p: dict | None, rows: list[Any], run_id: str) -> list[str]:
    """D63: the insider book, paper positions held 60 sessions (code only, no agent)."""
    if not p:
        return []
    out = ["## İçeriden alım defteri (D63)", "",
           "Şirket yöneticilerinin ve yönetim kurulu üyelerinin açık piyasadan hisse aldığı küçük şirketler (Finviz "
           "içeriden alım sayfası, Form 4). Pozisyon seansın açılışında alınmış sayılır ve 60 seans tutulur; işlem "
           "yapılmaz, yalnızca ölçülür. Lab'da (D61, D62) bu alımlar 60 seansta rastgele bir hisseden 2024-2026'da "
           "yaklaşık %1,6-1,8, 2020-2023'te %3,0 daha iyi sonuç verdi.", ""]
    if p.get("status") != "done":
        return out + [f"Bu çalışmada: {tr(p.get('status') or '')} — {p.get('note') or ''}", ""]
    new = [r for r in rows if r.run_id == run_id]
    out.append(f"Bu çalışmada {len(new)} yeni pozisyon; {p.get('new_buys', 0)} yeni alım, sayfada "
               f"{p.get('page_rows', 0)} satır. {p.get('note') or ''}")
    if new:
        out += ["", "| Hisse | Alım (USD) | Alıcı | Yönetici | Unvanlar | Önceki kapanış |", "|---|---|---|---|---|---|"]
        for r in new:
            titles = ", ".join(sorted({str(o.get("relationship") or "") for o in r.owners}))[:80]
            out.append(f"| {r.ticker} | {r.value:,.0f} | {r.buyers} | {'evet' if r.officer else 'hayır'} | "
                       f"{cell(titles)} | {usd(r.prev_close)} |")
    open_rows = [r for r in rows if r.status == "open"]
    closed = [r for r in rows if r.status == "closed" and r.ret is not None]
    marked = [r.ret for r in open_rows if r.ret is not None]
    out += ["", f"Defter: {len(open_rows)} açık pozisyon"
            + (f" (ortalama şimdiye kadar {pct(sum(marked) / len(marked))}, maliyet dahil)" if marked else "")
            + f"; {len(closed)} kapanmış"
            + (f", ortalama net {pct(sum(r.ret for r in closed) / len(closed))}" if closed else "")
            + f"; {sum(r.status == 'no_entry' for r in rows)} işlem görmedi.", ""]
    return out


def _risk(p: dict | None) -> list[str]:
    """D55, D60: the Risk department's flags per checked ticker; in veto mode a vetoed candidate was not assessed."""
    if not p:
        return []
    veto = p.get("mode") == "veto"
    out = ["## Risk kontrolü (veto modu)" if veto else "## Risk kontrolü (gölge mod)", ""]
    if p.get("status") != "done":
        return out + [f"Risk kontrolü: {tr(p.get('status') or '')} — {p.get('note') or ''}"
                      + (" Bu çalışmada veto uygulanmadı." if veto else ""), ""]
    checks = p.get("checks") or []
    out += [("Veto modu (D60): veto kuralına takılan adaylar değerlendirilmedi, CEO onları görmedi ve seçemedi. "
             "Kıyas grubundaki hisseler yalnızca işaretlenir." if veto else
             "Gölge mod: bayraklar CEO'ya gitmez, hiçbir seçim veto edilmez."), ""]
    shown = [c for c in checks if c.get("flags") or c.get("missing")]
    if shown:
        out += [f"| Hisse | Grup | {'Veto' if veto else 'Veto olurdu'} | Bayraklar | Eksik kaynak |",
                "|---|---|---|---|---|"]
        for c in shown:
            flags = "; ".join(f"{FLAG_TR.get(f['code'], f['code'])} ({'veto' if f['severity'] == 'veto' else 'uyarı'}): "
                              f"{f['detail']}" for f in c.get("flags") or []) or "—"
            out.append(f"| {c['ticker']} | {'aday' if c['role'] == 'candidate' else 'kıyas'} | "
                       f"{'evet' if c.get('would_veto') else 'hayır'} | {cell(flags)} | "
                       f"{cell('; '.join(c.get('missing') or [])) or '—'} |")
        out.append("")
    vetoes = sum(bool(c.get('would_veto')) for c in checks if not veto or c.get("role") == "candidate")
    out.append(f"Kontrol edilen hisse {len(checks)}; bayraklı {sum(bool(c.get('flags')) for c in checks)}; "
               f"{'veto edilen aday' if veto else 'veto olurdu'} {vetoes}; SEC isteği {p.get('sec_requests', 0)}, "
               f"Alpaca isteği {p.get('alpaca_requests', 0)}.")
    return out + [""]


def _news(q: dict | None) -> list[str]:
    """D46: the news coverage line (fresh headlines, events, texts read, sources, failures by reason)."""
    c = (q or {}).get("news_coverage") or {}
    if not c:
        return []
    sources = ", ".join(f"{SOURCE_KIND_TR.get(k, k)} {v}" for k, v in sorted((c.get("sources") or {}).items()))
    failed = c.get("no_text") or {}
    reasons = ", ".join(f"{NO_TEXT_TR.get(k, k)} {v}" for k, v in sorted(failed.items()))
    over = sum((c.get("over_limit") or {}).values())
    secs = float(c.get("seconds") or 0)
    return ["## Haber kapsamı", "",
            f"- Taze başlık {c.get('fresh', 0)}, olay {c.get('events', 0)}, tam metni okunan {c.get('read', 0)}"
            + (f" ({sources})" if sources else "") + f"; aynı olay {c.get('same_event', 0)}; sınır nedeniyle "
            f"okunmayan {over}; metin bulunamayan {sum(failed.values())}" + (f" ({reasons})" if reasons else "") + ".",
            f"- Okuma süresi {int(secs // 60)} dk {int(secs % 60)} sn ({c.get('candidates', 0)} aday); açılan sayfa "
            f"{c.get('page_opens', 0)}, Finviz makale yüklemesi {c.get('finviz_loads', 0)}, SEC EDGAR isteği "
            f"{c.get('edgar_requests', 0)}.", *_chrome(c), *_walls(c), ""]


def _chrome(c: dict) -> list[str]:
    """The run's browser (owner 2026-10-27): Chrome starts, restarts after a crash, pages retried, texts lost."""
    ch = c.get("chrome")
    if ch is None:                                      # a run stored before 2026-10-27
        return []
    lost = ch.get("lost_to_crash") or []
    return [f"- Tarayıcı: Chrome başlatma {ch.get('starts', 0)}, çökme sonrası yeniden başlatma "
            f"{ch.get('restarts', 0)}, yeniden denenen sayfa {ch.get('retries', 0)}; çökme yüzünden metni kaybolan "
            f"başlık: " + (f"{len(lost)} ({'; '.join(lost)})" if lost else "yok") + "."]


def _walls(c: dict) -> list[str]:
    """Sites that showed a wall or a bot check, or refused the connection, instead of the article, with the links
    skipped after it in the run (no site is skipped in advance; a blocked site is skipped for the rest of the run)."""
    blocked = {site: {k: v for k, v in outcomes.items() if k in (*BLOCK_OUTCOMES, "site_stopped")}
               for site, outcomes in (c.get("sites") or {}).items()}
    blocked = {site: o for site, o in blocked.items() if o}
    if not blocked:
        return []
    return ["- Duvar ya da engel gösteren siteler: " + "; ".join(
        f"{site} (" + ", ".join(f"{NO_TEXT_TR.get(k, k)} {v}" for k, v in sorted(o.items())) + ")"
        for site, o in sorted(blocked.items())) + "."]


def site_table(s: Any) -> list[str]:
    """All stored runs: what each news site gave when its links were tried (owner decision 2026-10-16: no site is
    skipped in advance, so this shows which sites really show a subscription or login wall)."""
    tally: dict[str, dict[str, int]] = {}
    for attempts in s.scalars(select(NewsItemRow.attempts)):
        for a in attempts or []:
            if a.get("site"):
                row = tally.setdefault(a["site"], {})
                row[a.get("outcome") or "none"] = row.get(a.get("outcome") or "none", 0) + 1
    out = ["## Haber siteleri: gözlenen sonuç (tüm çalıştırmalar)", "",
           "Hiçbir site önceden atlanmaz; her bağlantı bir kez denenir. Abonelik ya da giriş duvarı gösteren sayfa "
           "kaydedilir ve kullanılmaz (duvarı aşmak için hiçbir hile yapılmaz). Bot kontrolü gösteren ya da bağlantıyı "
           "reddeden site, o çalıştırmanın geri kalanında atlanır ve sonraki çalıştırmada yeniden denenir.", ""]
    if not tally:
        return out + ["Henüz denenen site yok.", ""]
    out += ["| Site | Deneme | Okundu | Abonelik duvarı | Giriş duvarı | Bot kontrolü | Bağlantı hatası | Diğer | "
            "Aynı çalıştırmada atlanan |", "|---|---|---|---|---|---|---|---|---|"]
    tries = {site: sum(v for k, v in row.items() if k != "site_stopped") for site, row in tally.items()}
    for site, row in sorted(tally.items(), key=lambda kv: (-tries[kv[0]], kv[0])):
        other = tries[site] - row.get("read", 0) - sum(row.get(k, 0) for k in BLOCK_OUTCOMES)
        out.append(f"| {cell(site)} | {tries[site]} | {row.get('read', 0)} | {row.get('paywall', 0)} | "
                   f"{row.get('login_wall', 0)} | {row.get('bot_check', 0)} | {row.get('connection_error', 0)} | "
                   f"{other} | {row.get('site_stopped', 0)} |")
    return out + [""]


def _alpaca_line(a: dict | None) -> list[str]:
    """D47: opens stored, closes filled for Finviz gaps, the close cross-check, splits."""
    if not a or a.get("status") in (None, "not_configured"):
        return ["- Alpaca: yapılandırılmadı (.env'de anahtar yok); yalnızca Finviz kapanışları kullanıldı."]
    if a.get("status") == "nothing_needed":
        return ["- Alpaca: istenecek seans yoktu."]
    filled, differ = a.get("closes_filled") or [], a.get("closes_differ") or []
    line = (f"- Alpaca günlük çubukları ({a.get('requests', 0)} istek): {a.get('opens_stored', 0)} açılış kaydedildi; "
            f"Finviz'in yakalamadığı {len(filled)} kapanış Alpaca'dan tamamlandı"
            + (f" ({', '.join(filled[:8])}{' …' if len(filled) > 8 else ''})" if filled else "")
            + f"; {a.get('closes_checked', 0)} Finviz kapanışı karşılaştırıldı, eşiği (config/prices.yaml) aşan "
              f"fark {len(differ)}"
            + (f" ({'; '.join(differ[:5])})" if differ else "")
            + (f"; Alpaca'da bulunamayan {len(a.get('missing') or [])}" if a.get("missing") else "")
            + (f"; bölünme: {', '.join(a.get('splits') or [])}" if a.get("splits") else "") + ".")
    out = [line]
    if a.get("status") == "failed" or a.get("errors"):
        out.append(f"- **Alpaca hatası:** {cell('; '.join(a.get('errors') or [])[:300])}")
    return out


def _trades(traded: list[TradeOutcomeRow]) -> list[str]:
    """D51: the trade outcomes this run finished (the primary measure)."""
    if not traded:
        return []
    done = [o for o in traded if o.status == "measured"]
    out = ["", f"İşlem sonuçları (ana ölçü, D51): bu çalıştırmada {len(done)} işlem bitti; giriş yapılamayan "
               f"{sum(o.status == 'no_entry' for o in traded)}, veri eksik {sum(o.status == 'missing_data' for o in traded)}. "
               "Giriş: giriş seansının açılışı; çıkış: kuralın zarar-kes / kâr-al seviyesi ya da süre sonu kapanışı; "
               "net = brüt − varsayılan alım-satım maliyeti (config/measurement.yaml)."]
    if done:
        out += ["", "| Grup | Hisse | Kural | Giriş | Çıkış (seans) | Neden | Brüt | Maliyet | Net | SPY | Net fazla | "
                "İşaret |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        out += [f"| {SUBJECT_TR[o.subject_type]} | {o.ticker} | {o.rule} | {o.entry_open:g} | {o.exit_price:.4g} "
                f"({o.exit_at}) | {EXIT_TR.get(o.exit_reason, o.exit_reason)} | {pct(o.gross_ret)} | {cost_pct(o.cost)} | "
                f"{pct(o.ret)} | {pct(o.spy_return)} | {pct(o.excess)} | {', '.join(o.flags) or ''} |" for o in done]
    return out


def _measurements(measured: list[OutcomeRow], captures: list[PriceCaptureRow], alpaca: dict | None = None,
                  opened: list[OpenOutcomeRow] | None = None, traded: list[TradeOutcomeRow] | None = None,
                  skipped: bool = False) -> list[str]:
    out = ["## Fiyatlar ve ölçümler", ""]
    for c in captures:
        missing = sorted(set(c.requested) - set(c.returned) - set(c.failed_chunks))
        out.append(f"- Fiyat yakalama ({c.session}): {len(c.returned)}/{len(c.requested)} hisse"
                   + (f"; bulunamayan: {', '.join(missing)}" if missing else "")
                   + (f"; **yüklenemeyen: {', '.join(c.failed_chunks)}**" if c.failed_chunks else ""))
    if not captures:
        out.append("- Bu çalıştırmada fiyat yakalanmadı.")
    if not skipped:                                  # a rehearsal skips the step: Alpaca was not asked
        out += _alpaca_line(alpaca)
    done = [o for o in measured if o.status == "measured"]
    gaps = [o for o in measured if o.status in ("missing_data", "ticker_missing")]
    out.append(f"- Bu çalıştırmada ölçülen sonuç: {len(done)}; veri eksik: "
               f"{sum(o.status == 'missing_data' for o in gaps)}; hisse bulunamadı: "
               f"{sum(o.status == 'ticker_missing' for o in gaps)}")
    if done:
        out += ["", "| Grup | Hisse | Ufuk (seans) | Getiri | SPY | Fazla getiri | İşaret |", "|---|---|---|---|---|---|---|"]
        out += [f"| {SUBJECT_TR[o.subject_type]} | {o.ticker} | {o.horizon} | {pct(o.ret)} | {pct(o.spy_return)} | "
                f"{pct(o.excess)} | {', '.join(o.flags) or ''} |" for o in done]
    opened_done = [o for o in opened or [] if o.status == "measured"]
    if opened:
        out += ["", f"Açılış bazlı ölçümler (ek ölçü, D47): bu çalıştırmada "
                    f"{len(opened_done)} ölçüldü, {sum(o.status != 'measured' for o in opened)} veri eksik. Ufuk 0 = "
                    "giriş seansının açılıştan kapanışa hareketi (1. gün); ufuk N = o açılıştan N seans sonraki "
                    "kapanışa."]
    if opened_done:
        out += ["", "| Grup | Hisse | Ufuk | Açılış | Çıkış kapanışı | Getiri | SPY | Fazla getiri | İşaret |",
                "|---|---|---|---|---|---|---|---|---|"]
        out += [f"| {SUBJECT_TR[o.subject_type]} | {o.ticker} | {'1. gün' if o.horizon == 0 else o.horizon} | "
                f"{o.entry_open:g} | {o.exit_close:g} | {pct(o.ret)} | {pct(o.spy_return)} | {pct(o.excess)} | "
                f"{', '.join(o.flags) or ''} |" for o in opened_done]
    out += _trades(traded or [])
    return out + [""]


INFO_NOTES = ("ChromeDriver log: ",)          # run notes that inform (the review lists them) and are no problem


def _problems(run: RunRow, steps: dict[int, RunStepRow], cands: list[CandidateRow],
              calls: list[LlmCallRow], drift: str = "", decision: DecisionRow | None = None) -> list[str]:
    texts = " ".join([*run.notes, *(s.note for s in steps.values())])
    items = []
    if decision is None or decision.status != "made":      # a day without a CEO decision is never "Sorun yok"
        step = steps.get(5)
        why = (decision.no_pick_reason if decision is not None else "") or (step.note if step is not None else "")
        what = tr(decision.status) if decision is not None else (
            f"CEO adımı {tr(step.status)}" if step is not None else "CEO adımı çalışmadı")
        items.append(f"CEO kararı yok: {what}" + (f" — {why}" if why else ""))
    if "ProviderBudgetExhausted" in texts or "credit_exhausted" in texts:
        items.append(CREDIT_TR)
    blocked = [c.error or "" for c in calls if c.status == "budget_blocked"]
    if "monthly cap" in texts or any("monthly cap" in e for e in blocked):
        items.append(MONTH_TR)
    if "daily fuse" in texts or any("monthly cap" not in e for e in blocked):
        items.append(FUSE_TR)
    if drift:
        items.append(drift)
    items += [n for n in run.notes if not str(n).startswith(INFO_NOTES)]      # information, not a problem
    items += [f"Aday {c.ticker}: {tr(c.status)}" for c in cands
              if c.status in ("failed", "refused", "truncated", "late", "budget_skipped")]
    out = ["## Sorunlar", ""]
    return out + ([f"- {cell(i)}" for i in dict.fromkeys(items)] or ["Sorun yok."]) + [""]


def _spend(run: RunRow, calls: list[LlmCallRow], spend: dict[str, float], fuse_usd: float | None,
           drift: str = "", history: int = 0, monthly_cap_usd: float | None = None) -> list[str]:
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
    fuse = f"${fuse_usd:.2f}" if fuse_usd else "—"
    limits = (f"Aylık bütçe sınırı ${monthly_cap_usd:.2f} kodla uygulanır; günlük sigorta ({fuse}) yalnızca hatalı "
              "kaçak harcamayı durdurur." if monthly_cap_usd else
              f"Aylık bütçe sınırı yoktur; günlük sigorta ({fuse}) yalnızca hatalı kaçak harcamayı durdurur.")
    out += ["", f"Harcama: bu çalıştırma {usd(spend.get('run'))}, bugün {usd(spend['today'])}, bu ay "
                f"{usd(spend.get('month'))}, son 30 gün {usd(spend['last_30_days'])}, başlangıçtan beri "
                f"{usd(spend['since_start'])}. " + limits,
            drift or (f"Maliyet sapması yok (önceki {history} çalıştırmaya göre)." if history >= DRIFT_MIN_RUNS
                      else f"Maliyet sapması için en az {DRIFT_MIN_RUNS} önceki çalıştırma gerekir (şimdilik "
                           f"{history})."),
            f"Finviz sayfa yüklemesi: {run.finviz_requests}.",
            "*Düşünme token'ları çıktının içindedir ve yalnızca API bildirdiğinde gösterilir.", ""]
    return out


def _calibration(run: RunRow, steps: dict[int, RunStepRow], calls: list[LlmCallRow], calendar: Any,
                 prices: dict[str, Price], chars_per_token: float, fuse_usd: float | None) -> list[str]:
    out = ["## Kalibrasyon", "", "Bu çalıştırma, ajan başına token ve süre ölçmek içindir (sahip kararı 2026-10-08). "
           "Öneriler: max_tokens kesilmeyi sıfıra yakın tutacak şekilde (gözlenen en büyük çıktının 1,5 katı), zaman "
           "aşımı ölçülen gecikmeye göre (p95'in 2 katı). Effort, replay kanıtı olmadıkça profil varsayılanında kalır.",
           "", "| Ajan | Gecikme p50 / p95 / maks (sn) | Çıktı token p50 / p95 / maks | Kesilen | Önerilen max_tokens | "
           "Önerilen zaman aşımı |", "|---|---|---|---|---|---|"]
    suggested: dict[str, tuple[str, int]] = {}
    for agent in dict.fromkeys(c.agent for c in calls):
        rows = [c for c in calls if c.agent == agent and c.status in ("ok", "invalid_output", "truncated")]
        lat = [c.latency_ms / 1000 for c in rows if c.latency_ms is not None]
        outp = [c.output_tokens for c in rows if c.output_tokens is not None]
        truncated = sum(c.status == "truncated" for c in rows)
        p95_lat = percentile(lat, 95)
        tokens = max(1000, int(math.ceil(1.5 * max(outp) / 1000) * 1000)) if outp else None
        timeout = int(math.ceil(2 * p95_lat)) if p95_lat else None
        if tokens:
            suggested[agent] = (rows[0].model, tokens)
        f = lambda v: "—" if v is None else f"{v:.0f}"          # noqa: E731
        out.append(f"| {agent} | {f(percentile(lat, 50))} / {f(p95_lat)} / {f(max(lat) if lat else None)} | "
                   f"{f(percentile(outp, 50))} / {f(percentile(outp, 95))} / {f(max(outp) if outp else None)} | "
                   f"{truncated} | {tokens or '—'} | {timeout or '—'} sn |")
    company = run.config_snapshot.get("company", {})
    lat_a = [c.latency_ms / 1000 for c in calls if c.agent == "news_analyst" and c.latency_ms is not None]
    if lat_a and run.trading_date:
        start = dt.datetime.combine(run.trading_date, SCHEDULED_ISTANBUL, IST).astimezone(NY)
        s4 = steps.get(4)
        before4 = ((s4.started_at - run.started_at).total_seconds() / 60) if s4 and s4.started_at else 0.0
        cutoff = dt.datetime.combine(run.trading_date, dt.time.fromisoformat(
            str(company.get("run", {}).get("analyst_cutoff", "09:00"))), NY)
        available = (cutoff - start).total_seconds() / 60 - before4
        p50, p95 = percentile(lat_a, 50), percentile(lat_a, 95)
        need50, need95 = CALIBRATION_CANDIDATES * p50 / 60, CALIBRATION_CANDIDATES * p95 / 60
        verdict = ("**SIĞAR**" if need95 <= available else
                   "**SIĞMAZ**" if need50 > available else "**sınırda** (p50'ye göre sığar, p95'e göre sığmaz)")
        out += ["", f"**Zaman (bağlayıcı kısıt):** {CALIBRATION_CANDIDATES} aday, analist son saatinden "
                f"({cutoff:%H:%M} New York) önce {verdict}. Adım 4 için tahmini süre: p50 ile {need50:.0f} dk, p95 ile "
                f"{need95:.0f} dk. Planlanan başlangıç {start:%H:%M} New York; adım 0–3 bu çalıştırmada {before4:.0f} "
                f"dk sürdü, adım 4'e kalan süre yaklaşık {available:.0f} dk. Hiçbir ayar değiştirilmedi; karar sahibin."]
    if suggested and prices and {"screener_specialist", "news_analyst", "ceo"} <= set(suggested):
        w = {}
        for agent, chars in PLANNING_CHARS.items():
            model, tokens = suggested[agent]
            w[agent] = worst_case_usd(prices[model], estimate_tokens(chars, chars_per_token), tokens, model) \
                if model in prices else 0.0
        steps_limit = int(company.get("tool_step_limit", 12))
        day = full_day_worst_case(w["screener_specialist"], w["news_analyst"], w["ceo"], CALIBRATION_CANDIDATES,
                                  steps_limit)
        if fuse_usd:
            fuse_line = (f"sigorta (${fuse_usd:.2f}) **yeterli**." if day <= fuse_usd else
                         f"sigorta (${fuse_usd:.2f}) **yetmez**; en az ${day:.2f} olmalı.")
        else:
            fuse_line = "sigorta değeri bilinmiyor."
        out += ["", f"**Tam günün en kötü durumu ile sigorta:** önerilen max_tokens ile {CALIBRATION_CANDIDATES} aday, "
                f"CEO ve tarama döngüsü ({steps_limit} adım), her çağrı bir onarımla, en kötü durumda {usd(day)}; "
                + fuse_line]
    return out + ["", "Bu değerler sahibin onayıyla `config/llm.yaml` ve ajan dosyalarına işlenir; değişiklik yeni "
                      "bir kohort başlatır.", ""]


# ============================================================================ weekly report
GROUP_TR = {"ceo": "CEO tahminleri", "candidates": "Tüm değerlendirilen adaylar", "baseline": "Rastgele kıyas grubu"}


def _ci(ci: tuple[float, float] | None) -> str:
    return "—" if ci is None else f"[{pct(ci[0])}; {pct(ci[1])}]"


def _share(x: float | None) -> str:
    return "—" if x is None else f"%{x * 100:.0f}"


def write_weekly(db: Database, reports_dir: Path, now: dt.datetime, horizons: list[int], primary: int,
                 resamples: int, level: float, seed: int, primary_rule: str | None = None) -> Path:
    from .scorecard import build, current_cohort
    with db.session() as s:
        cards = build(s, horizons, primary, resamples, level, seed, primary_rule)
        current = current_cohort(s)
    year, week, _ = now.astimezone(NY).date().isocalendar()
    lines = [f"# Haftalık karne — {year}-W{week:02d}", "",
             f"Hazırlanma: {now.astimezone(NY):%Y-%m-%d %H:%M} New York. v0 işlem yapmaz; bu karne tahminlerin "
             "ölçülen sonuçlarını gösterir.", "",
             "**Nasıl okunur:** ana ölçü *işlem sonucu*dur (D51): her hisse, karar anından sonraki ilk normal seansın "
             "açılışında alınmış sayılır; işlem kuralın zarar-kes ya da kâr-al seviyesinde, yoksa süre sonundaki "
             "kapanışta kapanır; varsayılan alım-satım maliyeti düşülür (*net*). Günlük çubuklarla: aynı gün iki "
             "seviye de görülürse zarar-kes sayılır; seviyenin ötesinde açılan gün açılıştan kapanır; tahtadan çıkan "
             "hisse son kapanışıyla hesapta kalır. İşlem sonucu olmayan kohortlarda (c1) ana ölçü kapanıştan "
             "kapanışadır. *Fazla getiri* = getiri − aynı dönemde SPY'nin getirisi. Asıl soru: CEO'nun "
             "seçimleri, aynı taramalardan rastgele seçilen hisseleri ve tüm değerlendirilen adayları geçiyor mu? "
             f"Belirsizlik aralıkları (%{level * 100:.0f}) çalıştırma günlerini yeniden örnekler (aynı günün "
             "seçimleri aynı piyasa hareketini paylaşır). Ardışık günlerin 5 ve 10 seanslık pencereleri örtüşür; "
             "bu yüzden aralıklar bile biraz iyimserdir.", ""]
    if not cards:
        return _write(reports_dir, year, week, lines + ["Henüz ölçülecek bir çalıştırma yok.", ""])
    for card in sorted(cards, key=lambda c: c.first_day or dt.date.min, reverse=True):
        lines += _cohort(card, horizons, primary, card.key == current)
    with db.session() as s:
        lines += site_table(s)
    return _write(reports_dir, year, week, lines)


def _open_section(card: Any, horizons: list[int]) -> list[str]:
    """D47: the open-based measures next to the close-to-close ones (horizon 0 = the day-1 move)."""
    opens = getattr(card, "open_groups", {}) or {}
    measured = sum(st.measured for st in opens.values())
    out = ["", "### Açılış bazlı ölçüler (ek ölçü, D47)", "",
           "Giriş: kapanış bazlı ölçüyle aynı giriş seansının açılışı (Alpaca). 1. gün: o seansın açılıştan kapanışa "
           "hareketi; N seans: o açılıştan, kapanış bazlı ölçünün çıkış kapanışına. Böylece (1 + açılış bazlı getiri) "
           "= (1 + 1. gün) × (1 + kapanıştan kapanışa getiri). Maliyet ve çıkış kuralı yoktur.", ""]
    if not measured:
        return out + ["Henüz açılış bazlı ölçüm yok (Alpaca anahtarları ya da açılış verisi bekleniyor).", ""]
    out += ["| Ufuk | " + " | ".join(GROUP_TR[g] for g in GROUPS) + " | SPY |", "|---|---|---|---|---|"]
    for h in [0, *horizons]:
        spy = card.open_spy.get(h)
        out.append(f"| {'1. gün' if h == 0 else f'{h} seans'} | " + " | ".join(
            f"{pct(opens[(g, h)].mean_ret)} / fazla {pct(opens[(g, h)].mean_excess)} {_ci(opens[(g, h)].ci)} "
            f"(n={opens[(g, h)].measured})" for g in GROUPS)
            + f" | {pct(spy.mean_ret) if spy else '—'} |")
    return out + ["", "Hücre: ortalama getiri / ortalama fazla getiri (SPY'ye göre), aralık ve ölçülen sayısı.", ""]


def _write(reports_dir: Path, year: int, week: int, lines: list[str]) -> Path:
    reports_dir.mkdir(parents=True, exist_ok=True)
    path = reports_dir / f"weekly-{year}-W{week:02d}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path


def _measure_label(card: Any, primary: int) -> str:
    if getattr(card, "measure", "close") == "trade":
        return f"işlem kuralı {card.primary_rule}, net"
    return f"{primary} seans, kapanıştan kapanışa"


def _trade_section(card: Any) -> list[str]:
    """D51: every exit rule, net of costs, with the exits and the average cost of the primary rule."""
    rules = getattr(card, "trade_rules", []) or []
    if not rules:
        return []
    out = ["", "### İşlem kuralları (net, maliyet düşülmüş)", "",
           "| Kural | " + " | ".join(GROUP_TR[g] for g in GROUPS) + " |", "|---|---|---|---|"]
    for r in rules:
        out.append(f"| {r}{' (ana)' if r == card.primary_rule else ''} | " + " | ".join(
            f"{pct(card.trade_groups[(g, r)].mean_ret)} / fazla {pct(card.trade_groups[(g, r)].mean_excess)} "
            f"{_ci(card.trade_groups[(g, r)].ci)} (n={card.trade_groups[(g, r)].measured})" for g in GROUPS) + " |")
    r = card.primary_rule
    out += ["", "Hücre: ortalama net getiri / ortalama net fazla getiri (SPY'ye göre), aralık ve ölçülen sayısı.", "",
            f"| Grup ({r}) | Zarar kes | Kâr al | Süre doldu | Son kapanış | Ort. brüt | Ort. maliyet | Giriş yok |",
            "|---|---|---|---|---|---|---|---|"]
    for g in GROUPS:
        e = card.trade_exits[(g, r)]
        out.append(f"| {GROUP_TR[g]} | {e['stop']} | {e['target']} | {e['time']} | {e['last_close']} | "
                   f"{pct(card.trade_gross[(g, r)])} | {cost_pct(card.trade_cost[(g, r)])} | "
                   f"{card.trade_groups[(g, r)].no_entry} |")
    return out + [""]


def _cohort(card: Any, horizons: list[int], primary: int, is_current: bool) -> list[str]:
    out = [f"## Kohort {card.label} (`{card.key}`){' — güncel' if is_current else ''}", "",
           f"{card.first_day} – {card.last_day}, {card.runs} çalıştırma, {card.picks} CEO tahmini.", ""]
    if is_current:
        if card.verdict_ready:
            out += ["**Karar için yeterli veri var** (en az 4 hafta ve yaklaşık 60 CEO tahmini). Sonuçlar yine de "
                    "aralıklarıyla birlikte okunmalı.", ""]
        else:
            out += [f"> **Henüz hüküm yok.** Karar için en az 4 hafta ve yaklaşık 60 CEO tahmini gerekir (bu kohort: "
                    f"{card.picks} tahmin). Aşağıdaki sayılar şimdilik yalnızca gidişatı gösterir.", ""]
    trade = getattr(card, "measure", "close") == "trade"
    label = _measure_label(card, primary)
    st = card.main if getattr(card, "main", None) else {g: card.groups[(g, primary)] for g in GROUPS}
    out += [f"### Ana karşılaştırma ({label})", "",
            "| Grup | Ölçülen / toplam | Ort. getiri | Medyan getiri | Ort. fazla getiri | Aralık | Getirisi > 0 | "
            "SPY'yi geçen | Veri eksik | " + ("Giriş yok" if trade else "Hisse yok") + " | İşaretli |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]
    for g in GROUPS:
        s = st[g]
        out.append(f"| {GROUP_TR[g]} | {s.measured} / {s.n} | {pct(s.mean_ret)} | {pct(s.median_ret)} | "
                   f"{pct(s.mean_excess)} | {_ci(s.ci)} | {_share(s.share_up)} | {_share(s.share_beat_spy)} | "
                   f"{s.missing_data} | {s.no_entry if trade else s.ticker_missing} | {s.flagged} |")
    if not trade:
        spy = card.spy[primary]
        out.append(f"| SPY (aynı günler) | {spy.measured} gün | {pct(spy.mean_ret)} | {pct(spy.median_ret)} | — | — | "
                   f"{_share(spy.share_up)} | — | — | — | — |")
    p = card.main_paired if getattr(card, "main_paired", None) else card.paired[primary]
    out += ["", f"Aynı günlerde ({p['days']} gün, üç grubun da ölçüldüğü günler):",
            f"- CEO − rastgele: ortalama fazla getiri farkı {pct(p['baseline']['mean_diff'])}, aralık "
            f"{_ci(p['baseline']['ci'])}",
            f"- CEO − tüm adaylar: {pct(p['candidates']['mean_diff'])}, aralık {_ci(p['candidates']['ci'])}",
            "  (Aralık sıfırı içeriyorsa fark henüz şanstan ayırt edilemiyor.)"]
    out += _trade_section(card)
    out += ["", "### Kapanıştan kapanışa, tüm ufuklar (maliyetsiz): ortalama fazla getiri ve aralığı", "",
            "| Ufuk | " + " | ".join(GROUP_TR[g] for g in GROUPS) + " |", "|---|---|---|---|"]
    for h in horizons:
        out.append(f"| {h} seans | " + " | ".join(
            f"{pct(card.groups[(g, h)].mean_excess)} {_ci(card.groups[(g, h)].ci)} (n={card.groups[(g, h)].measured})"
            for g in GROUPS) + " |")
    out += _open_section(card, horizons)
    out += ["", f"### Analist kalibrasyonu ({label})", "",
            "Güven puanı yükseldikçe isabet artıyor mu? İsabet: yön yukarı iken getiri > 0, aşağı iken getiri < 0.", "",
            "| Güven | Yön | n | Ort. getiri | İsabet |", "|---|---|---|---|---|"]
    out += [f"| {r['confidence']} | {DIRECTION_TR[r['direction']]} | {r['n']} | {pct(r['mean_ret'])} | "
            f"{_share(r['hit_rate'])} |" for r in card.by_confidence] or ["| — | — | 0 | — | — |"]
    out += ["", f"### CEO tahminleri kanaate göre ({label})", "",
            "Düşük kanaatli tahminler bir şey katıyor mu? Fazla getiri: getiri eksi SPY.", "",
            "| Kanaat | n | Ort. getiri | Ort. fazla getiri | SPY'yi geçen |", "|---|---|---|---|---|"]
    out += [f"| {r['conviction']} | {r['n']} | {pct(r['mean_ret'])} | {pct(r['mean_excess'])} | "
            f"{_share(r['share_beat_spy'])} |" for r in card.by_conviction] or ["| — | 0 | — | — | — |"]
    out += ["", f"### Fiyatlama durumuna göre ({label})", "",
            "Analistin seçtiği durum (az tepki, aşırı tepki, tam fiyatlanmış, katalizör yok) hangi sonucu "
            "veriyor?", "",
            "| Fiyatlama | Yön | n | Ort. getiri | İsabet |", "|---|---|---|---|---|"]
    out += [f"| {PRICING_TR[r['pricing_case']]} | {DIRECTION_TR[r['direction']]} | {r['n']} | {pct(r['mean_ret'])} | "
            f"{_share(r['hit_rate'])} |" for r in card.by_pricing_case] or ["| — | — | 0 | — | — |"]
    out += ["", "| CEO tahmini, fiyatlama | n | Ort. getiri | Ort. fazla getiri | SPY'yi geçen |",
            "|---|---|---|---|---|"]
    out += [f"| {PRICING_TR[r['pricing_case']]} | {r['n']} | {pct(r['mean_ret'])} | {pct(r['mean_excess'])} | "
            f"{_share(r['share_beat_spy'])} |" for r in card.picks_by_pricing_case] or ["| — | 0 | — | — | — |"]
    out += ["", "| Haber hükmü | n | Ort. getiri | Ort. fazla getiri |", "|---|---|---|---|"]
    out += [f"| {VERDICT_TR[r['verdict']]} | {r['n']} | {pct(r['mean_ret'])} | {pct(r['mean_excess'])} |"
            for r in card.by_verdict] or ["| — | 0 | — | — |"]
    out += ["", f"### Taramalar ({label}, adaylar)", "", "| Tarama | n | Ort. fazla getiri | SPY'yi geçen |",
            "|---|---|---|---|"]
    out += [f"| {cell(r['screen'])} | {r['n']} | {pct(r['mean_excess'])} | {_share(r['share_beat_spy'])} |"
            for r in card.screens] or ["| — | 0 | — | — |"]
    c = card.cost
    out += ["", "### Maliyet", "", f"{c['runs']} çalıştırma, toplam {usd(c['total_usd'])}; çalıştırma başına "
            f"{usd(c['per_run_usd'])}, tahmin başına {usd(c['per_prediction_usd'])}.", ""]
    return out
