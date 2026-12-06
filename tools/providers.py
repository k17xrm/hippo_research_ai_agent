"""Default independent search endpoints; IEEE is enabled only with a key."""

import os

from tools.arxiv import ArxivSearch
from tools.base import PaperSearchProvider
from tools.crossref import CrossrefSearch
from tools.ieee import IEEESearch
from tools.openalex import OpenAlexSearch
from tools.semantic_scholar import SemanticScholarSearch


def default_providers() -> list[PaperSearchProvider]:
    providers = [SemanticScholarSearch(), ArxivSearch(), OpenAlexSearch(), CrossrefSearch()]
    if os.getenv("IEEE_XPLORE_API_KEY"):
        providers.append(IEEESearch())
    return providers
