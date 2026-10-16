"""News reading for the news analyst (decisions D45, D46): code reads the full text of each candidate's recent news
(article pages in a real browser, Finviz-hosted copies through the Finviz gateway, SEC exhibits) so the analyst gets
it in its one call; agents never browse (D16, D33)."""
from .reader import Article, InputLimits, ItemOutcome, NewsPack, NewsReader, coverage_line, sites_line
from .settings import PIPELINE_VERSION, NewsSettings

__all__ = ["Article", "InputLimits", "ItemOutcome", "NewsPack", "NewsReader", "NewsSettings", "PIPELINE_VERSION",
           "coverage_line", "sites_line"]
