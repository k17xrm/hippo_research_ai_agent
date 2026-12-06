import json
from pathlib import Path
from schemas.analysis import PaperAnalysis
from tools.paper_reader import read_pdf
from tools.analysis_facts import reconcile_source_facts
ROOT=Path(__file__).parent
OLD=Path('evaluation/results/analysis_first_gate_2026-12-01')
for variant in ('v7','v8'):
 for pid in ('P01','P04','P05'):
  version='v7b' if variant=='v7' and pid=='P01' else variant
  source=OLD/f'analysis_{pid}_{version}.json'
  analysis=PaperAnalysis.model_validate(json.loads(source.read_text())[0])
  analysis=reconcile_source_facts(analysis,read_pdf(Path(analysis.path)))
  with (ROOT/f'analysis_{pid}_{variant}_reconciled_checked.json').open('x')as out:
   json.dump([analysis.model_dump(mode='json')],out,ensure_ascii=False,indent=2)
  print(pid,variant,'findings',len(analysis.findings),'source_actions',len(analysis.source_reconciliation))
