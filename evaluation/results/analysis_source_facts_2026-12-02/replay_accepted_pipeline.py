"""Validate the final normal agent with the exact 18 archived requests; no live calls."""
import asyncio,json
from pathlib import Path
import agents.analyst as module
from config.settings import Settings
from llm.client import ChatMessage,ChatResponse
ROOT=Path(__file__).parent
cache={}
for line in (ROOT/'normal_current_calls.jsonl').read_text().splitlines():
 c=json.loads(line)
 if c.get('response'):cache[json.dumps(c['request'],sort_keys=True,ensure_ascii=False)]=c['response']
used=[];missing=[]
async def replay(settings,request):
 key=json.dumps(request,sort_keys=True,ensure_ascii=False)
 if key not in cache:
  missing.append(request);raise ValueError('No exact saved response for this final request.')
 used.append(key);raw=cache[key];return ChatResponse(ChatMessage(raw['message']['content']),raw)
module.chat=replay
async def main():
 for pid in ('P01','P04','P05'):
  a=await module.AnalystAgent(Settings.from_env()).run(Path(f'evaluation/data/battery_pilot_v1/inputs/full_text/{pid}.pdf'),paper_id=pid,
    question='리튬이온 배터리 열폭주 조기 경보의 입력 신호, 검증 조건, 성능과 선행 시간')
  assert not missing
  assert len(a.calls)==6 and not any(c['error_type'] for c in a.calls)
  with (ROOT/f'analysis_{pid}_accepted.json').open('x')as out:json.dump([a.model_dump(mode='json')],out,ensure_ascii=False,indent=2)
  print(pid,len(a.findings),'source_facts',sum(c['action']=='source_fact'for c in a.source_reconciliation),'verified normal pipeline')
 assert len(used)==18
 (ROOT/'accepted_pipeline_verification.json').write_text(json.dumps({'exact_request_replays':18,'cache_misses':0,'live_calls_in_final_replay':0,
  'preceding_validation':json.loads((ROOT/'normal_current_verification.json').read_text())},indent=2))
asyncio.run(main())
