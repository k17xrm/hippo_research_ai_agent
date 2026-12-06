"""Conservative source facts: table cells, study populations, and timing contexts.

No benchmark IDs, expected values, or reference pages are used. Numeric corrections
require a unique match on table labels/columns/model names, never on target values.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
import re
import unicodedata

from llm.analysis_evidence import aligned_table_sources
from schemas.analysis import Evidence, Finding, Measurement


def norm(text):
    return ' '.join(unicodedata.normalize('NFKC', text).split())


def key(text):
    return re.sub(r'[^a-z0-9]+', '', text.lower())


NUMBER = re.compile(r'[-+]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?%?')


@dataclass
class SourceTable:
    page: int
    label: str
    title: str
    columns: list[str]
    rows: list[tuple[str, list[str], dict]]
    headers: list[dict]


def _cells(raw):
    return [(m.start(), m.group().strip()) for m in re.finditer(r'\S(?:.*?\S)?(?=\s{2,}|$)', raw)]


def read_source_tables(document):
    groups = defaultdict(list)
    for item in aligned_table_sources(document, norm, include_layout=True):
        groups[item['page'], item['table_label']].append(item)
    tables = []
    for (page, label), lines in groups.items():
        candidates = []
        for index, item in enumerate(lines):
            cells = _cells(item['layout'])
            is_row = len(cells) >= 2 and len(cells[0][1].split()) <= 8 and re.search('[A-Za-z]', cells[0][1]) and all(
                NUMBER.fullmatch(value) for _, value in cells[1:])
            if is_row:
                candidates.append((index, cells[0][1], [value for _, value in cells[1:]], item, cells))
        widths = Counter(len(values) for _, _, values, _, _ in candidates)
        if not widths:
            continue
        ranked_widths = widths.most_common()
        if ranked_widths[0][1] < 2 or (len(ranked_widths) > 1 and ranked_widths[0][1] == ranked_widths[1][1]):
            continue
        expected = ranked_widths[0][0]
        selected_rows = [row for row in candidates if len(row[2]) == expected]
        rows = [(name, values, item) for _, name, values, item, _ in selected_rows]
        head = lines[:selected_rows[0][0]]
        first_positions = [pos + len(value) / 2 for pos, value in selected_rows[0][4][1:]]
        # A full one-line column header takes precedence over positional inference.
        ordered = []
        for item in head:
            cells = _cells(item['layout'])
            if cells and cells[0][1].lower() in {'model', 'item', 'signal', 'parameter', 'group'}:
                cells = cells[1:]
            cells = [(pos, text) for pos, text in cells if min(abs(pos + len(text) / 2 - x) for x in first_positions) <= 16]
            if len(cells) == expected and all(re.search('[A-Za-z]', text) and len(text.split()) <= 4 for _, text in cells):
                ordered = [text for _, text in cells]
        if not ordered:
            labels = [[] for _ in range(expected)]
            for item in head:
                for pos, text in _cells(item['layout']):
                    if not re.search('[A-Za-z]', text) or len(text.split()) > 4 or text.lower() in {'model', 'item', 'signal', 'parameter', 'group'} or text.startswith('TABLE'):
                        continue
                    center = pos + len(text) / 2
                    index = min(range(expected), key=lambda i: abs(first_positions[i] - center))
                    if abs(first_positions[index] - center) <= 16:
                        if text not in labels[index]: labels[index].append(text)
            ordered = [' '.join(parts) for parts in labels]
        known = [i for i, name in enumerate(ordered) if name]
        if not known:
            continue  # Ambiguous columns are not guessed.
        ordered = [ordered[i] for i in known]
        rows = [(name, [values[i] for i in known], item) for name, values, item in rows]
        titles = [item['text'] for item in head if item['text'] != label and len(item['text'].split()) > 4]
        tables.append(SourceTable(page, label, ' '.join(titles[:2]), ordered, rows, head))
    return tables


def evidence(items):
    result = []
    seen = set()
    for item in items:
        identity = item['page'], item['text']
        if identity not in seen:
            seen.add(identity)
            result.append({'page': item['page'], 'quote': item['text'], 'locator': item.get('table_label')})
    return result


def source_finding(result, kind, claim, items, measurement=None):
    identifier = f'{result.paper_id}-source-{len(result.source_reconciliation) + 1}'
    finding = Finding(id=identifier, kind=kind, claim=claim, measurement=measurement,
                      evidence=evidence(items), status='evidence_matched')
    result.source_reconciliation.append({'action': 'source_fact', 'finding_id': identifier, 'kind': kind})
    return finding


def table_reconciliation(result, tables):
    for finding in result.findings:
        if finding.kind != 'result' or not finding.measurement:
            continue
        # These records have an explicit model=value comparison generated by section_findings.
        pairs = re.findall(r'(?:;\s*)([^;=]+?)\s*=\s*([^;.]+(?:\.\d+)?)', finding.claim)
        if len(pairs) < 2:
            continue
        metric = finding.claim.split(':', 1)[-1].split('(', 1)[0].strip()
        statistic = finding.measurement.conditions[1] if len(finding.measurement.conditions) > 1 else ''
        models = {key(name) for name, _ in pairs if name.strip()}
        candidates = []
        def stage(text):
            match = re.search(r'\bs\s*tage\s*-?\s*([ivxlcdm]+|\d+)\b', text, re.I)
            return match.group(1).lower() if match else None
        requested_stage = stage(finding.claim.split(':', 1)[0])
        for table in tables:
            reported_stage = stage(table.title)
            if requested_stage and reported_stage != requested_stage:
                continue
            columns = [i for i, column in enumerate(table.columns)
                       if key(metric) in key(column) and (not statistic or key(statistic) in key(column))]
            if len(columns) != 1:
                continue
            row_names = {key(name) for name, _, _ in table.rows}
            overlap = len(models & row_names)
            if overlap >= 2:
                candidates.append((overlap, table, columns[0]))
        candidates.sort(key=lambda row: row[0], reverse=True)
        if candidates and (len(candidates) == 1 or candidates[0][0] > candidates[1][0]):
            _, table, column = candidates[0]
            old = finding.model_dump(mode='json')
            values = [(name, row[column], item) for name, row, item in table.rows]
            finding.claim = (f'{table.label} — {table.title}: {table.columns[column]}; '
                             + '; '.join(f'{name} = {value}' for name, value, _ in values) + '.')
            finding.measurement = Measurement(value='; '.join(value for _, value, _ in values), unit=None,
                conditions=[table.label, table.title, table.columns[column]], comparator='; '.join(name for name, _, _ in values))
            finding.evidence = [Evidence.model_validate(item)
                                for item in evidence(table.headers + [item for _, _, item in values])]
            finding.status = 'evidence_matched'
            finding.warnings = []
            result.source_reconciliation.append({'action': 'table_reconciled', 'finding_id': finding.id,
                'table': table.label, 'page': table.page, 'column': table.columns[column], 'original': old})
        else:
            finding.status = 'unverified'
            finding.warnings.append('같은 표의 모델·열에서 이 비교를 유일하게 확인하지 못했습니다.')
            result.source_reconciliation.append({'action': 'comparison_unverified', 'finding_id': finding.id})
    # Source tables remain available even if generation omitted/misnamed the
    # comparison entirely. Their own caption, not the generated stage, is retained.
    reconciled = {(item.get('page'), item.get('table'), item.get('column'))
                  for item in result.source_reconciliation if item['action'] == 'table_reconciled'}
    for table in tables:
        central = [i for i, name in enumerate(table.columns) if re.search(r'\b(?:mean|average|median)\b', name, re.I)]
        if central:
            column = central[0]
            if (table.page, table.label, table.columns[column]) not in reconciled:
                values = [(name, row[column], item) for name, row, item in table.rows]
                claim = (f'{table.label} — {table.title}: {table.columns[column]}; '
                         + '; '.join(f'{name} = {value}' for name, value, _ in values) + '.')
                result.findings.append(source_finding(result, 'result', claim,
                    table.headers + [item for _, _, item in values],
                    Measurement(value='; '.join(value for _, value, _ in values), unit=None,
                                conditions=[table.label, table.title, table.columns[column]],
                                comparator='; '.join(name for name, _, _ in values))))
    # Data inventory tables retain all directly reported counts instead of only a training subset.
    for table in tables:
        if len(table.columns) == 1 and key(table.columns[0]) in {'value', 'values', 'count', 'counts', 'number'}:
            if not re.search(r'observations?|experiments?|samples?|participants?|training|rows|frames', ' '.join(name for name, _, _ in table.rows), re.I):
                continue
            claim = f'{table.label} — {table.title}: ' + '; '.join(f'{name} = {values[0]}' for name, values, _ in table.rows) + '.'
            result.findings.append(source_finding(result, 'data', claim, table.headers + [item for _, _, item in table.rows]))


def _sentences(document):
    seen = set()
    raw = getattr(document, 'raw_order', ())
    fallback = document.reading_order or document.pages
    views = (tuple(raw[i] or fallback[i] for i in range(len(raw))),) if raw else (fallback, document.pages)
    for view in views:
        in_references = False
        for page, raw in enumerate(view, 1):
            lines = []
            for line in raw.splitlines():
                heading = re.sub(r"(?<=[A-Za-z]) (?=[A-Za-z])", "", line.strip())
                if re.fullmatch(r"(?:\d+\.?\s*)?(?:references|bibliography)", heading, re.I):
                    in_references = True
                if in_references and re.match(r"appendix|supplementary", line.strip(), re.I):
                    in_references = False
                if not in_references:
                    lines.append(line)
            text = norm(' '.join(lines))
            for sentence in re.split(r'(?<=[.!?])\s+', text):
                sentence = sentence.strip()
                identity = page, sentence
                if 24 <= len(sentence) <= 1200 and identity not in seen:
                    seen.add(identity)
                    yield identity


def _pieces(page, sentence):
    pieces = []
    remaining = sentence
    while remaining:
        cut = min(len(remaining), 440)
        if cut < len(remaining): cut = remaining.rfind(' ', 1, cut)
        if cut <= 0: break
        part = remaining[:cut].strip()
        if len(part) >= 8:
            pieces.append({'page': page, 'text': part})
        elif pieces and len(pieces[-1]['text']) + len(part) + 1 <= 480:
            pieces[-1]['text'] += ' ' + part
        remaining = remaining[cut:].lstrip()
    return pieces


def population_facts(result, document):
    candidates = []
    for page, sentence in _sentences(document):
        self_study = re.search(r'\b(?:in (?:this|our) (?:study|experiment)|we (?:used|tested|recruited|studied))\b', sentence, re.I)
        population = re.search(r'\b(?:batter(?:y|ies)|LIBs|cells?|patients?|participants?|subjects?|samples?|specimens?|animals?|respondents?|datasets?)\b', sentence, re.I)
        action = re.search(r'\b(?:used|tested|recruited|studied|under|collected)\b', sentence, re.I)
        if population and action and (self_study or (re.search(r'experiment|setup|dataset', sentence, re.I) and not re.search(r'\bet\s+al\b', sentence, re.I) and re.search(r'\b(?:cells?|participants?|subjects?|samples?|specimens?)\b.{0,60}\b(?:under|were|used|recruited)\b', sentence, re.I))):
            candidates.append((bool(self_study), page, sentence))
    seen = set()
    for _, page, sentence in sorted(candidates, key=lambda x: (-x[0], x[1])):
        if sentence in seen: continue
        seen.add(sentence)
        result.findings.append(source_finding(result, 'data', 'Study population/setup — source statement: ' + sentence, _pieces(page, sentence)))
        if len(seen) == 3: break


def reconcile_source_facts(result, document):
    """Apply the same deterministic rules to every paper, retaining a correction trail."""
    if result.sha256 and result.sha256 != document.sha256:
        raise ValueError('Source reconciliation PDF hash mismatch.')
    if any(item.get('action') == 'source_reconciliation_complete' for item in result.source_reconciliation):
        return result
    table_reconciliation(result, read_source_tables(document))
    population_facts(result, document)
    observation_facts(result, document)
    quantity_type_checks(result, document)
    timing_facts(result, document)
    result.source_reconciliation.append({'action': 'source_reconciliation_complete', 'version': 1})
    return result


_TIME_UNITS = {'s': r'(?:s|sec|seconds?)', 'frames': r'frames?', 'min': r'(?:min|minutes?)', 'h': r'(?:h|hr|hours?)'}
_ALIASES = {'seconds': 's', 'second': 's', 'sec': 's', 'frame': 'frames', 'minutes': 'min', 'minute': 'min', 'hours': 'h', 'hour': 'h', 'hr': 'h'}


def timing_facts(result, document):
    requested = []
    for finding in result.findings:
        m = finding.measurement
        if not m or not m.unit or not re.search(r'lead|warning|early|advance', finding.claim, re.I):
            continue
        unit = _ALIASES.get(m.unit.lower(), m.unit.lower())
        if unit not in _TIME_UNITS:
            continue
        for value in NUMBER.findall(m.value):
            if '/' in m.value or value.endswith('%'):
                continue
            pair = (Decimal(value.replace(',', '')), unit)
            if pair not in requested:
                requested.append(pair)
    sentences = list(_sentences(document))
    # Recover explicitly reported timing statements even when generation omitted
    # their value. Regulatory requirements and cited prior work are not outcomes.
    for _, sentence in sentences:
        if re.search(r'\b(?:requires?|requirements?|regulations?|standards?|et al)\b', sentence, re.I):
            continue
        if not re.search(r'lead|warning|warns?|alarm|ahead|advance|earlier', sentence, re.I):
            continue
        for source_unit, expression in _TIME_UNITS.items():
            direct = re.compile(r'(?<![\d.])(' + NUMBER.pattern + r')\s*[-–]?\s*' + expression + r'\b', re.I)
            for match in direct.finditer(sentence):
                before = sentence[max(0, match.start() - 80):match.start()]
                after = sentence[match.end():match.end() + 40]
                if not (re.search(r'lead(?:[- ]time)?(?:\s+\w+){0,4}\s+(?:of|yields?)?\s*$', before, re.I)
                        or re.search(r'\b(?:before|ahead|earlier|advance)\b', after, re.I)):
                    continue
                pair = (Decimal(match.group(1).replace(',', '').rstrip('%')), source_unit)
                if pair not in requested:
                    requested.append(pair)
    used = set()
    for value, unit in requested[:12]:
        candidates = []
        pattern = re.compile(r'(?<![\d.])(' + NUMBER.pattern + r')\s*[-–]?\s*' + _TIME_UNITS[unit] + r'\b', re.I)
        for sentence_index, (page, sentence) in enumerate(sentences):
            if not re.search(r'lead|warning|before|ahead|advance|earl', sentence, re.I):
                continue
            matches = [m for m in pattern.finditer(sentence) if Decimal(m.group(1).replace(',', '').rstrip('%')) == value]
            if not matches:
                continue
            if not re.search(r'experiment|\btest|vent|conditions?', sentence, re.I) and sentence_index:
                previous_page, previous = sentences[sentence_index - 1]
                if previous_page == page and re.search(r'experiment|\btest|vent|conditions?', previous, re.I) and not pattern.search(previous):
                    combined = previous + ' ' + sentence
                    # Combine only genuinely adjacent, contiguous source sentences.
                    if any(combined in norm(view[page - 1]) for view in (getattr(document, 'raw_order', ()), document.pages, document.reading_order) if view):
                        sentence = combined
            candidates.append((page, sentence))
        # Prefer readable statements, but retain distinct reference descriptions on
        # the same page (equal values need not refer to the same event or setup).
        quality = lambda text: (len(re.findall(r'\b(the|a|an|and|of|in|to)\s+\1\b', text, re.I)), len(text))
        per_page = defaultdict(list)
        for page, sentence in candidates:
            if sentence not in per_page[page]:
                per_page[page].append(sentence)
        selected = []
        for page in sorted(per_page)[:3]:
            choices = sorted(per_page[page], key=quality)
            clean = [text for text in choices if quality(text)[0] == 0] or choices
            signatures = set()
            for text in clean:
                reference = re.search(r'\b(?:before|ahead of|earlier than|after)\s+(.+?)(?:[.!?]|$)', text, re.I)
                signature = key(reference.group(1)) if reference else None
                if signatures and (signature is None or signature in signatures):
                    continue
                selected.append((page, text))
                signatures.add(signature)
                if len(signatures) >= 2:
                    break
        if not selected or tuple(selected) in used:
            continue
        used.add(tuple(selected))
        value_text = format(value.normalize(), 'f')
        claim = (f'Reported timing {value_text} {unit} — source-specific reference descriptions: '
                 + ' | '.join(f'PDF {page}: {sentence}' for page, sentence in selected)
                 + ' Each cited setup/reference is retained separately; no equivalence between different events is inferred.')
        items = [item for page, sentence in selected for item in _pieces(page, sentence)]
        result.findings.append(source_finding(result, 'result', claim, items,
            Measurement(value=value_text, unit=unit,
                        conditions=['Use only the experimental conditions stated in each cited source description.'],
                        comparator='Source-specific reference events are stated explicitly in the claim.')))
        context_id = result.findings[-1].id
        for original in result.findings[:-1]:
            m = original.measurement
            if original.id.startswith(result.paper_id + '-source') or not m or not m.unit:
                continue
            original_unit = _ALIASES.get(m.unit.lower(), m.unit.lower())
            if original_unit != unit:
                continue
            reported = {Decimal(v.replace(',', '').rstrip('%')) for v in NUMBER.findall(m.value) if not v.endswith('%')}
            if value in reported:
                words = lambda text: set(re.findall(r'[a-z0-9]+', text.lower())) - {'the', 'a', 'an', 'of', 'from', 'to', 'in', 'at', 'test', 'experiment'}
                context_words = words(' '.join(text for _, text in selected))
                required = words((m.comparator or '') + ' ' + ' '.join(m.conditions))
                if len(selected) == 1 and m.comparator and required <= context_words:
                    continue
                original.status = 'unverified'
                warning = '시간의 시험 조건·기준 사건은 원문 맥락 항목에서 별도로 확인해야 합니다.'
                if warning not in original.warnings:
                    original.warnings.append(warning)
                result.source_reconciliation.append({'action': 'timing_reference_review', 'finding_id': original.id,
                                                      'source_context_id': context_id})

        scoped = [(page, sentence) for page, sentence in selected
                  if re.search(r'experiment|\btest|overcharg|over-discharg|punctur|vent|conditions?', sentence, re.I)]
        if scoped:
            result.findings.append(source_finding(result, 'limitation',
                f'Evidence scope for {value_text} {unit} (not an author-stated limitation): '
                + ' | '.join(f'PDF {page}: {sentence}' for page, sentence in scoped)
                + ' The value is retained for the cited experimental condition only; equal performance in other conditions is not inferred.',
                [item for page, sentence in scoped for item in _pieces(page, sentence)]))


def quantity_type_checks(result, document):
    """A capacity magnitude is not a sample count; flag unsupported reinterpretation."""
    canonical = ' '.join(norm(page) for page in (getattr(document, 'raw_order', ()) or document.reading_order or document.pages))
    capacities = {Decimal(m.group(1).replace(',', '')) for m in re.finditer(r'(' + NUMBER.pattern + r')\s*(?:m?Ah|mA\s+h)\b', canonical)}
    if not capacities:
        return
    count_pattern = re.compile(r'(' + NUMBER.pattern + r')\s+(?:commercial\s+)?(?:lithium[- ]ion\s+)?(?:batteries|cells|LIBs)\b', re.I)
    reported_counts = {Decimal(m.group(1).replace(',', '')) for m in count_pattern.finditer(canonical)}
    for finding in result.findings:
        if finding.kind != 'data' or finding.id.startswith(result.paper_id + '-source'):
            continue
        alleged = {Decimal(m.group(1).replace(',', '')) for m in count_pattern.finditer(finding.claim)}
        if (alleged & capacities) - reported_counts:
            finding.status = 'unverified'
            finding.warnings.append('같은 수치가 원문에서 용량(Ah)으로 보고되어 표본 수 해석을 재확인해야 합니다.')
            result.source_reconciliation.append({'action': 'quantity_type_review', 'finding_id': finding.id})


def observation_facts(result, document):
    """Retain explicit own-study recording statements without guessing channels."""
    selected = set()
    sentences = list(_sentences(document))
    for page, sentence in sentences:
        graphic = re.search(r'\b(?:Figure|Fig\.?|Table)\s+\d+[.]?$', sentence)
        if graphic:
            prefix = sentence[:graphic.start()].strip()
            if any(p == page and other != sentence and other.startswith(prefix) and len(other) > len(prefix) + 15
                   for p, other in sentences):
                continue
        own_record = re.search(r'\b(?:we\s+(?:recorded|measured|monitored)|the\b.{0,80}\b(?:was|were)\s+used\s+to\s+(?:continuously\s+)?(?:record|measure|monitor))\b', sentence, re.I)
        subject = re.search(r'\b(?:batter(?:y|ies)|cells?|subjects?|participants?|patients?|samples?|specimens?|experiment|test)\b', sentence, re.I)
        if own_record and subject and not re.search(r'\bet al\b|previous|prior study', sentence, re.I):
            if sentence in selected:
                continue
            selected.add(sentence)
            result.findings.append(source_finding(result, 'data', 'Recorded observations — source statement: ' + sentence, _pieces(page, sentence)))
            if len(selected) >= 2:
                break
