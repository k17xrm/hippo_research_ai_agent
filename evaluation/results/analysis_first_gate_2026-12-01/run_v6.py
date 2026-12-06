"""v6: same as v5 after dropping unsupplied source IDs per finding; P05 only (P01/P04 unaffected)."""
import asyncio, json, time
from pathlib import Path
from ollama import AsyncClient, ChatResponse
from agents.analyst import AnalystAgent
from config.settings import Settings
ROOT=Path(__file__).parent
QUESTION='리튬이온 배터리 열폭주 조기 경보의 입력 신호, 검증 조건, 성능과 선행 시간'
for pid in ('P01','P04','P05'):
 assert (ROOT/f'analysis_{pid}_v4.json').exists(), 'Wait for v4 extraction to finish.'
cache={}
for line in (ROOT/'calls_v4.jsonl').read_text().splitlines():
 record=json.loads(line)
 if record.get('response'):
  cache[json.dumps(record['request'],sort_keys=True,ensure_ascii=False)]=record['response']
original_chat=AsyncClient.chat
async def chat(self, **request):
 key=json.dumps(request,sort_keys=True,ensure_ascii=False)
 payload=json.loads(request['messages'][1]['content'])
 live=payload['focus']['kind']=='consistency_review'
 record={'request':request,'cache_replay':not live}
 try:
  if live:
   response=await original_chat(self,**request)
  else:
   if key not in cache:raise ValueError('No exact extraction request in the saved inference cache.')
   response=ChatResponse.model_validate(cache[key])
  record['response']=response.model_dump(mode='json')
  return response
 except BaseException as exc:
  record['error_type']=type(exc).__name__
  raise
 finally:
  with (ROOT/'calls_v6.jsonl').open('a') as out:out.write(json.dumps(record,ensure_ascii=False)+'\n')
AsyncClient.chat=chat
async def event(e): print(e.message,flush=True)
async def main():
 settings=Settings.from_env()
 for pid in ('P05',):
  target=ROOT/f'analysis_{pid}_v6.json'
  if target.exists():raise FileExistsError(target)
  start=time.monotonic()
  result=await AnalystAgent(settings,event).run(Path(f'evaluation/data/battery_pilot_v1/inputs/full_text/{pid}.pdf'),paper_id=pid,question=QUESTION)
  for c in result.calls:
   c['cache_replay']=c.get('stage')!='source_consistency_review'
   if c['cache_replay']:c['original_run']='calls_v4.jsonl'
  target.write_text(json.dumps([result.model_dump(mode='json')],ensure_ascii=False,indent=2))
  print(pid,result.status,len(result.findings),[c['error_type'] for c in result.calls],round(time.monotonic()-start,1),'seconds',flush=True)
asyncio.run(main())
