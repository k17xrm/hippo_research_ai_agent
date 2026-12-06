import json
from datetime import date
from email.message import Message
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse

import pytest

from agents.search import SearchAgent, deduplicate_papers
from schemas.paper import PaperSource, SearchAttempt
from schemas.research import ResearchTask
from schemas.search import SearchQueryPlan
from tools.arxiv import ArxivSearch
from tools.base import ProviderCooldownError
from tools.crossref import CrossrefSearch
from tools.ieee import IEEESearch
from tools.openalex import OpenAlexSearch
from tools.providers import default_providers
from tools.query_strategy import arxiv_queries
from tools.search_availability import summarize_availability
from tools.search_constraints import SearchFilters
from tools.semantic_scholar import SemanticScholarSearch
from ui.search_results import availability_lines

EMPTY = '<feed xmlns="http://www.w3.org/2005/Atom"></feed>'
FEED = '''<feed xmlns="http://www.w3.org/2005/Atom"><entry>
<id>https://arxiv.org/abs/2401.00001v1</id><title>A battery study</title>
<published>2024-03-05T00:00:00Z</published><summary>Battery warning.</summary>
</entry></feed>'''
ANCHORS = ['battery thermal runaway', 'state prediction', 'multi-modal data']
QUERY = 'battery thermal runaway state prediction multi-modal data fusion sensor signals'


def test_arxiv_groups_synonyms_and_task_facets_and_preserves_constraints():
    filters = SearchFilters(start_date=date(2020, 5, 6), end_date=date(2024, 8, 9))
    variants = arxiv_queries(QUERY, ANCHORS, filters)
    assert [v.strategy for v in variants] == ['primary', 'topic_fallback']
    for variant in variants:
        assert 'all:"battery"' in variant.api_query and 'all:"thermal"' in variant.api_query
        assert 'all:"runaway"' in variant.api_query and 'all:"state"' in variant.api_query
        assert '(all:"prediction" OR all:"predictive" OR all:"forecasting")' in variant.api_query
        assert '(all:"multi-modal" OR all:"multimodal" OR all:"multi modal")' in variant.api_query
        assert 'submittedDate:[202005060000 TO 202408092359]' in variant.api_query
    assert '(all:"fusion" OR all:"sensor" OR all:"signals")' in variants[0].api_query
    assert 'all:"fusion"' not in variants[1].api_query
    assert 'all:"multi-modal"' in variants[1].api_query  # modality was not relaxed


@pytest.mark.asyncio
async def test_empty_arxiv_falls_back_once_and_records_executed_query(monkeypatch):
    provider = ArxivSearch()
    sent = []
    async def request(url):
        sent.append(url)
        return EMPTY if len(sent) == 1 else FEED
    monkeypatch.setattr(provider, 'request_text', request)
    agent = SearchAgent([provider])
    agent.query_plan = SearchQueryPlan(subject_terms=ANCHORS, tasks=[{'task_id':'t1','queries':[QUERY]}])
    result = await agent.run(ResearchTask(id='t1',title='Fusion',objective='Compare multimodal predictors'),queries=[QUERY])
    assert len(sent) == 2 and len(result.papers) == 1
    assert [a.strategy for a in result.attempts] == ['primary', 'topic_fallback']
    assert [a.result_count for a in result.attempts] == [0, 1]
    assert result.attempts[1].original_query == QUERY
    assert result.papers[0].search_query == result.attempts[1].query
    assert result.attempts[1].provider_query == parse_qs(urlparse(sent[1]).query)['search_query'][0]
    assert result.availability[0].requests == 2 and result.availability[0].empty_responses == 1


@pytest.mark.asyncio
@pytest.mark.parametrize('outcome', ['success', 'error'])
async def test_nonempty_or_failed_arxiv_does_not_trigger_relaxation(monkeypatch, outcome):
    provider, sent = ArxivSearch(), []
    async def request(url):
        sent.append(url)
        if outcome == 'error':
            raise RuntimeError('HTTP 503')
        return FEED
    monkeypatch.setattr(provider, 'request_text', request)
    agent = SearchAgent([provider])
    agent.query_plan = SearchQueryPlan(subject_terms=ANCHORS,tasks=[{'task_id':'t1','queries':[QUERY]}])
    task = ResearchTask(id='t1',title='Fusion',objective='Compare multimodal predictors')
    if outcome == 'error':
        from agents.search import SearchError
        with pytest.raises(SearchError):
            await agent.run(task, queries=[QUERY])
    else:
        await agent.run(task, queries=[QUERY])
    assert len(sent) == 1


@pytest.mark.asyncio
async def test_two_empty_queries_reuse_same_topic_fallback(monkeypatch):
    provider, sent = ArxivSearch(), []
    async def request(url):
        sent.append(url)
        return EMPTY
    monkeypatch.setattr(provider, 'request_text', request)
    agent = SearchAgent([provider])
    agent.query_plan = SearchQueryPlan(subject_terms=ANCHORS,tasks=[{'task_id':'t1','queries':[QUERY]}])
    result = await agent.run(ResearchTask(id='t1',title='Fusion',objective='Compare predictors'),queries=[QUERY,QUERY+' imaging'])
    assert len(sent) == 3  # two primary calls and only one common fallback
    assert sum(a.strategy == 'topic_fallback' for a in result.attempts) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize('retry_after', ['5', '120'])
async def test_429_cooldown_skips_later_queries_and_respects_server_wait(monkeypatch, retry_after):
    provider = SemanticScholarSearch(retries=0)
    clock, calls = [100.0], []
    headers = Message()
    headers['Retry-After'] = retry_after
    def read(url, headers_in):
        calls.append(clock[0])
        if len(calls) == 1:
            raise HTTPError(url,429,'limited',headers,None)
        return '{}'
    async def sleep(delay):
        clock[0] += delay
    monkeypatch.setattr('tools.base.time.monotonic', lambda:clock[0])
    monkeypatch.setattr('tools.base.asyncio.sleep', sleep)
    monkeypatch.setattr(provider,'_read_text',read)
    with pytest.raises(RuntimeError,match='HTTP 429'):
        await provider.request_text('https://api.semanticscholar.org/test')
    with pytest.raises(ProviderCooldownError):
        await provider.request_text('https://api.semanticscholar.org/test2')
    assert len(calls) == 1
    clock[0] += max(60,int(retry_after))
    await provider.request_text('https://api.semanticscholar.org/test3')
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_agent_and_ui_separate_cooldown_skips_from_real_failures(monkeypatch):
    source = SemanticScholarSearch(retries=0)
    clock = [100.0]
    async def sleep(delay): clock[0] += delay
    def read(url, headers): raise HTTPError(url,429,'limited',Message(),None)
    monkeypatch.setattr('tools.base.time.monotonic', lambda:clock[0])
    monkeypatch.setattr('tools.base.asyncio.sleep', sleep)
    monkeypatch.setattr(source,'_read_text',read)
    from agents.search import SearchError
    with pytest.raises(SearchError) as exc:
        await SearchAgent([source]).run(ResearchTask(id='t1',title='Battery',objective='Compare predictors'),queries=['battery prediction','battery forecasting'])
    result = exc.value.result
    row = result.availability[0]
    assert row.requests == 1 and row.failures == 1 and row.skipped == 1
    assert row.error_counts == {'rate_limited':1}
    assert [a.skipped for a in result.attempts] == [False,True]
    skipped_only = summarize_availability([SearchAttempt(source='s',query='q',elapsed_ms=0,error='cooldown',skipped=True)])
    from types import SimpleNamespace
    assert '요청 없음' in availability_lines(SimpleNamespace(search_availability=skipped_only))[0]


@pytest.mark.asyncio
async def test_crossref_parses_partial_dates_and_abstract_markup(monkeypatch):
    provider, sent = CrossrefSearch(), []
    async def request(url):
        sent.append(url)
        return json.dumps({'message':{'items':[
            {'DOI':'10.1/ABC','title':['Battery <i>fusion</i>'],'abstract':'<jats:p>A &amp; B.</jats:p>','published':{'date-parts':[[2024,3]]},'container-title':['IEEE Sensors Journal'],'author':[{'given':'A','family':'Researcher'}],'type':'journal-article'},
            {'DOI':'10.1/book','title':['Not a paper'],'type':'book'}
        ]}})
    monkeypatch.setattr(provider,'request_text',request)
    papers = await provider.search_filtered('battery fusion',3,SearchFilters(start_date=date(2020,5,6),end_date=date(2024,8,9)))
    params = parse_qs(urlparse(sent[0]).query)
    assert set(params['filter'][0].split(',')) == {'type:journal-article','type:proceedings-article','type:posted-content','from-pub-date:2020-05-06','until-pub-date:2024-08-09'}
    assert len(papers) == 1 and papers[0].source is PaperSource.CROSSREF
    assert papers[0].title == 'Battery fusion' and papers[0].abstract == 'A & B.'
    assert papers[0].doi == '10.1/abc' and papers[0].venue == 'IEEE Sensors Journal'
    assert papers[0].year == 2024 and papers[0].published_date is None


@pytest.mark.asyncio
async def test_openalex_reconstructs_abstract_and_keeps_arxiv_identity_without_key_leak(monkeypatch):
    provider, sent = OpenAlexSearch(api_key='private-test-key'), []
    async def request(url):
        sent.append(url)
        return json.dumps({'results':[{'id':'https://openalex.org/W1','title':'Battery fusion','publication_year':2024,'publication_date':'2024-03-05','doi':'https://doi.org/10.1/ABC','abstract_inverted_index':{'sensor':[2],'Battery':[0],'and':[1]},'authorships':[{'author':{'display_name':'A Researcher'}}],'primary_location':{'source':{'display_name':'CVPR'},'landing_page_url':'https://doi.org/10.1/ABC'},'locations':[{'landing_page_url':'https://arxiv.org/abs/2401.00001v2'}]}]})
    monkeypatch.setattr(provider,'request_text',request)
    papers = await provider.search_filtered('battery fusion',3,SearchFilters(start_date=date(2020,5,6)))
    assert parse_qs(urlparse(sent[0]).query)['api_key'] == ['private-test-key']
    assert parse_qs(urlparse(sent[0]).query)['filter'] == ['from_publication_date:2020-05-06']
    assert papers[0].abstract == 'Battery and sensor'
    assert papers[0].arxiv_id == '2401.00001v2' and papers[0].venue == 'CVPR'
    assert papers[0].published_date == date(2024,3,5)
    assert 'private-test-key' not in papers[0].model_dump_json()


@pytest.mark.asyncio
async def test_ieee_uses_key_and_year_filter_without_inventing_a_publication_day(monkeypatch):
    provider, sent = IEEESearch(api_key='private-test-key'), []
    async def request(url):
        sent.append(url)
        return json.dumps({'articles':[{'article_number':'123','title':'Battery fusion','abstract':'<p>Warning model.</p>','publication_title':'IEEE Sensors Journal','publication_year':'2024','publication_date':'March 2024','authors':{'authors':[{'full_name':'A Researcher'}]},'doi':'10.1/abc','html_url':'https://ieeexplore.ieee.org/document/123?apikey=private-test-key'}]})
    monkeypatch.setattr(provider,'request_text',request)
    papers = await provider.search_filtered('battery fusion',3,SearchFilters(start_date=date(2020,5,6),end_date=date(2024,8,9)))
    params = parse_qs(urlparse(sent[0]).query)
    assert params['apikey'] == ['private-test-key'] and params['start_year'] == ['2020'] and params['end_year'] == ['2024']
    assert papers[0].source is PaperSource.IEEE and papers[0].published_date is None
    assert papers[0].year == 2024 and papers[0].abstract == 'Warning model.'
    assert 'private-test-key' not in papers[0].model_dump_json()
    assert str(papers[0].url) == 'https://ieeexplore.ieee.org/document/123'


@pytest.mark.asyncio
@pytest.mark.parametrize('provider', [CrossrefSearch,OpenAlexSearch,lambda:IEEESearch(api_key='test-only')])
async def test_error_payload_is_not_a_successful_empty_result(monkeypatch, provider):
    source = provider()
    async def request(url): return json.dumps({'error':'unavailable'})
    monkeypatch.setattr(source,'request_text',request)
    with pytest.raises(ValueError):
        await source.search('battery',3)


def test_default_sources_and_optional_ieee(monkeypatch):
    monkeypatch.delenv('IEEE_XPLORE_API_KEY',raising=False)
    assert {p.name for p in default_providers()} == {'semantic_scholar','arxiv','openalex','crossref'}
    monkeypatch.setenv('IEEE_XPLORE_API_KEY','test-only')
    assert {p.name for p in default_providers()} == {'semantic_scholar','arxiv','openalex','crossref','ieee'}


def test_new_sources_merge_same_doi_without_losing_retrieval_origins():
    from schemas.paper import Paper
    papers = [Paper(source=source,source_id=source.value,title='Battery fusion',doi='10.1/abc',search_query='battery fusion') for source in [PaperSource.SEMANTIC_SCHOLAR,PaperSource.CROSSREF,PaperSource.OPENALEX,PaperSource.IEEE]]
    merged = deduplicate_papers(papers)
    assert len(merged) == 1 and len(merged[0].provenance) == 4


@pytest.mark.asyncio
async def test_concurrent_queries_waiting_on_same_source_do_not_bypass_cooldown(monkeypatch):
    import asyncio
    provider, calls = SemanticScholarSearch(retries=0), []
    def read(url, headers):
        calls.append(url)
        raise HTTPError(url,429,'limited',Message(),None)
    monkeypatch.setattr(provider,'_read_text',read)
    results = await asyncio.gather(provider.request_text('https://api.semanticscholar.org/q1'),provider.request_text('https://api.semanticscholar.org/q2'),return_exceptions=True)
    assert len(calls) == 1
    assert sum(isinstance(error,ProviderCooldownError) for error in results) == 1


@pytest.mark.asyncio
async def test_long_retry_after_on_first_failure_blocks_next_request_without_short_retry(monkeypatch):
    provider, calls = SemanticScholarSearch(retries=1), []
    headers = Message()
    headers['Retry-After'] = '120'
    def read(url, headers_in):
        calls.append(url)
        raise HTTPError(url,429,'limited',headers,None)
    monkeypatch.setattr(provider,'_read_text',read)
    with pytest.raises(RuntimeError,match='retry after 120s'):
        await provider.request_text('https://api.semanticscholar.org/q1')
    with pytest.raises(ProviderCooldownError):
        await provider.request_text('https://api.semanticscholar.org/q2')
    assert len(calls) == 1
