"""Extract labeled abstracts; require paper identity before accepting their text."""

import json
import re
import shutil
import subprocess
import unicodedata
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin

from tools.metadata import plain_text


def normalize_doi(value: str | None) -> str:
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", (value or "").strip(), flags=re.I).casefold()


def normalize_title(value: str) -> str:
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", value).casefold()))


def identity_matches(title: str, doi: str | None, titles: list[str], dois: list[str]) -> bool:
    known = {normalize_doi(value) for value in dois if value}
    expected = normalize_doi(doi)
    if known and expected:
        return expected in known
    return any(normalize_title(title) == normalize_title(value) for value in titles if value)


def clean_abstract(value: str | None) -> str | None:
    text = plain_text(value)
    if text:
        text = re.sub(r"^\s*(?:abstract|초록|요약)\s*[:—–-]?\s*", "", text, flags=re.I).strip()
    # Reject obvious navigation fragments; never synthesize a missing abstract.
    return text if text and 80 <= len(text) <= 30000 else None


@dataclass
class Node:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list = field(default_factory=list)


class ArticleHTML(HTMLParser):
    def __init__(self, html: str) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("root")
        self.stack = [self.root]
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        node = Node(tag, {k.casefold(): v or "" for k, v in attrs})
        self.stack[-1].children.append(node)
        if tag not in {"meta", "link", "br", "hr", "img", "input", "source", "area", "base", "wbr", "embed", "param", "col"}:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if self.stack[-1].tag == tag:
            self.stack.pop()

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def walk(node: Node):
    yield node
    for child in node.children:
        if isinstance(child, Node):
            yield from walk(child)


def text_of(node: Node) -> str:
    if node.tag in {"script", "style", "nav", "footer", "noscript"}:
        return ""
    return " ".join(child if isinstance(child, str) else text_of(child) for child in node.children)


@dataclass
class ParsedArticle:
    identity_verified: bool
    abstract: str | None = None
    method: str = ""
    pdf_urls: list[str] = field(default_factory=list)


def parse_article_html(html: str, url: str, title: str, doi: str | None) -> ParsedArticle:
    root = ArticleHTML(html).root
    nodes = list(walk(root))
    metadata: dict[str, list[str]] = {}
    article_objects = []
    for node in nodes:
        if node.tag == "meta":
            key = (node.attrs.get("name") or node.attrs.get("property") or "").casefold()
            metadata.setdefault(key, []).append(node.attrs.get("content", ""))
        if node.tag == "script" and node.attrs.get("type") == "application/ld+json":
            try:
                data = json.loads("".join(child for child in node.children if isinstance(child, str)))
            except (ValueError, TypeError):
                continue
            pending = data if isinstance(data, list) else [data]
            while pending:
                item = pending.pop()
                if not isinstance(item, dict):
                    continue
                pending.extend(item.get("@graph", []))
                kinds = item.get("@type", [])
                kinds = [kinds] if isinstance(kinds, str) else kinds
                if any(kind in {"ScholarlyArticle", "Article", "MedicalScholarlyArticle"} for kind in kinds):
                    article_objects.append(item)
    titles = metadata.get("citation_title", []) + metadata.get("dc.title", [])
    titles += [" ".join(text_of(node).split()) for node in nodes if node.tag == "h1"]
    dois = metadata.get("citation_doi", []) + metadata.get("dc.identifier", []) + metadata.get("prism.doi", [])
    # DC.Identifier can contain a non-DOI identifier; do not treat that as a conflict.
    dois = [value for value in dois if re.match(r"(?:https?://(?:dx\.)?doi\.org/|doi:)?10\.\d+/", value, re.I)]
    for item in article_objects:
        titles.extend(value for value in [item.get("headline"), item.get("name")] if isinstance(value, str))
        identifiers = item.get("identifier", [])
        identifiers = identifiers if isinstance(identifiers, list) else [identifiers]
        for identifier in identifiers:
            value = identifier.get("value", "") if isinstance(identifier, dict) else identifier
            if isinstance(value, str) and re.match(r"(?:https?://(?:dx\.)?doi\.org/|doi:)?10\.\d+/", value, re.I):
                dois.append(value)
    verified = identity_matches(title, doi, titles, dois)
    result = ParsedArticle(verified)
    if not verified:
        return result
    result.pdf_urls = [urljoin(url, value) for value in metadata.get("citation_pdf_url", [])]
    result.pdf_urls += [urljoin(url, node.attrs["href"]) for node in nodes if node.tag == "a" and node.attrs.get("href") and (node.attrs["href"].split("?")[0].endswith(".pdf") or "download pdf" in text_of(node).casefold())]
    result.pdf_urls = list(dict.fromkeys(result.pdf_urls))[:2]
    for key in ("citation_abstract", "dc.description", "dcterms.abstract", "eprints.abstract"):
        for value in metadata.get(key, []):
            abstract = clean_abstract(value)
            if abstract:
                result.abstract, result.method = abstract, "html_meta"
                return result
    for item in article_objects:
        value = item.get("abstract")
        abstract = clean_abstract(value) if isinstance(value, str) else None
        if abstract:
            result.abstract, result.method = abstract, "json_ld"
            return result
    for node in nodes:
        marker = node.attrs.get("id", "") + " " + node.attrs.get("class", "")
        if node.tag in {"section", "div"} and re.search(r"(?:^|[\s_-])(?:abstract|abs1)(?:$|[\s_-])", marker, re.I):
            abstract = clean_abstract(text_of(node))
            if abstract:
                result.abstract, result.method = abstract, "html_section"
                return result
    for parent in nodes:
        for index, child in enumerate(parent.children):
            if not isinstance(child, Node) or not re.fullmatch(r"h[1-6]", child.tag):
                continue
            if not re.fullmatch(r"\s*(?:abstract|초록|요약)\s*", text_of(child), re.I):
                continue
            paragraphs = []
            for sibling in parent.children[index + 1:]:
                if isinstance(sibling, Node) and re.fullmatch(r"h[1-6]", sibling.tag) and sibling.tag <= child.tag:
                    break
                paragraphs.append(sibling if isinstance(sibling, str) else text_of(sibling))
            abstract = clean_abstract(" ".join(paragraphs))
            if abstract:
                result.abstract, result.method = abstract, "html_heading"
                return result
    return result


def parse_pdf_abstract(data: bytes, title: str, doi: str | None) -> ParsedArticle:
    binary = shutil.which("pdftotext")
    if binary is None:
        raise RuntimeError("PDF text extractor unavailable: pdftotext")
    converted = subprocess.run([binary, "-f", "1", "-l", "2", "-enc", "UTF-8", "-", "-"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10, check=True)
    text = converted.stdout.decode("utf-8", errors="replace")
    header = re.search(r"(?im)^\s*(?:abstract|초록|요약)\s*[:—–-]?\s*", text)
    prefix = text[:header.start()] if header else text[:2000]
    normalized = normalize_title(prefix)
    verified = bool(normalize_title(title)) and normalize_title(title) in normalized
    if not verified or not header:
        return ParsedArticle(verified)
    body = text[header.end():]
    end = re.search(r"(?im)^\s*(?:(?:[1I]+[.\s]+)?Introduction|Keywords?|Index Terms|서론)\b", body)
    abstract = clean_abstract(body[:end.start()] if end else body[:6000])
    return ParsedArticle(verified, abstract, "pdf_text")
