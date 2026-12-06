"""New task-level ranking calls over fixed, previously inspected candidates."""
import asyncio,json
from pathlib import Path
from agents.search import SearchAgent
from config.settings import Settings
from evaluation.battery_search import FixedCorpus,read_jsonl
from llm.search_ranking import OllamaEvidenceRanker
from llm.search_relevance import RelevanceAssessment,with_review
from schemas.relevance import PaperRelevance
from schemas.research import ResearchPlan

ROOT=Path('evaluation/results/search_joint_gate_2026-12-01');DATA=Path('evaluation/data/battery_precision_v2')
async def main():
 settings=Settings.from_env()
 plan=ResearchPlan.model_validate_json((DATA/'inputs/search_plan.json').read_text())
 queries=next(r for r in read_jsonl(Path('evaluation/results/battery_planner_search_pilot_2026-11-25/search_queries.jsonl'))if r['label']=='fixed')
 by_task={t['task_id']:t['queries']for t in queries['query_plan']['tasks']}
 records={r['task_id']:r for r in read_jsonl(Path('evaluation/results/search_precision_v2_2026-12-01/deployed_after.jsonl'))}
 class Cached:
  async def assess(self,question,task,papers,filters):
   reference={p['source_id']:p for p in records[task.id]['search']['papers']}
   result=[]
   for p in papers:
    prior=reference[p.source_id]
    assert prior['title']==p.title and prior['abstract']==p.abstract
    result.append(with_review(p,PaperRelevance.model_validate(next(r for r in prior['relevance']if r['task_id']==task.id))))
   return RelevanceAssessment(papers=result)
 with(ROOT/'ranked_v7.jsonl').open('x')as out:
  for task in plan.tasks:
   provider=FixedCorpus(DATA)
   result=await SearchAgent([provider],relevance_assessor=Cached(),ranker=OllamaEvidenceRanker(settings),candidate_limit=settings.search_candidate_limit).run(task,queries=by_task[task.id],research_query=plan.original_query)
   for call in result.ranking_calls:
    call['cache_replay'] = True
    call['original_run'] = 'ranked_v5.jsonl'
   row={'task_id':task.id,'candidates_by_query':provider.matches,'search':result.model_dump(mode='json')}
   out.write(json.dumps(row,ensure_ascii=False)+'\n');out.flush()
   print(task.id,[p.source_id for p in result.papers[:10]],result.ranking_errors,flush=True)
# Replay exact prior inference requests: only deterministic source selection changed.
from unittest.mock import patch
from ollama import ChatResponse
cache = {}
for row in read_jsonl(ROOT/'ranked_v5.jsonl'):
 for call in row['search']['ranking_calls']:
  assert not call['error_type'] and call['response']
  cache[json.dumps(call['request'],sort_keys=True,ensure_ascii=False)] = call['response']
async def replay(self, **request):
 key = json.dumps(request,sort_keys=True,ensure_ascii=False)
 if key not in cache: raise ValueError('No exact inference request in cache; refuse to fabricate output.')
 return ChatResponse.model_validate(cache[key])
with patch('ollama.AsyncClient.chat', replay):
 asyncio.run(main())
