import asyncio, json, time
from pathlib import Path
from agents.analyst import AnalystAgent
from config.settings import Settings
ROOT=Path(__file__).parent
QUESTION='리튬이온 배터리 열폭주 조기 경보의 입력 신호, 검증 조건, 성능과 선행 시간'
async def event(e):
 print(e.message,flush=True)
async def main():
 settings=Settings.from_env()
 for pid in ('P01','P04','P05'):
  target=ROOT/f'analysis_{pid}_v2.json'
  if target.exists():raise FileExistsError(target)
  start=time.monotonic()
  r=await AnalystAgent(settings,event).run(Path(f'evaluation/data/battery_pilot_v1/inputs/full_text/{pid}.pdf'),paper_id=pid,question=QUESTION)
  target.write_text(json.dumps([r.model_dump(mode='json')],ensure_ascii=False,indent=2))
  print(pid,r.status,len(r.findings),len(r.calls),round(time.monotonic()-start,1),'seconds',flush=True)
from ollama import AsyncClient
original_chat = AsyncClient.chat
async def recorded_chat(self, **request):
 record = {'request': request}
 try:
  response = await original_chat(self, **request)
  record['response'] = response.model_dump(mode='json')
  return response
 except BaseException as exc:
  record['error_type'] = type(exc).__name__
  raise
 finally:
  with (ROOT/'calls_v2.jsonl').open('a') as out:
   out.write(json.dumps(record,ensure_ascii=False)+'\n')
AsyncClient.chat = recorded_chat
asyncio.run(main())
