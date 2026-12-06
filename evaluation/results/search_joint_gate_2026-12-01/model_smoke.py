import asyncio,json
from pathlib import Path
from ollama import AsyncClient
ROOT=Path('evaluation/results/search_joint_gate_2026-12-01')
async def main():
 client=AsyncClient(host='http://127.0.0.1:11434',timeout=180)
 rows=[json.loads(l)for l in (ROOT/'scope_smoke.jsonl').read_text().splitlines()][:2]
 with(ROOT/'model_smoke.jsonl').open('x')as out:
  for model,think in [('qwen3:8b',True),('qwen3-vl:4b-instruct',False)]:
   for row in rows:
    request=json.loads(json.dumps(row['request']));request['model']=model;request['think']=think
    request['options']['num_predict']=2000
    request['messages'][0]['content']=Path('prompts/search_ranking.md').read_text()+'\nEvaluate the stated contribution, respecting alternatives. Keep reasoning brief.'
    try:
     response=await client.chat(**request)
     record={'title':row['title'],'model':model,'think':think,'request':request,'response':response.model_dump(mode='json')}
     print(model,row['title'],response.message.content,flush=True)
    except Exception as e:
     record={'title':row['title'],'model':model,'think':think,'error':str(e)};print(model,str(e),flush=True)
    out.write(json.dumps(record,ensure_ascii=False)+'\n');out.flush()
asyncio.run(main())
