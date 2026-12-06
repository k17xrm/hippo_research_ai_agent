"""Revalidate recorded model verdicts against the same source spans; no model calls."""
import argparse,json
from pathlib import Path
from agents.search import rank_papers
from llm.relevance_grounding import grounded_review
from llm.search_relevance import with_review,normalized
from schemas.paper import Paper
from schemas.relevance import RelevanceDecision,GroundingResponse,RelevanceLabel
from schemas.research import ResearchTask

parser=argparse.ArgumentParser()
parser.add_argument('source',type=Path)
parser.add_argument('output',type=Path)
parser.add_argument('--lexical',action='store_true')
args=parser.parse_args()
old={r['task_id']:r for r in map(json.loads,Path('evaluation/results/search_first_gate_2026-12-01/after.jsonl').read_text().splitlines())}
plan=json.loads(Path('evaluation/data/battery_precision_v2/inputs/search_plan.json').read_text())
tasks={t['id']:ResearchTask.model_validate(t)for t in plan['tasks']}
with args.output.open('x')as out:
 for row in map(json.loads,args.source.read_text().splitlines()):
  task=tasks[row['task_id']]
  papers=[Paper.model_validate(p)for p in row['search']['papers']]
  by_title={p.title[:250]:p for p in papers}
  updated={p.source_id:p for p in papers}
  changes=[]
  calls=old[task.id]['search']['relevance_calls']+row['search']['relevance_calls']
  for call in calls:
   if not call['stage'].startswith('grounding') or call.get('response') is None:continue
   payload=json.loads(call['request']['messages'][1]['content'])
   try:response=GroundingResponse.model_validate_json(call['response']['message']['content'])
   except ValueError:continue
   decisions={d['candidate_id']:RelevanceDecision.model_validate(d)for d in payload['proposed_decisions']}
   candidates={c['candidate_id']:c for c in payload['candidates']}
   for verdict in response.reviews:
    candidate=candidates[verdict.candidate_id];paper=by_title.get(candidate['title'])
    if paper is None:continue
    source=' '.join(o['text']for o in candidate['evidence_options']if o['id'].startswith('a'))
    if normalized(source)!=normalized(paper.abstract[:1800]):continue
    try:review=grounded_review(task,candidate,decisions[verdict.candidate_id],verdict,call['request']['model'])
    except (ValueError,TypeError):continue
    if call['stage']=='grounding_fragment_retry' and review.label is RelevanceLabel.UNASSESSED:continue
    previous=updated[paper.source_id].relevance_label
    updated[paper.source_id]=with_review(paper,review)
    if previous!=review.label:changes.append({'paper_id':paper.source_id,'before':previous.value,'after':review.label.value})
  result=list(updated.values())
  if args.lexical:result=rank_papers(result,queries=row['search']['queries'])
  else:
   priority={'direct':3,'background':2,'unassessed':1,'excluded':0}
   result.sort(key=lambda p:(priority[p.relevance_label.value],p.year or 0,p.citation_count or 0),reverse=True)
  row['search']['papers']=[p.model_dump(mode='json')for p in result]
  row['grounding_code_recheck']={'changes':changes,'additional_model_calls':0,'ranking':'lexical'if args.lexical else'legacy'}
  out.write(json.dumps(row,ensure_ascii=False)+'\n')
