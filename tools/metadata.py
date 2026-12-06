"""Small metadata parsers shared by paper-search adapters."""

from datetime import date
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def plain_text(value: str | None) -> str | None:
    if not value:
        return None
    parser = _Text()
    parser.feed(value)
    return " ".join(" ".join(parser.parts).split()) or None


def public_url(value: str | None) -> str | None:
    if not value:
        return None
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    query = [(k, v) for k, v in parse_qsl(parsed.query) if k.casefold() not in {"apikey", "api_key", "key", "token"}]
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), parsed.fragment))


def iso_date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except (ValueError, TypeError):
        return None


def crossref_date(item: dict) -> tuple[int | None, date | None]:
    for field in ("published", "published-online", "published-print", "issued"):
        parts = (item.get(field) or {}).get("date-parts") or []
        if not parts or not parts[0]:
            continue
        values = parts[0]
        try:
            year = int(values[0])
            day = date(*map(int, values[:3])) if len(values) >= 3 else None
            return year, day
        except (ValueError, TypeError):
            continue
    return None, None
