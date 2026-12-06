"""Frozen expanded-corpus baseline; reuse unchanged old paper/task reviews by exact input."""
import asyncio
import json
from pathlib import Path
from collections import Counter

from agents.search import SearchAgent
from config.settings import Settings
from evaluation.battery_search import FixedCorpus, read_jsonl
from llm.search_relevance import OllamaRelevanceAssessor, RelevanceAssessment, with_review
from schemas.relevance import PaperRelevance
from schemas.research import ResearchPlan

ROOT = Path('evaluation/results/search_precision_v2_2026-12-01')
DATA = Path('evaluation/data/battery_precision_v2')
OLD = Path('evaluation/results/search_first_gate_2026-12-01/after.jsonl')

async def main():
    settings = Settings.from_env()
    plan = ResearchPlan.model_validate_json((DATA/'inputs/search_plan.json').read_text())
    query_row = next(r for r in read_jsonl(Path('evaluation/results/battery_planner_search_pilot_2026-11-25/search_queries.jsonl')) if r['label']=='fixed')
    queries = {r['task_id']:r['queries'] for r in query_row['query_plan']['tasks']}
    old = {r['task_id']:r['search']['papers'] for r in read_jsonl(OLD)}
    class Assessor:
        def __init__(self):
            self.live=OllamaRelevanceAssessor(settings)
            self.reused=[]
        async def assess(self, question, task, papers, filters):
            cached={p['source_id']:p for p in old[task.id]}
            reused=[]; pending=[]
            for p in papers:
                previous=cached.get(p.source_id)
                if previous and previous['title']==p.title and previous['abstract']==p.abstract:
                    review=next(r for r in previous['relevance'] if r['task_id']==task.id)
                    reused.append(with_review(p,PaperRelevance.model_validate(review)))
                    self.reused.append(p.source_id)
                else:pending.append(p)
            fresh=await self.live.assess(question,task,pending,filters)
            return RelevanceAssessment(papers=[*reused,*fresh.papers],calls=fresh.calls,errors=fresh.errors)
    with (ROOT/'before.jsonl').open('x') as file:
        for task in plan.tasks:
            provider=FixedCorpus(DATA);assessor=Assessor()
            result=await SearchAgent([provider],relevance_assessor=assessor).run(task,limit_per_source=28,queries=queries[task.id],research_query=plan.original_query)
            row={'task_id':task.id,'candidates_by_query':provider.matches,'search':result.model_dump(mode='json'),
                 'reused_review_ids':assessor.reused,'reused_review_source':str(OLD)}
            file.write(json.dumps(row,ensure_ascii=False)+'\n');file.flush()
            print(task.id,Counter(p.relevance_label.value for p in result.papers),'reused',len(assessor.reused),flush=True)

asyncio.run(main())
