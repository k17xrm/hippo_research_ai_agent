"""No live calls: assert exact request replay and unchanged pre-reconciliation claims."""
import asyncio,json
from pathlib import Path
import agents.analyst as module
from config.settings import Settings
from llm.client import ChatMessage,ChatResponse
ROOT=Path(__file__).parent
OLD=Path('evaluation/results/analysis_first_gate_2026-12-01')
QUESTION='리튬이온 배터리 열폭주 조기 경보의 입력 신호, 검증 조건, 성능과 선행 시간'
cache={}; originals={}; used=[]; missing=[]
for pid,version in [('P01','v7b'),('P04','v7'),('P05','v7')]:
 a=json.loads((OLD/f'analysis_{pid}_{version}.json').read_text())[0];originals[pid]=a
 for call in a['calls']:
  if call.get('response'):cache[json.dumps(call['request'],sort_keys=True,ensure_ascii=False)]=call['response']
async def replay(settings,request):
 key=json.dumps(request,sort_keys=True,ensure_ascii=False)
 if key not in cache:
  missing.append(request)
  raise ValueError('No exact request in archived responses; refuse a live call.')
 used.append(key);raw=cache[key]
 return ChatResponse(ChatMessage(raw['message']['content']),raw)
module.chat=replay
original_reconcile=module.reconcile_source_facts
def checked(result,document):
 expected=originals[result.paper_id]['findings']
 observed=[(f.kind,f.claim,f.measurement.model_dump() if f.measurement else None)for f in result.findings]
 target=[(f['kind'],f['claim'],f['measurement'])for f in expected]
 if observed!=target:raise ValueError('The pre-reconciliation model findings changed.')
 return original_reconcile(result,document)
module.reconcile_source_facts=checked
async def main():
 for pid in originals:
  n=len(used)
  a=await module.AnalystAgent(Settings.from_env()).run(Path(originals[pid]['path']),paper_id=pid,question=QUESTION)
  if missing:(ROOT/'cache_miss_diagnostics.json').write_text(json.dumps(missing,ensure_ascii=False,indent=2))
  assert not missing
  with (ROOT/f'analysis_{pid}_normal_replay_r2.json').open('x')as out:json.dump([a.model_dump(mode='json')],out,ensure_ascii=False,indent=2)
  print(pid,'exact_requests',len(used)-n,'unchanged_model_findings',True,'source_reconciled',True)
 (ROOT/'normal_replay_verification.json').write_text(json.dumps({'exact_requests':len(used),'cache_misses':len(missing),'live_calls':0,'unchanged_pre_reconciliation_model_findings':True},indent=2))
asyncio.run(main())
