"""Bounded arXiv queries: required topic groups plus optional task facets."""

import re
from dataclasses import dataclass

from tools.search_constraints import SearchFilters


@dataclass(frozen=True)
class ProviderQuery:
    query: str
    api_query: str | None = None
    strategy: str = "primary"


def tokens(text: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"[a-z0-9]+(?:[-+][a-z0-9]+)*", text.casefold())))


def term_group(term: str) -> str:
    aliases = {
        "multi-modal": ("multi-modal", "multimodal", "multi modal"),
        "multimodal": ("multi-modal", "multimodal", "multi modal"),
        "prediction": ("prediction", "predictive", "forecasting"),
        "forecasting": ("prediction", "predictive", "forecasting"),
        "classification": ("classification", "classifier"),
    }
    choices = aliases.get(term, (term,))
    expressions = [f'all:"{choice}"' for choice in choices]
    return expressions[0] if len(expressions) == 1 else "(" + " OR ".join(expressions) + ")"


def with_dates(expression: str, filters: SearchFilters) -> str:
    if filters.start_date or filters.end_date:
        start = filters.start_date.strftime("%Y%m%d") + "0000" if filters.start_date else "180001010000"
        end = filters.end_date.strftime("%Y%m%d") + "2359" if filters.end_date else "220012312359"
        return f"({expression}) AND submittedDate:[{start} TO {end}]"
    return expression


def arxiv_queries(query: str, subject_terms: list[str], filters: SearchFilters) -> list[ProviderQuery]:
    query_tokens = tokens(query)
    if not query_tokens:
        raise ValueError("Use a nonempty English scholarly query.")
    anchors = list(dict.fromkeys(term for phrase in subject_terms for term in tokens(phrase)))
    if not anchors:
        # A direct/legacy call has no reliable distinction between subject and facet.
        expression = " AND ".join(term_group(term) for term in query_tokens)
        return [ProviderQuery(query, with_dates(expression, filters))]
    required = " AND ".join(term_group(term) for term in anchors)
    facets = [term for term in query_tokens if term not in anchors and term not in {"a", "an", "the", "of", "in", "for", "with", "and", "on", "from", "using"}]
    primary = required
    if facets:
        # A candidate needs the topic and at least one task facet, not every word.
        primary += " AND (" + " OR ".join(term_group(term) for term in facets) + ")"
    variants = [ProviderQuery(query, with_dates(primary, filters))]
    if facets:
        # All subject terms and explicit dates survive the one permitted relaxation.
        core = " ".join(dict.fromkeys(" ".join(tokens(phrase)) for phrase in subject_terms))
        variants.append(ProviderQuery(core, with_dates(required, filters), "topic_fallback"))
    return variants
