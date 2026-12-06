"""Source-indexed evidence retrieval for focused paper extraction (no gold access)."""
import math
import re
from collections import Counter
from pydantic import BaseModel, ConfigDict, Field
from schemas.analysis import FindingKind, Measurement


class CitedFinding(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    kind: FindingKind
    claim: str = Field(min_length=1)
    measurement: Measurement | None = None
    source_ids: list[str] = Field(min_length=1, max_length=100)


class CitedAnalysis(BaseModel):
    model_config = ConfigDict(extra='forbid')
    findings: list[CitedFinding] = Field(max_length=6)


TERMS = {
 'method': 'method approach proposed framework stage pipeline input output feature combines fusion architecture algorithm detection sensor principle wavelength',
 'data': 'dataset experimental population sample observations experiments training collected recorded measurements material cells participants exclusion subset frames subjects',
 'evaluation': 'evaluation validation experiment setup conditions test comparison protocol split fold seeds repeated target horizon threshold alarm reference time warning metrics criterion',
 'result': 'results comparison baseline mean average model proposed warning lead time threshold detected advance before ahead table performance auc accuracy',
 'limitation': 'limitations scope unvalidated transfer future work generalization only tested experimental conditions dataset specific validation beyond laboratory',
}


def source_bank(document, clean_pages, normalize, table_pages):
    bank = []
    # Every stored quote is an actual normalized, contiguous substring of a page.
    for page in clean_pages:
        text = normalize(page['text'])
        offset = 0
        index = 0
        while offset < len(text):
            end = min(offset + 420, len(text))
            if end < len(text):
                cut = text.rfind(' ', offset + 1, end)
                if cut > offset:
                    end = cut
            quote = text[offset:end].strip()
            if len(quote) >= 8:
                bank.append({'id': f'p{page["page"]}-b{len(bank)}', 'page': page['page'], 'text': quote, 'view': 'reading'})
                index += 1
            offset = end
            while offset < len(text) and text[offset].isspace():
                offset += 1
    for page in table_pages:
        normalized_page = normalize(document.pages[page['page'] - 1])
        contexts = table_row_contexts(page['text'].splitlines())
        for index, line in enumerate(page['text'].splitlines()):
            quote = normalize(line)
            if 8 <= len(quote) <= 480 and quote in normalized_page:
                entry = {'id': f'p{page["page"]}-t{index}', 'page': page['page'], 'text': quote, 'view': 'table'}
                if contexts.get(index):
                    # Navigation aid only: the quoted text above stays an exact source substring.
                    entry['table_context'] = contexts[index]
                bank.append(entry)
    return bank


_TABLE_CAPTION = re.compile(r'^(?:TABLE\s+[IVXLC]+\b|Table\s+\d+[.:])')
_NUMBER_TOKEN = re.compile(r'^[-+]?\d[\d,]*(?:\.\d+)?%?$')


def _is_table_row(line):
    """A short line that starts with a label and carries numeric cell values."""
    words = line.split()
    numbers = sum(bool(_NUMBER_TOKEN.match(w.strip('()[]'))) for w in words)
    ends_numeric = re.search(r'\d[\d,]*(?:\.\d+)?\s*(?:[A-Za-z%°µμ/]{1,4})?$', line) is not None
    return (bool(words) and words[0][0].isalpha() and numbers >= 1 and len(words) <= 14
            and (ends_numeric or numbers >= 2))


def _tabular_part(line):
    """Drop a trailing prose column that two-column layouts put on the same text line.

    Layout lines separate columns/cells by runs of 2+ spaces.
    """
    cells = [cell.strip() for cell in re.split(r'\s{2,}', line.strip()) if cell.strip()]
    while len(cells) > 1 and len(cells[-1].split()) > 3 and not re.search(r'\d', cells[-1]):
        cells.pop()
    return ' '.join(' '.join(cell.split()) for cell in cells)


def table_row_contexts(lines, title_lines=2, max_chars=300, max_table_lines=40):
    """Map each table-row line to its caption/title and column-header lines.

    Layout-preserving PDF text keeps row labels and values on one line, but a row alone
    does not say which table (stage, experiment) or which column (mean, min) a value is.
    """
    contexts, caption, header, rows_started, start = {}, None, [], False, 0
    for index, raw in enumerate(lines):
        line = _tabular_part(raw)
        if _TABLE_CAPTION.match(line):
            caption, header, rows_started, start = [line], [], False, index
            continue
        if caption is None or not line:
            continue
        if index - start > max_table_lines:
            caption = None
            continue
        row = _is_table_row(line)
        if len(caption) < title_lines and not row:
            caption.append(line)
        elif row:
            rows_started = True
            context = ' '.join(caption)
            if header:
                context += ' | columns: ' + ' / '.join(header)
            contexts[index] = context[:max_chars]
        elif not rows_started:
            header.append(line)
    return contexts


def focused_sources(bank, kind, max_chars=18_000):
    """BM25 over category words plus neighboring context, with table views retained."""
    tokens = [Counter(re.findall(r'[a-z]+', entry['text'].lower())) for entry in bank]
    df = Counter(term for row in tokens for term in row)
    avg = sum(sum(row.values()) for row in tokens) / max(1, len(tokens))
    query = set(TERMS[kind].split())
    def score(index):
        counts = tokens[index]
        length = sum(counts.values())
        return sum(math.log(1 + (len(tokens) - df[t] + .5) / (df[t] + .5)) *
                   (counts[t] * 2.2) / (counts[t] + 1.2 * (.25 + .75 * length / max(avg, 1)))
                   for t in query if counts[t])
    ranked = sorted(range(len(bank)), key=lambda i: (-score(i), i))
    selected = set()
    size = 0
    # Table rows/header alignment are primary evidence, not generated summaries.
    for i, entry in enumerate(bank):
        if entry['view'] == 'table' and size + len(entry['text']) <= max_chars // 3:
            selected.add(i)
            size += len(entry['text'])
    for i in ranked:
        if score(i) <= 0:
            break
        for candidate in (i, i - 1, i + 1):
            if candidate in selected or not 0 <= candidate < len(bank):
                continue
            entry = bank[candidate]
            if entry['page'] != bank[i]['page'] or size + len(entry['text']) > max_chars:
                continue
            selected.add(candidate)
            size += len(entry['text'])
    return [entry for i, entry in enumerate(bank) if i in selected]


class EvidenceAnswer(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: str | None
    source_ids: list[str] = Field(max_length=20)


SLOTS = {
    'method': {
        'inputs': 'All input modalities/variables and their physical/functional roles.',
        'pipeline': 'The full method, stages, intermediate outputs and how all inputs are combined; preserve exact feature counts when stated.',
        'decision_target': 'The final prediction/detection output and its target.'},
    'data': {
        'population_and_setup': 'Population/material and experimental trigger/setup; relate each tested condition to its subject.',
        'collection_counts': 'Original data and experiment/sample counts with the corresponding population; numbers must appear in text.',
        'analysis_subset': 'The actual analyzed/training subset counts, exclusions and why counts differ from the full collection.',
        'measured_channels': 'All recorded channels and data types, linked to the population/setup.'},
    'evaluation': {
        'test_conditions': 'Different experimental setups and which comparison/reference event each uses.',
        'validation': 'Evaluation UNIT, folds/repeats/seeds, train/test separation and leakage controls.',
        'prediction_target': 'What event is predicted and within what prediction horizon; keep the target definition explicit.',
        'timing_definition': 'How warning timing/lead time is measured, reference event and valid-warning criterion.',
        'thresholds_and_metrics': 'Decision threshold and evaluated metrics; distinguish thresholded and threshold-free metrics.'},
    'limitation': {
        'author_stated_limits': 'Only restrictions explicitly stated by authors. Preserve all unvalidated transfer dimensions.',
        'evidence_scope': 'Which headline results are demonstrated only for which experiment/population/trigger; distinguish this observed scope from author-stated limitations. Do not extend one condition-specific numeric result to other conditions.'},
}


class ModelValue(BaseModel):
    model_config = ConfigDict(extra='forbid')
    model: str
    value: str
    source_ids: list[str] = Field(min_length=1, max_length=6)


class ModelComparison(BaseModel):
    model_config = ConfigDict(extra='forbid')
    task_or_stage: str
    metric: str
    statistic: str
    unit: str | None
    conditions: str
    rows: list[ModelValue] = Field(min_length=1, max_length=16)
    source_ids: list[str] = Field(min_length=1, max_length=8)


class TimingResult(BaseModel):
    model_config = ConfigDict(extra='forbid')
    metric: str
    value: str
    unit: str | None
    setup: str
    reference_event: str | None
    warning_definition: str | None
    threshold: str | None
    detected_count: str | None
    prediction_horizon: str | None
    source_ids: list[str] = Field(min_length=1, max_length=12)


class ResultSection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    comparisons: list[ModelComparison] = Field(max_length=6)
    timings: list[TimingResult] = Field(max_length=8)
    other_results: list[EvidenceAnswer] = Field(max_length=3)


def section_model(kind):
    from pydantic import create_model
    if kind == 'result':
        return ResultSection
    return create_model(kind.title() + 'Section', __config__=ConfigDict(extra='forbid'),
                        **{name: (EvidenceAnswer, Field(description=description))
                           for name, description in SLOTS[kind].items()})


def section_findings(kind, content):
    section = section_model(kind).model_validate_json(content)
    findings = []
    if kind != 'result':
        for answer in section.__dict__.values():
            if answer.text:
                findings.append(CitedFinding(kind=kind, claim=answer.text, source_ids=answer.source_ids))
        return findings
    for table in section.comparisons:
        ids = list(dict.fromkeys(table.source_ids + [i for row in table.rows for i in row.source_ids]))
        # No computed superiority or conversion: preserve table labels and values.
        findings.append(CitedFinding(kind=kind,
            claim=f'{table.task_or_stage}: {table.metric} ({table.statistic}); '
                  + '; '.join(f'{row.model} = {row.value}' for row in table.rows)
                  + f'. Evaluation conditions: {table.conditions}.',
            measurement=Measurement(value='; '.join(row.value for row in table.rows), unit=table.unit,
                                    conditions=[table.task_or_stage, table.statistic, table.conditions],
                                    comparator='; '.join(row.model for row in table.rows)),
            source_ids=ids))
    for timing in section.timings:
        context = [timing.setup]
        for name, value in [('warning definition', timing.warning_definition), ('threshold', timing.threshold),
                            ('reported detections', timing.detected_count), ('prediction horizon', timing.prediction_horizon)]:
            if value:
                context.append(f'{name}: {value}')
        claim = f'{timing.metric}: {timing.value} {timing.unit or ""}. ' + '; '.join(context)
        if timing.reference_event:
            claim += f'. Reference event: {timing.reference_event}.'
        findings.append(CitedFinding(kind=kind, claim=claim,
            measurement=Measurement(value=timing.value, unit=timing.unit, conditions=context,
                                    comparator=timing.reference_event), source_ids=timing.source_ids))
    for answer in section.other_results:
        if answer.text:
            findings.append(CitedFinding(kind=kind, claim=answer.text, source_ids=answer.source_ids))
    return findings


def dossier_model():
    from pydantic import create_model
    return create_model('ReviewedPaper', __config__=ConfigDict(extra='forbid'),
                        **{kind: (section_model(kind), ...) for kind in (*SLOTS, 'result')})


def review_sources(bank, drafts, max_chars=32_000):
    cited = set()
    for kind, draft in drafts.items():
        for finding in section_findings(kind, __import__('json').dumps(draft)):
            cited.update(finding.source_ids)
    selected = set()
    size = 0
    preferred = [i for i, item in enumerate(bank) if item['id'] in cited]
    preferred += [i for i, item in enumerate(bank) if item['view'] in {'table', 'aligned_table'}]
    preferred += [j for i in list(preferred) for j in (i - 1, i + 1)
                  if 0 <= j < len(bank) and bank[j]['page'] == bank[i]['page']]
    preferred += list(range(len(bank)))
    for i in preferred:
        if i in selected:
            continue
        # table_context is sent to the model too, so it counts against the same budget.
        length = len(bank[i]['text']) + len(bank[i].get('table_context', ''))
        if bank[i]['id'] in cited or size + length <= max_chars:
            selected.add(i)
            size += length
    if not cited <= {bank[i]['id'] for i in selected}:
        raise ValueError('Review context cannot preserve all draft citations.')
    return [item for i, item in enumerate(bank) if i in selected]


def aligned_table_sources(document, normalize, *, include_layout=False):
    """Keep table labels and two-column table rows together without inventing text.

    Excerpts remain contiguous substrings; partial tokens at the gutter are dropped.
    A column split is used only when table captions occur on both page halves.
    """
    records = []
    caption = re.compile(r'\bTABLE\s+[IVXLC]+\b|\bTable\s+\d+(?:[.:]|\b)')
    for page_number, page in enumerate(document.pages, 1):
        lines = page.splitlines()
        width = max(map(len, lines), default=0)
        mid = width // 2
        captions = [(i, match.start(), match.group()) for i, line in enumerate(lines)
                    for match in caption.finditer(line)
                    if not line[:match.start()].strip() or re.search(r'\s{5,}$', line[:match.start()])]
        split = len({x >= mid for _, x, _ in captions}) == 2
        for caption_index, x, label in captions:
            right = split and x >= mid
            rows_started = False
            blanks = 0
            for index in range(caption_index, min(len(lines), caption_index + 46)):
                line = lines[index]
                if split:
                    cut = mid
                    if cut < len(line) and cut and not line[cut].isspace() and not line[cut - 1].isspace():
                        if right:
                            while cut < len(line) and not line[cut].isspace(): cut += 1
                        else:
                            while cut > 0 and not line[cut - 1].isspace(): cut -= 1
                    fragment = line[cut:] if right else line[:cut]
                else:
                    fragment = line
                text = normalize(fragment)
                other_caption = caption.search(fragment)
                if index > caption_index and other_caption:
                    break
                if not text:
                    blanks += 1
                    if rows_started and blanks >= 2: break
                    continue
                blanks = 0
                if re.search(r'\d', text) and re.search(r'[A-Za-z]', text):
                    rows_started = True
                if 8 <= len(text) <= 480 and text in normalize(page):
                    record = {'id': f'p{page_number}-a{label.replace(" ", "")}-{index}',
                              'page': page_number, 'text': text, 'view': 'aligned_table',
                              'table_label': label}
                    if include_layout:
                        record['layout'] = fragment.rstrip()
                        record['line'] = index
                    records.append(record)
    return records
