"""Run and score the frozen Critic development pilot."""
import argparse
import asyncio
import json
from pathlib import Path

from agents.critic import CriticAgent
from config.settings import Settings
from schemas.critic import CriticCase, CriticResult

ROOT = Path(__file__).parent / 'data' / 'battery_pilot_v1'

def score(results: list[CriticResult], gold: dict, cases: list[CriticCase] | None = None) -> dict:
    reference = {c['case_id']: c for c in gold['cases']}
    if set(reference) != {r.case_id for r in results} or len(results) != len(reference):
        raise ValueError('All cases must be present exactly once.')
    if cases is not None:
        supplied = {case.case_id: case for case in cases}
        if set(supplied) != set(reference):
            raise ValueError('Evaluation cases do not match the reference IDs.')
        for result in results:
            case = supplied[result.case_id]
            if len(result.verdicts) != len(case.claims) or {v.claim_id for v in result.verdicts} != {c.claim_id for c in case.claims}:
                raise ValueError('Each input claim needs exactly one verdict.')
            if set(result.source_hashes) != set(case.paper_ids):
                raise ValueError('Source PDF identifiers do not match the case.')
    tp = fp = action_correct = 0
    rows = []
    for result in results:
        known = {(e['claim_id'], e['error_type']): e for e in reference[result.case_id]['errors']}
        matched = set()
        for verdict in result.verdicts:
            if verdict.error_type in (None, 'none'):
                continue
            key = (verdict.claim_id, verdict.error_type)
            correct = key in known and key not in matched
            if correct:
                tp += 1
                matched.add(key)
                action_correct += verdict.action in known[key]['allowed_actions']
            else:
                fp += 1
            rows.append({'case_id': result.case_id, 'claim_id': verdict.claim_id,
                         'predicted_error_type': verdict.error_type, 'action': verdict.action,
                         'true_positive': correct, 'action_correct': correct and verdict.action in known[key]['allowed_actions']})
        for key in known.keys() - matched:
            rows.append({'case_id': result.case_id, 'claim_id': key[0],
                         'reference_error_type': key[1], 'found': False})
    precision = tp/(tp+fp) if tp+fp else None
    recall = tp/sum(len(c['errors']) for c in reference.values()) if any(c['errors'] for c in reference.values()) else None
    action_accuracy = action_correct/tp if tp else None
    return {'status': 'provisional', 'gold_status': gold['gold_status'], 'true_positives': tp,
            'false_positives': fp, 'reference_errors': sum(len(c['errors']) for c in reference.values()),
            'correct_actions': action_correct, 'precision': precision, 'recall': recall,
            'action_accuracy': action_accuracy,
            'thresholds': {'precision': .8, 'recall': .9, 'action_accuracy': .85},
            'threshold_met': all(x is not None and x >= t for x,t in [(precision,.8),(recall,.9),(action_accuracy,.85)]),
            'rows': rows}

async def run(output_dir: Path, settings: Settings) -> list[CriticResult]:
    cases = [CriticCase.model_validate(c) for c in json.loads((ROOT/'inputs/critic_cases.json').read_text())['cases']]
    agent = CriticAgent(settings)
    output_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for case in cases:
        result = await agent.run(case, {pid: ROOT/'inputs/full_text'/f'{pid}.pdf' for pid in case.paper_ids})
        (output_dir/f'{case.case_id}.json').write_text(result.model_dump_json(indent=2)+'\n')
        results.append(result)
        print(case.case_id, [(v.claim_id,v.error_type,v.action) for v in result.verdicts], flush=True)
    return results

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--score-only', action='store_true')
    args = parser.parse_args()
    results = ([CriticResult.model_validate_json((args.output_dir/f'C{i:02}.json').read_text()) for i in range(1,9)]
               if args.score_only else asyncio.run(run(args.output_dir, Settings.from_env())))
    cases = [CriticCase.model_validate(c) for c in json.loads((ROOT/'inputs/critic_cases.json').read_text())['cases']]
    summary = score(results, json.loads((ROOT/'critic_gold.json').read_text()), cases)
    (args.output_dir/'score.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    print({k:summary[k] for k in ('precision','recall','action_accuracy','threshold_met')})

if __name__ == '__main__':
    main()
