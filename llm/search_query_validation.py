"""Normalize keyword syntax without silently accepting missing Planner tasks."""

import json
import re
import unicodedata

from pydantic import ValidationError

from schemas.search import MAX_QUERY_CHARACTERS, SearchQueryPlan

GENERIC = {'research','trends','recent','study','studies','analysis','method','methods','approach','approaches','application','applications'}
FILLER = GENERIC | {'the','a','an','of','in','for','with','and','on','using'}


def keyword_tokens(text: str) -> list[str]:
    text = re.sub(r"\b([A-Za-z]+)['’]s\b", r"\1", text)
    return re.findall(r'[A-Za-z0-9]+(?:[-+][A-Za-z0-9]+)*', text)


def require_latin_keywords(values: list[str], field: str) -> None:
    if any(
        char.isalpha() and 'LATIN' not in unicodedata.name(char, '')
        for value in values
        for char in value
    ):
        raise ValueError(f'Translate {field} into English scholarly keywords before normalization.')


def prepend_subject_terms(query: str, anchors: list[str]) -> str:
    padded = ' ' + query.casefold().replace('-', ' ') + ' '
    missing = [term for term in anchors if ' ' + term.casefold().replace('-', ' ') + ' ' not in padded]
    result = ' '.join([*missing, query])
    if len(result) <= MAX_QUERY_CHARACTERS or len(query) > MAX_QUERY_CHARACTERS or not missing:
        return result

    # Keyword search can retain every distinct term without repeating words
    # that appear in both the subject phrases and the existing task query.
    present = set(query.casefold().split())
    extra = []
    for token in keyword_tokens(' '.join(missing)):
        key = token.casefold()
        if key not in present:
            extra.append(token)
            present.add(key)
    return ' '.join([*extra, query])


def parse_query_response(content: str, expected_task_ids: set[str]) -> SearchQueryPlan:
    payload = json.loads(content)
    if not isinstance(payload, dict):
        raise ValueError('The search-query response must be a JSON object.')
    terms = payload.get('subject_terms')
    if isinstance(terms, list) and all(isinstance(term, str) for term in terms):
        require_latin_keywords(terms, 'subject_terms')
        normalized = [' '.join(keyword_tokens(term)) for term in terms]
        payload['subject_terms'] = list(dict.fromkeys(term for term in normalized if term and not set(term.casefold().split()) <= GENERIC))
    # Normalize only known string fields. Pydantic still checks the full final
    # structure, unknown fields, cardinality, and exact task-ID coverage below.
    anchors = payload.get('subject_terms', [])
    anchors = anchors if isinstance(anchors, list) and all(isinstance(term, str) for term in anchors) else []
    protected = {token.casefold() for term in anchors for token in keyword_tokens(term)}
    tasks = payload.get('tasks', [])
    for task in tasks if isinstance(tasks, list) else []:
        if not isinstance(task, dict) or not isinstance(task.get('queries'), list) or not all(isinstance(query, str) for query in task['queries']):
            continue
        require_latin_keywords(task['queries'], 'task queries')
        queries: dict[str, str] = {}
        for raw in task['queries']:
            tokens = keyword_tokens(raw)
            cleaned = ' '.join(token for token in tokens if token.casefold() not in FILLER or token.casefold() in protected)
            query = prepend_subject_terms(cleaned, anchors)
            queries.setdefault(query.casefold(), query)
        task['queries'] = list(queries.values())
    result = SearchQueryPlan.model_validate(payload)
    if not result.subject_terms:
        raise ValueError('Search queries must declare meaningful English subject_terms.')
    if {task.task_id for task in result.tasks} != expected_task_ids:
        raise ValueError('Search task IDs must match the Planner task IDs exactly.')
    return result


def validation_detail(error: Exception) -> str:
    """Expose the failed condition, not private user/model input or a traceback."""
    if isinstance(error, ValidationError):
        return '; '.join(f"{'.'.join(map(str, item['loc'])) or 'response'}: {item['msg']}" for item in error.errors(include_input=False, include_url=False)[:2])
    if isinstance(error, json.JSONDecodeError):
        return 'Response was not valid JSON.'
    return str(error)[:250]
