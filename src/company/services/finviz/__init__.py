"""Finviz gateway: the single layer through which AI agents query Finviz (docs/history/briefs/FINVIZ_GATEWAY_PROMPT.md).

    from company.services.finviz import FinvizGateway
    gw = FinvizGateway()
    gw.get_quote("MSFT").to_dict()

All Finviz access goes through FinvizGateway; no other module may call Finviz.
"""
from .errors import (ArticleBlockedError, BlockedError, CapExceededError, FetchError, FinvizGatewayError, ParseError,
                     ValidationError)
from .gateway import FinvizGateway
from .models import (BuildScreenResult, DescribeFilterResult, FindOptionResult, ListColumnsResult, ListFiltersResult,
                     ListSignalsResult, Meta, NewsResult, PresetScreenResult, QuoteResult, Result, ScreenResult,
                     TrackPricesResult)
from .screen_log import JsonlScreenLogStore, ScreenLogEntry, ScreenLogStore

__all__ = [
    "FinvizGateway", "FinvizGatewayError", "ValidationError", "BlockedError", "ArticleBlockedError", "ParseError",
    "CapExceededError",
    "FetchError", "Meta", "Result", "QuoteResult", "NewsResult", "TrackPricesResult", "PresetScreenResult",
    "ScreenResult", "ListFiltersResult", "DescribeFilterResult", "FindOptionResult", "ListSignalsResult",
    "ListColumnsResult", "BuildScreenResult", "ScreenLogStore", "JsonlScreenLogStore", "ScreenLogEntry",
]
