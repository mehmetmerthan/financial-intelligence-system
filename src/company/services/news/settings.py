"""News-reading settings (config/news.yaml) and the part of them that belongs to the cohort key (D35, D46)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field

PIPELINE_VERSION = "news-10"     # bump when code changes what the analyst receives (selection, extraction, trimming)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WhyMovingMatch(_Strict):
    min_similarity: float = Field(ge=0, le=1)
    hours_before: float = Field(ge=0)
    hours_after: float = Field(ge=0)


class Grouping(_Strict):
    min_similarity: float = Field(ge=0, le=1)
    min_similarity_shared_number: float = Field(ge=0, le=1)
    max_hours_apart: float = Field(gt=0)


class Selection(_Strict):
    fresh_days: int = Field(ge=1)
    why_moving_match: WhyMovingMatch
    grouping: Grouping
    press_release_sources: list[str]
    same_text_overlap: float = Field(gt=0, le=1)


class Extraction(_Strict):
    min_chars: int = Field(ge=1)
    min_article_chars: int = Field(ge=1)          # a page read in the browser: the minimum for a full article
    headline_overlap_min: float = Field(ge=0, le=1)
    min_chars_after_char_limit: int = Field(ge=1)
    trim_version: int


class WireSearch(_Strict):
    enabled: bool
    templates: dict[str, str]
    result_link_patterns: dict[str, str]
    min_title_similarity: float = Field(ge=0, le=1)


class YahooNews(_Strict):
    enabled: bool
    url: str                                  # the ticker's Yahoo Finance news page, "{ticker}"
    min_title_similarity: float = Field(ge=0, le=1)


class Sources(_Strict):
    wire_domains: list[str]
    free_copy_domains: list[str]
    fallback_order: list[Literal["event_members", "yahoo_news", "wire_search", "sec_exhibit"]]
    yahoo_news: YahooNews
    wire_search: WireSearch


class BrowserSettings(_Strict):
    mode: Literal["headless", "visible"] = "headless"     # visible: a Chrome window on the desktop
    chrome_major: Optional[int] = None
    page_load_timeout_s: float = Field(gt=0)
    page_load_strategy: Literal["normal", "eager"] = "eager"   # eager: the parsed document, not every ad and frame
    settle_s: float = Field(ge=0)
    challenge_wait_s: float = Field(ge=0)
    same_site_delay_s: float = Field(ge=0)
    min_gap_s: float = Field(ge=0)
    popup_selectors: list[str]


class ReadLimits(_Strict):
    max_page_opens_per_candidate: int = Field(ge=1)
    max_seconds_per_candidate: float = Field(gt=0)
    stop_reading_minutes_before_cutoff: float = Field(ge=0)
    finviz_articles_per_run: int = Field(ge=0)
    finviz_reserve_per_candidate: int = Field(ge=0)
    finviz_parse_failures_to_stop: int = Field(ge=1)


class SecSettings(_Strict):
    contact_email_env: str                  # the .env variable with the owner's contact address (never in git)
    contact_email: Optional[str] = None     # filled from that variable (Edgar.from_env), never from config/news.yaml
    user_agent: str
    base_url: str
    data_url: str
    forms: list[str]
    max_business_days_apart: int = Field(ge=0)      # the filing and the headline's date (the match guard)
    max_filings: int = Field(ge=1)
    max_requests_per_lookup: int = Field(ge=2)
    min_delay_s: float = Field(ge=0.1)
    min_title_similarity: float = Field(ge=0, le=1)  # the release's title vs the headline, both ways (as Yahoo's)

    @property
    def enabled(self) -> bool:
        return bool(self.contact_email and "@" in self.contact_email)

    def agent(self) -> str:
        return self.user_agent.format(email=self.contact_email or "")


class NewsPaths(_Strict):
    web_log: str
    edgar_cache: str


class NewsSettings(_Strict):
    selection: Selection
    extraction: Extraction
    sources: Sources
    browser: BrowserSettings
    limits: ReadLimits
    sec: SecSettings
    paths: NewsPaths

    @classmethod
    def load(cls, path: Path) -> "NewsSettings":
        return cls.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))

    def cohort_part(self) -> dict:
        """What changes the analyst's input beyond its input_limits (D35): selection, extraction, fallback order, the
        Yahoo and SEC match rules, the browser mode (it decides which sites let the reader in) and the pipeline
        version. Timing, pop-up buttons, budgets and the SEC contact are operational and left out."""
        part = {"selection": self.selection.model_dump(mode="json"), "extraction": self.extraction.model_dump(mode="json"),
                "fallback_order": list(self.sources.fallback_order), "wire_search": self.sources.wire_search.enabled,
                "yahoo_news": self.sources.yahoo_news.model_dump(mode="json"),
                "sec_match": {"max_business_days_apart": self.sec.max_business_days_apart,
                              "min_title_similarity": self.sec.min_title_similarity},
                "browser_mode": self.browser.mode, "pipeline": PIPELINE_VERSION}
        blob = json.dumps(part, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return {"settings_sha256": hashlib.sha256(blob.encode("utf-8")).hexdigest(), "pipeline": PIPELINE_VERSION}
