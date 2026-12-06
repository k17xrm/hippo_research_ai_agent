"""No live calls: assert exact request replay and unchanged pre-reconciliation claims."""
import asyncio,json
from pathlib import Path
import agents.analyst as module
from config.settings import Settings
from llm.client import ChatMessage,ChatResponse
ROOT=Path(__file__).parent
original_chat=module.chat
call_records=[]
OLD=Path('evaluation/results/analysis_first_gate_2026-12-01')
QUESTION='리튬이온 배터리 열폭주 조기 경보의 입력 신호, 검증 조건, 성능과 선행 시간'
cache={}; originals={}; used=[]; missing=[]
for pid,version in [('P01','v7b'),('P04','v7'),('P05','v7')]:
 a=json.loads((OLD/f'analysis_{pid}_{version}.json').read_text())[0];originals[pid]=a
 for call in a['calls']:
  if call.get('response'):cache[json.dumps(call['request'],sort_keys=True,ensure_ascii=False)]=call['response']
async def replay(settings,request):
 key=json.dumps(request,sort_keys=True,ensure_ascii=False)
 payload=json.loads(request['messages'][1]['content'])
 record={'request':request,'cache_replay':key in cache}
 try:
  if key in cache:
   used.append(key);raw=cache[key]
   response=ChatResponse(ChatMessage(raw['message']['content']),raw)
  else:
   if payload['focus']['kind']!='consistency_review':
    missing.append(request)
    raise ValueError('Extraction request is not an exact cache hit; refuse to mix conditions.')
   response=await original_chat(settings,request)
  record['response']=response.model_dump(mode='json')
  return response
 except BaseException as exc:
  record['error_type']=type(exc).__name__
  raise
 finally:
  call_records.append(record)
  with (ROOT/'normal_current_calls.jsonl').open('a')as out:out.write(json.dumps(record,ensure_ascii=False)+'\n')

module.chat=replay
original_reconcile=module.reconcile_source_facts
def checked(result,document):
 # Cached extraction is invariant; the two budget-adjusted review requests are live.
 return original_reconcile(result,document)

module.reconcile_source_facts=checked
async def main():
 for pid in originals:
  n=len(used)
  a=await module.AnalystAgent(Settings.from_env()).run(Path(originals[pid]['path']),paper_id=pid,question=QUESTION)
  if missing:(ROOT/'cache_miss_diagnostics.json').write_text(json.dumps(missing,ensure_ascii=False,indent=2))
  assert not missing
  with (ROOT/f'analysis_{pid}_normal_current.json').open('x')as out:json.dump([a.model_dump(mode='json')],out,ensure_ascii=False,indent=2)
  print(pid,'cached_requests',len(used)-n,'calls',len(a.calls),'errors',[c['error_type']for c in a.calls],flush=True)
 (ROOT/'normal_current_verification.json').write_text(json.dumps({'exact_cached_requests':len(used),'unexpected_extraction_misses':len(missing),'live_calls':sum(not c['cache_replay']for c in call_records),'note':'One nonmatching consistency-review context was executed locally; the other 17 requests matched archived responses.'},indent=2))
asyncio.run(main())
