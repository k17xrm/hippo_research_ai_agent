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
    source_ids: list[str] = Field(min_length=1, max_length=12)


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
        for index, line in enumerate(page['text'].splitlines()):
            quote = normalize(line)
            if 8 <= len(quote) <= 480 and quote in normalized_page:
                bank.append({'id': f'p{page["page"]}-t{index}', 'page': page['page'], 'text': quote, 'view': 'table'})
    return bank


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
