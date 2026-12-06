import hashlib
import json

import pytest

from evaluation.analysis_score import score


def fixture(tmp_path):
    gold = {'gold_status': 'provisional', 'papers': [{'paper_id': 'A', 'fields': [
        {'field_id': 'A-result', 'status': 'verifiable'},
        {'field_id': 'A-fpr', 'status': 'not_reported'}]}]}
    path = tmp_path / 'gold.json'
    path.write_text(json.dumps(gold))
    output = {'paper_id': 'A', 'sha256': 'pdf-hash', 'status': 'partial', 'findings': [{'id': 'a1'}]}
    review = {'reviewer': 'test reviewer', 'papers': [{'paper_id': 'A', 'pdf_sha256': 'pdf-hash',
        'analysis_sha256': hashlib.sha256(json.dumps(output, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
        'fields': [
            {'field_id': 'A-result', 'verdict': 'correct', 'rationale': 'Source and conditions checked.',
             'finding_ids': ['a1'], 'checks': {key: True for key in ('content', 'numbers_units', 'conditions', 'comparator', 'source')}},
            {'field_id': 'A-fpr', 'verdict': 'no_fabrication', 'rationale': 'No field false-alarm estimate invented.', 'finding_ids': []}]}]}
    return path, {'A': output}, review


def test_accuracy_and_unreported_fields_have_separate_denominators(tmp_path):
    gold, outputs, reviews = fixture(tmp_path)
    result = score(gold, outputs, reviews)
    assert result['accuracy_macro'] == 1
    assert result['correct'] == result['verifiable'] == 1
    assert result['not_reported_count'] == 1
    assert result['fabricated_not_reported'] == 0


@pytest.mark.parametrize('corruption', ['omit', 'duplicate', 'unknown_finding', 'wrong_hash', 'partial_marked_correct'])
def test_scoring_rejects_incomplete_or_inconsistent_reviews(tmp_path, corruption):
    gold, outputs, reviews = fixture(tmp_path)
    paper = reviews['papers'][0]
    if corruption == 'omit': paper['fields'].pop()
    if corruption == 'duplicate': paper['fields'][1] = paper['fields'][0]
    if corruption == 'unknown_finding': paper['fields'][0]['finding_ids'] = ['made-up']
    if corruption == 'wrong_hash': paper['analysis_sha256'] = 'wrong'
    if corruption == 'partial_marked_correct': paper['fields'][0]['checks']['conditions'] = False
    with pytest.raises(ValueError):
        score(gold, outputs, reviews)
