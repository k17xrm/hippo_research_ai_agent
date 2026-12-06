from copy import deepcopy

import pytest

from schemas.analysis import Finding, Measurement, PaperAnalysis
from tools.analysis_facts import read_source_tables, reconcile_source_facts
from tools.paper_reader import PaperDocument


def comparison(stage='Stage-II'):
    return Finding(id='comparison', kind='result',
        claim=f'{stage}: ROC-AUC (mean); Method A = 0.999; Method B = 0.888. Evaluation conditions: held out.',
        measurement=Measurement(value='0.999; 0.888', unit=None, conditions=[stage, 'mean', 'held out'], comparator='Method A; Method B'),
        evidence=[{'page': 1, 'quote': 'The comparison is reported in the table.'}], status='evidence_matched')


def table_text(label='TABLE IV'):
    return f'''{label}
Stage-II comparison on shared held-out experiments.
Model       ROC-AUC mean       ROC-AUC min
Method A       0.823              0.511
Method B       0.917              0.602
'''


def result(finding):
    return PaperAnalysis(paper_id='fixture', path='fixture.pdf', sha256='hash', status='partial', findings=[finding])


def test_mean_column_correction_uses_source_values_and_preserves_trace():
    text = table_text()
    doc = PaperDocument('hash', (text,), (text,))
    analysis = reconcile_source_facts(result(comparison()), doc)
    finding = analysis.findings[0]
    assert finding.measurement.value == '0.823; 0.917'
    assert '0.511' not in finding.claim
    assert finding.status == 'evidence_matched'
    correction = next(x for x in analysis.source_reconciliation if x['action'] == 'table_reconciled')
    assert correction['original']['measurement']['value'] == '0.999; 0.888'
    assert all(e.quote in ' '.join(text.split()) for e in finding.evidence)
    before = analysis.model_dump()
    assert reconcile_source_facts(analysis, doc).model_dump() == before


def test_stage_mismatch_is_not_corrected_from_another_stage():
    text = table_text()
    analysis = reconcile_source_facts(result(comparison('Stage-I')), PaperDocument('hash', (text,), (text,)))
    assert analysis.findings[0].measurement.value == '0.999; 0.888'
    assert analysis.findings[0].status == 'unverified'


def test_ambiguous_tables_do_not_choose_by_the_claimed_numeric_value():
    text = table_text('TABLE I') + '\n' + table_text('TABLE II').replace('0.823', '0.777')
    analysis = reconcile_source_facts(result(comparison()), PaperDocument('hash', (text,), (text,)))
    assert analysis.findings[0].status == 'unverified'
    assert not any(x['action'] == 'table_reconciled' for x in analysis.source_reconciliation)


def test_population_and_time_contexts_are_source_facts_without_unit_conversion():
    text = ('In this study, we recruited adult participants with a specified phenotype. '
            'During the first experiment, the warning was 12 seconds before event A. '
            'During another experiment, warning was 12 seconds before event B.')
    finding = Finding(id='timing', kind='result', claim='Early warning lead time: 12 s.',
                      measurement=Measurement(value='12', unit='s', conditions=[], comparator='event A'),
                      evidence=[{'page': 1, 'quote': text}], status='evidence_matched')
    analysis = reconcile_source_facts(result(finding), PaperDocument('hash', (text,), (text,)))
    assert any(f.kind == 'data' and 'adult participants' in f.claim for f in analysis.findings)
    contexts = [f.claim for f in analysis.findings if f.kind == 'result' and 'source-specific' in f.claim]
    assert contexts and 'event A' in contexts[0] and 'event B' in contexts[0]
    with pytest.raises(ValueError, match='hash mismatch'):
        reconcile_source_facts(result(finding), PaperDocument('different', (text,), (text,)))


def test_source_timing_can_be_recovered_when_model_omits_it():
    text = 'During the reported experiment, an early warning was issued 17 seconds in advance.'
    analysis = result(comparison())
    reconcile_source_facts(analysis, PaperDocument('hash', (text,), (text,)))
    assert any(f.kind == 'result' and f.measurement and f.measurement.value == '17' for f in analysis.findings)


def test_capacity_is_not_approved_as_sample_count():
    text = 'In this study, 23 Ah commercial LIBs with a specified cathode were used in the experiment.'
    wrong = Finding(id='data', kind='data', claim='23 commercial lithium-ion batteries were tested.',
                    evidence=[{'page': 1, 'quote': text}], status='evidence_matched')
    analysis = reconcile_source_facts(result(wrong), PaperDocument('hash', (text,), (text,), (text,)))
    assert analysis.findings[0].status == 'unverified'
    assert any(f.kind == 'data' and '23 Ah' in f.claim for f in analysis.findings[1:])
    # A coincident but explicitly reported sample count is retained.
    explicit = text + ' There were 23 commercial lithium-ion batteries in the sample.'
    analysis = reconcile_source_facts(result(wrong.model_copy(update={'status': 'evidence_matched', 'warnings': []})),
                                      PaperDocument('hash', (explicit,), (explicit,), (explicit,)))
    assert analysis.findings[0].status == 'evidence_matched'


def test_raw_text_view_keeps_capacity_and_discards_interleaved_record_fragment():
    broken = 'In this study, 19 commercial LIBs were used in the experiment.'
    raw = ('In this study, 19 Ah commercial LIBs were used in the experiment. '
           'The static battery was used to record voltage and the gas Figure 7. '
           'The static battery was used to record voltage and the gas concentration and temperature.')
    model = Finding(id='data', kind='data', claim=broken, evidence=[{'page': 1, 'quote': broken}], status='evidence_matched')
    analysis = reconcile_source_facts(result(model), PaperDocument('hash', (broken,), (broken,), (raw,)))
    source_claims = [f.claim for f in analysis.findings if f.id.startswith('fixture-source')]
    assert any('19 Ah' in claim for claim in source_claims)
    records = [claim for claim in source_claims if claim.startswith('Recorded observations')]
    assert len(records) == 1 and 'gas concentration and temperature' in records[0]
    assert analysis.findings[0].status == 'unverified'


def test_source_comparison_is_available_even_without_generated_model_names():
    text = table_text()
    analysis = reconcile_source_facts(PaperAnalysis(paper_id='fixture', path='fixture.pdf', sha256='hash', status='partial'),
                                      PaperDocument('hash', (text,), (text,)))
    reports = [f for f in analysis.findings if f.kind == 'result' and f.claim.startswith('TABLE IV')]
    assert len(reports) == 1 and reports[0].measurement.value == '0.823; 0.917'
