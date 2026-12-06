"""v8: v7 + generic rules (all collection totals, named population type, comparison rows from matching table rows); full live run.

No gold fields, expected values or pages are passed to the agent. Every request/response is logged.
"""
import asyncio, json, time
from pathlib import Path
from ollama import AsyncClient
from agents.analyst import AnalystAgent
from config.settings import Settings
ROOT = Path(__file__).parent
QUESTION = '리튬이온 배터리 열폭주 조기 경보의 입력 신호, 검증 조건, 성능과 선행 시간'
original_chat = AsyncClient.chat
async def chat(self, **request):
    record = {'request': request, 'cache_replay': False}
    try:
        response = await original_chat(self, **request)
        record['response'] = response.model_dump(mode='json')
        return response
    except BaseException as exc:
        record['error_type'] = type(exc).__name__
        raise
    finally:
        with (ROOT / 'calls_v8.jsonl').open('a') as out:
            out.write(json.dumps(record, ensure_ascii=False) + '\n')
AsyncClient.chat = chat
async def event(e): print(e.message, flush=True)
async def main():
    settings = Settings.from_env()
    for pid in ('P01', 'P04', 'P05'):
        target = ROOT / f'analysis_{pid}_v8.json'
        if target.exists(): raise FileExistsError(target)
        start = time.monotonic()
        result = await AnalystAgent(settings, event).run(
            Path(f'evaluation/data/battery_pilot_v1/inputs/full_text/{pid}.pdf'), paper_id=pid, question=QUESTION)
        target.write_text(json.dumps([result.model_dump(mode='json')], ensure_ascii=False, indent=2))
        print(pid, result.status, len(result.findings), [c['error_type'] for c in result.calls],
              round(time.monotonic() - start, 1), 'seconds', flush=True)
asyncio.run(main())
