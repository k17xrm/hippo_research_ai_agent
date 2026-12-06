"""Replay cached public abstracts locally; does not rerun Planner or search APIs."""
import asyncio
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from config.settings import Settings
from llm.search_relevance import OllamaRelevanceAssessor
from schemas.paper import Paper
from schemas.research import ResearchTask
from tools.search_constraints import SearchFilters


async def main():
    records = [json.loads(p.read_text()) for p in (ROOT / 'storage/abstract_cache').glob('*.json')]
    selected = [d for d in records if d['doi'] in {'10.1038/s41597-026-07857-1', '10.1109/icmtim65484.2025.11040430'}]
    papers = [Paper(source='crossref', source_id=d['doi'], doi=d['doi'], title=d['title'], abstract=d['text'], search_query='cached diagnostic, no new search') for d in selected]
    task = ResearchTask(id='diagnostic-fusion', title='다중 모달 데이터 통합 모델 설계 연구 조사', objective='열화상 이미지와 센서 데이터를 통합하여 배터리 상태를 예측하는 다중 모달 모델에 대한 연구 논문들을 조사하여, 통합 모델 설계 전략을 파악합니다.')
    question = '배터리 열폭주 조기 예측을 위한 열화상 이미지와 센서 데이터 융합 모델 설계 관련 논문 조사'
    start = time.perf_counter()
    result = await OllamaRelevanceAssessor(Settings.from_env()).assess(question, task, papers, SearchFilters())
    document = {'scope':'Diagnostic replay, not a reconstruction of the 10:54:32 user session', 'elapsed_ms':(time.perf_counter()-start)*1000, 'question':question, 'task':task.model_dump(), 'fixture_hashes':{d['doi']:hashlib.sha256(d['text'].encode()).hexdigest() for d in selected}, 'papers':[p.model_dump(mode='json') for p in result.papers], 'calls':result.calls, 'errors':result.errors}
    destination = Path(__file__).parent / sys.argv[1]
    if destination.exists():
        raise FileExistsError(destination)
    destination.write_text(json.dumps(document, ensure_ascii=False, indent=2))
    print(json.dumps({'output':str(destination), 'elapsed_ms':document['elapsed_ms'], 'labels':[p.relevance_label.value for p in result.papers], 'errors':result.errors, 'call_errors':[{ 'stage':c['stage'], 'error':c['error_type']} for c in result.calls]}, ensure_ascii=False))


if __name__ == '__main__':
    asyncio.run(main())
