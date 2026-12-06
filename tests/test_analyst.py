"""Regression checks for Analysis input and evidence validation."""

import json
from unittest.mock import AsyncMock

from ollama import ChatResponse

from agents.analyst import AnalystAgent, page_groups
from config.settings import Settings
from tools.paper_reader import PaperDocument


async def test_analyst_checks_page_value_and_unit(monkeypatch, tmp_path):
    page = "The warning preceded the voltage change by 25 s during the closed-vent test."
    monkeypatch.setattr("agents.analyst.read_pdf", lambda _: PaperDocument("test-hash", (page,)))
    draft = {
        "kind": "result", "claim": "Warning preceded the voltage change by 25 s.",
        "measurement": {"value": "25", "unit": "s", "conditions": ["closed vent"],
                        "comparator": "voltage change"},
        "evidence": [{"page": 1, "quote": page}],
    }
    wrong = {
        **draft, "claim": "Warning preceded the voltage change by 250 minutes.",
        "measurement": {**draft["measurement"], "value": "250", "unit": "minutes"},
        "evidence": [{"page": 2, "quote": page}],
    }
    async def chat(self, **request):
        from llm.analysis_evidence import SLOTS
        payload = json.loads(request['messages'][1]['content'])
        kind = payload['focus']['kind']
        if kind == 'consistency_review':
            return ChatResponse(message={'role': 'assistant', 'content': json.dumps(payload['draft'])})
        if kind == 'result':
            reply = {'comparisons': [], 'other_results': [], 'timings': [
                {'metric': 'Lead time', 'value': value, 'unit': unit,
                 'setup': 'closed vent', 'reference_event': 'voltage change',
                 'warning_definition': None, 'threshold': None, 'detected_count': None,
                 'prediction_horizon': None, 'source_ids': ['p1-b0']}
                for value, unit in [('25', 's'), ('250', 'minutes')]
            ]}
        else:
            reply = {slot: {'text': None, 'source_ids': []} for slot in SLOTS[kind]}
        return ChatResponse(message={'role': 'assistant', 'content': json.dumps(reply)})
    monkeypatch.setattr('ollama.AsyncClient.chat', chat)

    result = await AnalystAgent(Settings()).run(tmp_path / "P04.pdf", task_ids=["warning"])

    assert result.status == "partial"
    assert result.pages_read == [1]
    assert result.task_ids == ["warning"]
    assert result.findings[0].status == "evidence_matched"
    assert result.findings[1].status == "unverified"
    assert len(result.findings[1].warnings) == 2
    # Model-supplied page numbers are gone; page mismatch remains checked on
    # externally supplied/legacy findings by the unchanged evidence validator.
    from agents.analyst import evidence_warnings
    from schemas.analysis import FindingDraft
    assert len(evidence_warnings(FindingDraft.model_validate(wrong), [{'page': 1, 'text': page}])) == 3
    assert result.findings[1].evidence[0].page == 1
    assert result.calls[0]["response"]["message"]["content"]


async def test_analyst_records_unavailable_pdf_without_calling_model(monkeypatch, tmp_path):
    chat = AsyncMock()
    monkeypatch.setattr("ollama.AsyncClient.chat", chat)
    result = await AnalystAgent(Settings()).run(tmp_path / "missing.pdf")
    assert result.status == "unavailable"
    assert result.warnings
    chat.assert_not_called()


def test_references_are_excluded_without_losing_page_numbers_or_appendix():
    pages = ("Main result.\nReferences\nPaper by another author.",
             "More citations.", "Appendix A\nAdditional primary results.")
    group, = page_groups(pages)
    assert group == [{"page": 1, "text": "Main result."},
                     {"page": 3, "text": "Appendix A\nAdditional primary results."}]


def test_spaced_reference_heading_excludes_citations_but_keeps_main_result():
    group, = page_groups(('Main result.\nR EFERENCES\nCited result.',))
    assert group == [{'page': 1, 'text': 'Main result.'}]


def test_analysis_window_keeps_cross_page_context_and_table_headers():
    from agents.analyst import analysis_windows
    doc = PaperDocument('hash',
                        ('Test setup: closed vent.\nTABLE II\nModel  Mean  Minimum\nOurs  0.91  0.80',
                         'The warning precedes voltage change by 25 s.'),
                        ('Test setup: closed vent.',
                         'The warning precedes voltage change by 25 s.'))
    (pages, tables), = analysis_windows(doc)
    assert [p['page'] for p in pages] == [1, 2]
    assert tables[0]['page'] == 1
    assert 'Model  Mean  Minimum' in tables[0]['text']
    assert 'Ours  0.91  0.80' in tables[0]['text']


async def test_analyst_rejects_invented_source_ids(monkeypatch, tmp_path):
    monkeypatch.setattr("agents.analyst.read_pdf", lambda _: PaperDocument("hash", ("Measured warning occurred before the event.",)))
    async def chat(self, **request):
        from llm.analysis_evidence import SLOTS
        kind = json.loads(request['messages'][1]['content'])['focus']['kind']
        answer = {'text': 'Invented reference.', 'source_ids': ['not-supplied']}
        if kind == 'result':
            reply = {'comparisons': [], 'timings': [], 'other_results': [answer]}
        else:
            reply = {slot: answer for slot in SLOTS[kind]}
        return ChatResponse(message={'role': 'assistant', 'content': json.dumps(reply)})
    monkeypatch.setattr('ollama.AsyncClient.chat', chat)
    result = await AnalystAgent(Settings()).run(tmp_path/'paper.pdf')
    # Invented IDs never become evidence; they are excluded with a warning instead of failing the call.
    assert not result.findings
    assert any('원문 ID' in warning for warning in result.warnings)


def test_source_ledger_quotes_are_contiguous_and_identifiers_unique():
    from agents.analyst import source_text
    from llm.analysis_evidence import source_bank
    text = 'A' * 430 + ' Original experimental result. '
    document = PaperDocument('hash', (text,))
    bank = source_bank(document, [{'page': 1, 'text': text}], source_text, [])
    assert len(bank) > 1
    assert len({s['id'] for s in bank}) == len(bank)
    assert all(s['text'] in source_text(text) and len(s['text']) <= 480 for s in bank)


def test_parallel_table_rows_keep_their_own_caption_and_numeric_tokens():
    from agents.analyst import source_text
    from llm.analysis_evidence import aligned_table_sources
    page = '\n'.join([
        '                  TABLE I                                           TABLE II',
        'Model       Mean     Minimum                            Model       Mean    Minimum',
        'Sensor      0.91     0.82                               Ablation     0.93     0.81',
        '', '',
    ])
    doc = PaperDocument('hash', (page,))
    rows = aligned_table_sources(doc, source_text)
    left = [r for r in rows if r['table_label'] == 'TABLE I' and 'Sensor' in r['text']]
    right = [r for r in rows if r['table_label'] == 'TABLE II' and 'Ablation' in r['text']]
    assert left and right
    assert all('Ablation' not in r['text'] for r in left)
    assert all('Sensor' not in r['text'] for r in right)
    assert all(r['text'] in source_text(page) for r in rows)


def test_unit_normalization_accepts_notation_but_never_time_conversion():
    from agents.analyst import numeric_values, unit_in_quote
    assert numeric_values('4.0 and 1,000') == numeric_values('4 and 1000.00')
    assert unit_in_quote('s', 'The advance warning was 36 seconds.')
    assert unit_in_quote('seconds', 'The lead time was 25 s.')
    assert not unit_in_quote('minutes', 'The lead time was 25 s.')
    assert not unit_in_quote('s', 'A sensitivity estimate is reported.')


def test_unsupplied_source_ids_are_dropped_without_discarding_the_section():
    from agents.analyst import drop_unsupplied_sources
    from llm.analysis_evidence import CitedFinding
    by_id = {'p2-b30': {}, 'p5-b43': {}}
    draft = [CitedFinding(kind='evaluation', claim='a', source_ids=['p3-b30', 'p5-b43']),
             CitedFinding(kind='evaluation', claim='b', source_ids=['p9-b99'])]
    kept, unknown = drop_unsupplied_sources(draft, by_id)
    assert [c.claim for c in kept] == ['a']
    assert kept[0].source_ids == ['p5-b43']
    assert unknown == ['p3-b30', 'p9-b99']


def test_scrub_source_ids_removes_unknown_ids_from_raw_draft():
    from agents.analyst import scrub_source_ids
    raw = {'a': {'text': 'x', 'source_ids': ['p3-b30', 'p2-b30']},
           'rows': [{'value': '1', 'source_ids': ['p9-b9']}]}
    assert scrub_source_ids(raw, {'p2-b30'}) == {
        'a': {'text': 'x', 'source_ids': ['p2-b30']}, 'rows': [{'value': '1', 'source_ids': []}]}


def test_table_rows_get_caption_and_header_context_but_prose_does_not():
    from llm.analysis_evidence import table_row_contexts
    lines = [
        'TABLE VII',
        'STAGE-II EARLY-WARNING COMPARISON',
        'Model  ROC-AUC mean  ROC-AUC min',
        'Sensor-only  0.896  0.881      features show asymmetric distributions in the classifier',
        'Proposed two-stage  0.908  0.894',
        'The proposed model improves early warning in every repeated fold of the study.',
    ]
    contexts = table_row_contexts(lines)
    assert set(contexts) == {3, 4}
    assert contexts[3].startswith('TABLE VII STAGE-II EARLY-WARNING COMPARISON')
    assert 'ROC-AUC mean' in contexts[3]
