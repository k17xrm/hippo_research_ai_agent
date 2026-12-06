"""Score complete, source-reviewed Analysis fields; never infer semantic correctness.

The agent does not import this evaluator or receive its gold/reference fields.
"""
import argparse
import hashlib
import json
from pathlib import Path


CHECKS = ('content', 'numbers_units', 'conditions', 'comparator', 'source')
VERDICTS = {'correct', 'partial', 'incorrect', 'missing', 'no_fabrication', 'fabrication'}


def score(gold_path: Path, outputs: dict[str, dict], review: dict) -> dict:
    gold = json.loads(gold_path.read_text())
    if not review.get('reviewer'):
        raise ValueError('A named reviewer is required.')
    expected_papers = {p['paper_id'] for p in gold['papers']}
    reviewed = review['papers']
    if len(reviewed) != len(expected_papers) or {p['paper_id'] for p in reviewed} != expected_papers:
        raise ValueError('Review every reference paper exactly once.')
    if set(outputs) != expected_papers:
        raise ValueError('Include every reference paper, including unavailable analyses.')
    rows = []
    for paper in gold['papers']:
        pid = paper['paper_id']
        output = outputs[pid]
        reference = next(p for p in reviewed if p['paper_id'] == pid)
        if output['paper_id'] != pid or reference['analysis_sha256'] != hashlib.sha256(
                json.dumps(output, sort_keys=True, ensure_ascii=False).encode()).hexdigest():
            raise ValueError('Review does not match the supplied analysis output.')
        if reference['pdf_sha256'] != output['sha256']:
            raise ValueError('Review source hash mismatch.')
        fields = reference['fields']
        if len(fields) != len(paper['fields']) or {f['field_id'] for f in fields} != {f['field_id'] for f in paper['fields']}:
            raise ValueError('Review every reference field exactly once.')
        findings = {f['id'] for f in output['findings']}
        correct = count = fabricated = absent = 0
        for field in paper['fields']:
            judgment = next(f for f in fields if f['field_id'] == field['field_id'])
            verdict = judgment['verdict']
            if verdict not in VERDICTS or not judgment.get('rationale'):
                raise ValueError('Each field requires a verdict and a rationale.')
            if not set(judgment['finding_ids']) <= findings:
                raise ValueError('Review cites an unknown finding ID.')
            if field['status'] == 'not_reported':
                if verdict not in {'no_fabrication', 'fabrication'}:
                    raise ValueError('Unreported fields need a separate fabrication verdict.')
                absent += 1
                fabricated += verdict == 'fabrication'
                continue
            if verdict in {'no_fabrication', 'fabrication'}:
                raise ValueError('Verifiable fields need a correctness verdict.')
            checks = judgment['checks']
            if set(checks) != set(CHECKS) or any(value is not True and value is not False and value is not None for value in checks.values()):
                raise ValueError('Record every source/content/number/condition/comparator check.')
            complete = checks['content'] is True and checks['source'] is True and not any(value is False for value in checks.values())
            if (verdict == 'correct') != complete:
                raise ValueError('Only fully supported fields can count as correct.')
            if verdict == 'correct' and not judgment['finding_ids']:
                raise ValueError('A correct field must cite actual analysis findings.')
            count += 1
            correct += verdict == 'correct'
        rows.append({'paper_id': pid, 'correct': correct, 'verifiable': count,
                     'accuracy': correct / count if count else None,
                     'fabricated_not_reported': fabricated, 'not_reported_count': absent,
                     'analysis_status': output['status']})
    values = [row['accuracy'] for row in rows if row['accuracy'] is not None]
    mean = sum(values) / len(values) if values else None
    return {'status': 'provisional', 'reviewer': review['reviewer'], 'gold_status': gold['gold_status'],
            'threshold': 0.9, 'accuracy_macro': mean, 'threshold_met': mean >= .9 if mean is not None else None,
            'correct': sum(r['correct'] for r in rows), 'verifiable': sum(r['verifiable'] for r in rows),
            'fabricated_not_reported': sum(r['fabricated_not_reported'] for r in rows),
            'not_reported_count': sum(r['not_reported_count'] for r in rows), 'papers': rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--gold', type=Path, required=True)
    parser.add_argument('--reviews', type=Path, required=True)
    parser.add_argument('--analyses', type=Path, nargs='+', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    outputs = {}
    for path in args.analyses:
        for result in json.loads(path.read_text()):
            if result['paper_id'] in outputs:
                raise ValueError('Duplicate paper output.')
            outputs[result['paper_id']] = result
    result = score(args.gold, outputs, json.loads(args.reviews.read_text()))
    with args.output.open('x') as target:
        json.dump(result, target, ensure_ascii=False, indent=2)
        target.write('\n')


if __name__ == '__main__':
    main()
