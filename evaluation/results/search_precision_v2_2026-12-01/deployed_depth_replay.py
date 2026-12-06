"""Replay fixed per-paper verdicts through normal SearchAgent at its configured candidate depth."""
import asyncio,json
from pathlib import Path
from agents.search import SearchAgent
from config.settings import Settings
from evaluation.battery_search import FixedCorpus,read_jsonl
from llm.search_relevance import RelevanceAssessment,with_review
from schemas.relevance import PaperRelevance
from schemas.research import ResearchPlan

ROOT=Path('evaluation/results/search_precision_v2_2026-12-01');DATA=Path('evaluation/data/battery_precision_v2')
async def main():
 settings=Settings.from_env()
 plan=ResearchPlan.model_validate_json((DATA/'inputs/search_plan.json').read_text())
 query=next(r for r in read_jsonl(Path('evaluation/results/battery_planner_search_pilot_2026-11-25/search_queries.jsonl'))if r['label']=='fixed')
 queries={t['task_id']:t['queries']for t in query['query_plan']['tasks']}
 for condition,file in [('before','before.jsonl'),('after','after_final.jsonl')]:
  records={r['task_id']:r for r in read_jsonl(ROOT/file)}
  class Cached:
   async def assess(self,question,task,papers,filters):
    previous={p['source_id']:p for p in records[task.id]['search']['papers']}
    checked=[]
    for p in papers:
     prior=previous[p.source_id]
     assert prior['title']==p.title and prior['abstract']==p.abstract
     checked.append(with_review(p,PaperRelevance.model_validate(next(r for r in prior['relevance']if r['task_id']==task.id))))
    return RelevanceAssessment(papers=checked)
  with(ROOT/f'deployed_{condition}.jsonl').open('x')as output:
   for task in plan.tasks:
    provider=FixedCorpus(DATA)
    result=await SearchAgent([provider],relevance_assessor=Cached(),candidate_limit=settings.search_candidate_limit).run(task,queries=queries[task.id],research_query=plan.original_query)
    row={'task_id':task.id,'candidates_by_query':provider.matches,'search':result.model_dump(mode='json'),'replayed_verdict_source':file,'candidate_limit':settings.search_candidate_limit}
    output.write(json.dumps(row,ensure_ascii=False)+'\n')
asyncio.run(main())
