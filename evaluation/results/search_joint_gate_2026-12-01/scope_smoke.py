import asyncio,json
from pathlib import Path
from ollama import AsyncClient
from config.settings import Settings
ROOT=Path('evaluation/results/search_joint_gate_2026-12-01')
async def main():
 settings=Settings.from_env();client=AsyncClient(host=settings.ollama_host,timeout=180)
 row=json.loads((ROOT/'ranked_v4.jsonl').read_text().splitlines()[1])
 titles=['Early Detection of Li-Ion Battery','Ru-Ag Dual','Early warning of thermal runaway based','Infrared vision-based']
 with(ROOT/'scope_smoke.jsonl').open('x')as out:
  for call in row['search']['ranking_calls']:
   request=call['request'];payload=json.loads(request['messages'][1]['content'])
   title=payload['candidates'][0]['title']
   if not any(title.startswith(t)for t in titles):continue
   payload['current_task']={'objective':payload['current_task']['objective']}
   request['messages'][0]['content']=Path('prompts/search_ranking.md').read_text()
   request['messages'][1]['content']=json.dumps(payload,ensure_ascii=False)
   response=await client.chat(**request)
   out.write(json.dumps({'title':title,'request':request,'response':response.model_dump(mode='json')},ensure_ascii=False)+'\n');out.flush()
   print(title,json.loads(response.message.content)['judgments'],flush=True)
asyncio.run(main())
