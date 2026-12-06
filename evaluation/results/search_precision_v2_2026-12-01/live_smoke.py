"""Fresh model checks through SearchAgent for the changed evidence-validation paths."""
import asyncio,json
from pathlib import Path
from agents.search import SearchAgent
from config.settings import Settings
from evaluation.battery_search import FixedCorpus,read_jsonl
from llm.search_relevance import OllamaRelevanceAssessor
from schemas.research import ResearchPlan

DATA=Path('evaluation/data/battery_precision_v2')
async def main():
 settings=Settings.from_env()
 plan=ResearchPlan.model_validate_json((DATA/'inputs/search_plan.json').read_text())
 tasks={t.id:t for t in plan.tasks}
 query_row=next(r for r in read_jsonl(Path('evaluation/results/battery_planner_search_pilot_2026-11-25/search_queries.jsonl'))if r['label']=='fixed')
 queries={t['task_id']:t['queries']for t in query_row['query_plan']['tasks']}
 with Path('evaluation/results/search_precision_v2_2026-12-01/live_smoke.jsonl').open('x')as out:
  for axis,paper_id in [('thermal_imaging','P27'),('thermal_imaging','P28'),('multimodal_fusion','P23'),('sensor_timeseries','P24')]:
   provider=FixedCorpus(DATA);provider.rows=[r for r in provider.rows if r['paper_id']==paper_id]
   agent=SearchAgent([provider],relevance_assessor=OllamaRelevanceAssessor(settings))
   result=await agent.run(tasks[axis],limit_per_source=1,queries=queries[axis],research_query=plan.original_query)
   row={'task_id':axis,'paper_id':paper_id,'search':result.model_dump(mode='json')}
   out.write(json.dumps(row,ensure_ascii=False)+'\n');out.flush()
   print(axis,paper_id,[p.relevance_label.value for p in result.papers],flush=True)
asyncio.run(main())
