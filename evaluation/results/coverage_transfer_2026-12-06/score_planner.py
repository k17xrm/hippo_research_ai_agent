"""Aggregate explicit reviewer decisions for every frozen Planner case."""
import json
from pathlib import Path
from statistics import mean
from evaluation.gold import load_gold_cases

root = Path(__file__).parent
known = {c.case_id: len(c.required_research_domains) for c in load_gold_cases()}
novel = {c['id']: len(c['axes']) for c in json.loads((root/'new_planner_gold.json').read_text())}
runs = {(r['id'],r['variant']):r for line in (root/'planner_runs.jsonl').read_text().splitlines() if (r:=json.loads(line))}
reviews = json.loads((root/'planner_reviews.json').read_text())
if set(runs) != {(r['id'],r['variant']) for r in reviews} or len(runs) != len(reviews):
    raise ValueError('Each run needs one review.')
groups = {}
for review in reviews:
    run = runs[review['id'],review['variant']]
    axes = review['axes']
    tasks = review['tasks']
    plan_ids = {t['id'] for t in (run['plan'] or {}).get('tasks',[])}
    if len(axes) != (novel if run['split']=='new_topics' else known)[run['id']]:
        raise ValueError(f'All frozen axes must be reviewed: {run["id"]}')
    if set(tasks) != plan_ids or any(axis and not set(axis.split(', ')) <= plan_ids for axis in axes):
        raise ValueError(f'Unexpected task references: {run["id"]}')
    if not run['queries'] and any(tasks.values()):
        raise ValueError('An executable task requires an actual query.')
    coverage = sum(bool(a) for a in axes)/len(axes)
    executable = sum(tasks.values())/len(tasks) if tasks else 0
    groups.setdefault((run['split'],run['variant']),[]).append(
        {**review,'coverage':coverage,'executability':executable})
result = []
for (split,variant),items in groups.items():
    coverage = mean(row['coverage'] for row in items)
    executable = mean(row['executability'] for row in items)
    result.append(dict(split=split,variant=variant,n=len(items),
                       coverage=coverage,executability=executable,
                       gate_met=coverage>=.9 and executable>=.9,cases=items))
(root/'planner_scores.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print([(r['split'],r['variant'],r['n'],r['coverage'],r['executability']) for r in result])
