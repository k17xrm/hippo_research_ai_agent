import json
from email.message import Message
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse

import pytest

from tools.arxiv import ArxivSearch
from tools.semantic_scholar import SemanticScholarSearch


ARXIV_FEED = '''<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
<entry><id>http://arxiv.org/abs/2401.00001v2</id><title>A thermal\n imaging study</title>
<published>2024-01-01T00:00:00Z</published><summary>Test abstract.</summary>
<author><name>A Researcher</name></author><arxiv:doi>10.1/EXAMPLE</arxiv:doi></entry></feed>'''


@pytest.mark.asyncio
async def test_arxiv_builds_explicit_query_and_parses_provenance(monkeypatch):
    provider = ArxivSearch()
    sent = []

    async def request(url):
        sent.append(url)
        return ARXIV_FEED

    monkeypatch.setattr(provider, 'request_text', request)
    result = await provider.search('thermal imaging', 3)
    parameters = parse_qs(urlparse(sent[0]).query)
    assert parameters['search_query'] == ['all:"thermal" AND all:"imaging"']
    assert parameters['max_results'] == ['3']
    assert result[0].title == 'A thermal imaging study'
    assert result[0].doi == '10.1/example'
    assert result[0].arxiv_id == '2401.00001v2'
    assert result[0].provenance[0].source_id == '2401.00001v2'


@pytest.mark.asyncio
async def test_arxiv_error_feed_is_not_a_fake_paper(monkeypatch):
    provider = ArxivSearch()
    async def request(url):
        return '<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/api/errors#bad_query</id><title>Error</title></entry></feed>'
    monkeypatch.setattr(provider, 'request_text', request)
    with pytest.raises(RuntimeError, match='API query error'):
        await provider.search('battery', 2)


@pytest.mark.asyncio
async def test_semantic_scholar_nullable_fields_and_private_api_header(monkeypatch):
    provider = SemanticScholarSearch(api_key='test-only-key')
    sent = []
    async def request(url, headers):
        sent.append((url, headers))
        return json.dumps({'data': [{'paperId': 's1', 'title': 'A paper', 'abstract': None, 'authors': None, 'year': None, 'externalIds': {'DOI': 'https://doi.org/10.1/Test', 'ArXiv': '2401.00001'}}]})
    monkeypatch.setattr(provider, 'request_text', request)
    result = await provider.search('thermal imaging', 2)
    assert sent[0][1] == {'x-api-key': 'test-only-key'}
    assert result[0].authors == [] and result[0].abstract is None
    assert result[0].doi == '10.1/test'
    assert result[0].arxiv_id == '2401.00001'
    assert 'test-only-key' not in result[0].model_dump_json()


@pytest.mark.asyncio
async def test_retry_respects_retry_after_without_real_sleep(monkeypatch):
    provider = ArxivSearch()
    clock = [100.0]
    sleeps, calls = [], []
    headers = Message()
    headers['Retry-After'] = '5'
    def read(url, request_headers):
        calls.append(clock[0])
        if len(calls) == 1:
            raise HTTPError(url, 429, 'limited', headers, None)
        return ARXIV_FEED
    async def sleep(delay):
        sleeps.append(delay)
        clock[0] += delay
    monkeypatch.setattr('tools.base.time.monotonic', lambda: clock[0])
    monkeypatch.setattr('tools.base.asyncio.sleep', sleep)
    monkeypatch.setattr(provider, '_read_text', read)
    assert await provider.request_text('https://export.arxiv.org/api/query') == ARXIV_FEED
    assert calls == [100, 105]
    await provider.request_text('https://export.arxiv.org/api/query')
    assert calls[-1] == 108


@pytest.mark.asyncio
async def test_permanent_http_error_is_not_retried(monkeypatch):
    provider = SemanticScholarSearch()
    calls = []
    def read(url, headers):
        calls.append(url)
        raise HTTPError(url, 403, 'forbidden', Message(), None)
    monkeypatch.setattr(provider, '_read_text', read)
    with pytest.raises(RuntimeError, match='HTTP 403'):
        await provider.request_text('https://api.semanticscholar.org/graph/v1/paper/search')
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_arxiv_applies_exact_requested_dates_to_api_and_metadata(monkeypatch):
    from datetime import date
    from tools.search_constraints import SearchFilters
    provider=ArxivSearch()
    sent=[]
    async def request(url):
        sent.append(url)
        return ARXIV_FEED
    monkeypatch.setattr(provider,'request_text',request)
    papers=await provider.search_filtered('medical classification',3,SearchFilters(start_date=date(2021,11,18),end_date=date(2026,11,18)))
    expression=parse_qs(urlparse(sent[0]).query)['search_query'][0]
    assert 'submittedDate:[202111180000 TO 202611182359]' in expression
    assert papers[0].published_date==date(2024,1,1)


@pytest.mark.asyncio
async def test_semantic_scholar_applies_years_without_fabricating_publication_day(monkeypatch):
    from datetime import date
    from tools.search_constraints import SearchFilters
    provider=SemanticScholarSearch()
    sent=[]
    async def request(url,headers):
        sent.append(url)
        return json.dumps({'data':[{'paperId':'test','title':'Medical paper','year':2021,'publicationDate':None}]})
    monkeypatch.setattr(provider,'request_text',request)
    papers=await provider.search_filtered('medical classification',3,SearchFilters(start_date=date(2021,11,18),end_date=date(2026,11,18)))
    params=parse_qs(urlparse(sent[0]).query)
    assert params['year']==['2021-2026']
    assert 'publicationDate' in params['fields'][0]
    assert papers[0].published_date is None
