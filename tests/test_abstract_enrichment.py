import asyncio
from datetime import datetime, timezone
from email.message import Message
import json
from pathlib import Path
import shutil
from urllib.error import HTTPError

import pytest

from schemas.paper import Paper, PaperSource
from tools.abstract_parsing import identity_matches, parse_article_html, parse_pdf_abstract
from tools.abstracts import FetchedEvidence, PaperAbstractEnricher, read_public_evidence, validate_public_url


TITLE = 'Multimodal battery warning study'
DOI = '10.1234/example'
ABSTRACT = ('We combine infrared thermal images and voltage sensor measurements for battery failure prediction. '
            'The study compares synchronized inputs and provides a reproducible warning evaluation protocol.')


def paper(**updates):
    data = dict(source=PaperSource.CROSSREF, source_id=DOI, doi=DOI, title=TITLE, search_query='battery warning')
    return Paper(**(data | updates))


def response(url, data, content_type='application/json'):
    return FetchedEvidence(url, content_type, json.dumps(data).encode() if isinstance(data, dict) else data.encode())


@pytest.mark.asyncio
async def test_existing_abstract_is_preserved_without_network_or_cache(tmp_path, monkeypatch):
    enricher = PaperAbstractEnricher(tmp_path/'cache')
    async def unexpected(*args): raise AssertionError('Must not fetch existing abstracts')
    monkeypatch.setattr(enricher, '_fetch', unexpected)
    original = paper(abstract=ABSTRACT)
    assert (await enricher.enrich([original]))[0] is original
    assert not list(tmp_path.rglob('*.json'))


@pytest.mark.asyncio
async def test_exact_doi_enrichment_preserves_original_and_reuses_concurrent_and_disk_cache(tmp_path, monkeypatch):
    enricher = PaperAbstractEnricher(tmp_path/'cache')
    calls = []
    async def fetch(url, headers=None):
        calls.append(url)
        await asyncio.sleep(0)
        return response(url, {'resultList':{'result':[{'doi':DOI,'title':TITLE,'abstractText':ABSTRACT}]}})
    monkeypatch.setattr(enricher, '_fetch', fetch)
    original = paper()
    before = original.model_dump_json()
    first, second = await enricher.enrich([original, original.model_copy()])
    assert len(calls) == 1 and first.abstract == second.abstract == ABSTRACT
    assert original.model_dump_json() == before
    assert first.abstract_records[0].method == 'exact_doi'
    assert first.abstract_records[0].doi == DOI
    assert first.abstract_records[0].fetched_at.tzinfo is not None
    assert first.abstract_attempts[0].status == 'found'
    assert second.abstract_attempts[-1].status == 'cache_hit'
    assert len(list((tmp_path/'cache').glob('*.json'))) == 1
    fresh = PaperAbstractEnricher(tmp_path/'cache')
    async def unexpected(*args): raise AssertionError('Disk cache should prevent another request')
    monkeypatch.setattr(fresh,'_fetch',unexpected)
    cached = (await fresh.enrich([original]))[0]
    assert cached.abstract == ABSTRACT and cached.abstract_attempts[0].detail == 'disk'


@pytest.mark.asyncio
async def test_failed_recovery_is_cached_only_for_current_session(tmp_path, monkeypatch):
    enricher, calls = PaperAbstractEnricher(tmp_path/'cache'), []
    async def fetch(url, headers=None):
        calls.append(url)
        return response(url, {})
    monkeypatch.setattr(enricher,'_fetch',fetch)
    result = await enricher.enrich([paper()])
    count = len(calls)
    again = await enricher.enrich([paper()])
    assert len(calls) == count and result[0].abstract is None
    assert again[0].abstract_attempts[-1].status == 'cache_hit'
    assert not list((tmp_path/'cache').glob('*.json'))


@pytest.mark.asyncio
async def test_different_doi_abstract_is_never_attached_even_when_title_matches(tmp_path, monkeypatch):
    enricher = PaperAbstractEnricher(tmp_path/'cache')
    async def fetch(url, headers=None):
        if 'europepmc' in url:
            return response(url, {'resultList':{'result':[{'doi':'10.9999/other','title':TITLE,'abstractText':ABSTRACT}]}})
        return response(url,{})
    monkeypatch.setattr(enricher,'_fetch',fetch)
    result = (await enricher.enrich([paper()]))[0]
    assert result.abstract is None
    assert any(attempt.status == 'identity_mismatch' for attempt in result.abstract_attempts)


@pytest.mark.asyncio
async def test_publisher_page_is_followed_after_metadata_has_no_abstract(tmp_path, monkeypatch):
    enricher = PaperAbstractEnricher(tmp_path/'cache')
    calls = []
    html = f'<meta name="citation_doi" content="{DOI}"><meta name="citation_title" content="{TITLE}"><section id="abstract"><h2>Abstract</h2><p>{ABSTRACT}</p></section>'
    async def fetch(url, headers=None):
        calls.append(url)
        if url.startswith('https://doi.org/'):
            return response('https://publisher.example/article',html,'text/html')
        return response(url,{})
    monkeypatch.setattr(enricher,'_fetch',fetch)
    item = (await enricher.enrich([paper()]))[0]
    assert item.abstract == ABSTRACT
    assert item.abstract_records[0].url == 'https://publisher.example/article'
    assert item.abstract_records[0].method == 'html_section'
    assert not any('api.crossref.org' in url for url in calls)  # original Crossref record already lacked it


@pytest.mark.asyncio
async def test_recovery_budget_leaves_candidate_unmodified_and_records_reason(tmp_path, monkeypatch):
    enricher = PaperAbstractEnricher(tmp_path/'cache',budget_seconds=0.001)
    async def fetch(*args): await asyncio.Event().wait()
    monkeypatch.setattr(enricher,'_fetch',fetch)
    original = paper()
    result = (await enricher.enrich([original]))[0]
    assert result.abstract is None and result.source_id == original.source_id
    assert any(attempt.status == 'budget_exceeded' for attempt in result.abstract_attempts)


@pytest.mark.asyncio
async def test_cache_write_failure_does_not_discard_recovered_evidence(tmp_path, monkeypatch):
    enricher = PaperAbstractEnricher(tmp_path/'cache')
    async def fetch(url, headers=None):
        return response(url,{'resultList':{'result':[{'doi':DOI,'title':TITLE,'abstractText':ABSTRACT}]}})
    def fail(*args): raise OSError('read only cache')
    monkeypatch.setattr(enricher,'_fetch',fetch)
    monkeypatch.setattr(enricher,'_save',fail)
    result = (await enricher.enrich([paper()]))[0]
    assert result.abstract == ABSTRACT
    assert any(attempt.source == 'cache' and attempt.status == 'fetch_failed' for attempt in result.abstract_attempts)


@pytest.mark.parametrize('markup,method',[
    (f'<meta name="citation_abstract" content="{ABSTRACT}">','html_meta'),
    (f'<script type="application/ld+json">{json.dumps({"@type":"ScholarlyArticle","headline":TITLE,"abstract":ABSTRACT})}</script>','json_ld'),
    (f'<h2>Abstract</h2><p>{ABSTRACT}</p><h2>Introduction</h2><p>Do not include this section.</p>','html_heading'),
])
def test_html_abstract_parsers_require_identity_and_avoid_other_sections(markup, method):
    html = f'<meta name="citation_title" content="{TITLE}">' + markup
    parsed = parse_article_html(html,'https://publisher.example/article',TITLE,DOI)
    assert parsed.identity_verified and parsed.abstract == ABSTRACT and parsed.method == method
    wrong = parse_article_html(html,'https://publisher.example/article','Completely different study',DOI)
    assert not wrong.identity_verified and wrong.abstract is None


def test_metadata_doi_conflict_wins_over_matching_title_and_marketing_text_is_not_abstract():
    html = f'<meta name="citation_title" content="{TITLE}"><meta name="citation_doi" content="10.9999/other"><meta name="citation_abstract" content="{ABSTRACT}">'
    assert not parse_article_html(html,'https://publisher.example',TITLE,DOI).identity_verified
    marketing = f'<h1>{TITLE}</h1><meta property="og:description" content="{ABSTRACT}">'
    assert parse_article_html(marketing,'https://publisher.example',TITLE,DOI).abstract is None
    assert identity_matches('A: title',None,['A title'],[])


@pytest.mark.parametrize('address',['127.0.0.1','10.0.0.1','169.254.169.254','::1'])
def test_private_paper_destinations_are_rejected(monkeypatch,address):
    monkeypatch.setattr('tools.abstracts.socket.getaddrinfo',lambda *args,**kwargs:[(2,1,6,'',(address,443))])
    with pytest.raises(ValueError,match='public'):
        validate_public_url('https://paper.example/article')


def test_redirect_destination_is_revalidated_before_request(monkeypatch):
    calls=[]
    def addresses(host,*args,**kwargs):return [(2,1,6,'',('127.0.0.1' if host=='localhost' else '8.8.8.8',443))]
    class Opener:
        def open(self, request, timeout):
            calls.append(request.full_url)
            headers=Message(); headers['Location']='http://localhost/secret'
            raise HTTPError(request.full_url,302,'redirect',headers,None)
    monkeypatch.setattr('tools.abstracts.socket.getaddrinfo',addresses)
    monkeypatch.setattr('tools.abstracts.build_opener',lambda *args:Opener())
    with pytest.raises(ValueError,match='public'):
        read_public_evidence('https://paper.example/article',{})
    assert calls==['https://paper.example/article']


def tiny_pdf():
    lines=[TITLE,'Abstract',ABSTRACT[:90],ABSTRACT[90:],'Keywords: battery, warning','1. Introduction','This is not part of the abstract.']
    commands=['BT /F1 10 Tf 50 780 Td']
    for index,line in enumerate(lines):
        if index:commands.append('0 -15 Td')
        commands.append('('+line.replace('\\','\\\\').replace('(','\\(').replace(')','\\)')+') Tj')
    commands.append('ET')
    stream='\n'.join(commands).encode()
    objects=[b'<< /Type /Catalog /Pages 2 0 R >>',b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',f'<< /Length {len(stream)} >>\nstream\n'.encode()+stream+b'\nendstream']
    data=bytearray(b'%PDF-1.4\n'); offsets=[0]
    for index,obj in enumerate(objects,1):
        offsets.append(len(data)); data.extend(f'{index} 0 obj\n'.encode()+obj+b'\nendobj\n')
    start=len(data); data.extend(f'xref\n0 {len(offsets)}\n0000000000 65535 f \n'.encode())
    for offset in offsets[1:]:data.extend(f'{offset:010d} 00000 n \n'.encode())
    data.extend(f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF'.encode())
    return bytes(data)


@pytest.mark.skipif(shutil.which('pdftotext') is None,reason='Optional Poppler extractor not installed')
def test_public_pdf_fallback_extracts_only_abstract_and_checks_title():
    parsed=parse_pdf_abstract(tiny_pdf(),TITLE,DOI)
    assert parsed.identity_verified and 'infrared thermal images' in parsed.abstract
    assert 'Introduction' not in parsed.abstract and 'Keywords' not in parsed.abstract
    assert not parse_pdf_abstract(tiny_pdf(),'Unrelated paper title',DOI).identity_verified


@pytest.mark.asyncio
async def test_missing_abstract_enrichment_precedes_review_and_leaves_api_statistics_alone():
    from agents.search import SearchAgent
    from llm.search_relevance import RelevanceAssessment
    from schemas.research import ResearchTask
    from tools.base import PaperSearchProvider
    order=[]
    class Source(PaperSearchProvider):
        name='fixture'
        async def search(self,*args):return [paper()]
    class Enricher:
        async def enrich(self,papers):
            order.append('abstract')
            return [item.model_copy(update={'abstract':ABSTRACT}) for item in papers]
    class Assessor:
        async def assess(self,query,task,papers,filters):
            order.append('review')
            assert papers[0].abstract==ABSTRACT
            return RelevanceAssessment(papers)
    result=await SearchAgent([Source()],abstract_enricher=Enricher(),relevance_assessor=Assessor()).run(ResearchTask(id='t',title='Warning',objective='Compare warning methods'),queries=['battery warning'])
    assert order==['abstract','review']
    assert result.availability[0].requests==1 and result.availability[0].success_rate==1
