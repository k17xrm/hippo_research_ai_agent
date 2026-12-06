"""Replay saved candidates and judgments through the production ranking function."""
import argparse
import json
from pathlib import Path
from agents.search import rank_papers
from schemas.paper import Paper

parser=argparse.ArgumentParser()
parser.add_argument('source',type=Path)
parser.add_argument('output',type=Path)
args=parser.parse_args()
with args.output.open('x') as output:
    for line in args.source.read_text().splitlines():
        row=json.loads(line)
        before=[Paper.model_validate(p)for p in row['search']['papers']]
        after=rank_papers(before,queries=row['search']['queries'])
        assert {p.source_id:p.model_dump() for p in before}=={p.source_id:p.model_dump() for p in after}
        row['search']['papers']=[p.model_dump(mode='json')for p in after]
        row['ranking']={'method':'label_then_title_weighted_BM25','title_weight':3,'k1':1.5,'b':.75,'additional_llm_calls':0}
        output.write(json.dumps(row,ensure_ascii=False)+'\n')
