"""Read page-indexed text from a local PDF with Poppler."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import subprocess


class PaperReadError(RuntimeError):
    pass


@dataclass(frozen=True)
class PaperDocument:
    sha256: str
    pages: tuple[str, ...]
    reading_order: tuple[str, ...] = ()
    raw_order: tuple[str, ...] = ()


def _extract_pages(source: bytes, *, layout: bool, raw: bool = False) -> tuple[str, ...]:
    options = ["-raw"] if raw else (["-layout"] if layout else [])
    try:
        process = subprocess.run(
            ["pdftotext", *options, "-enc", "UTF-8", "-", "-"],
            input=source, capture_output=True, timeout=30, check=True,
        )
    except FileNotFoundError as exc:
        raise PaperReadError("PDF 추출에 Poppler의 pdftotext가 필요합니다.") from exc
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise PaperReadError("PDF 텍스트를 추출하지 못했습니다.") from exc
    pages = process.stdout.decode("utf-8", errors="replace").split("\f")
    if pages and not pages[-1]:
        pages.pop()
    return tuple(page.strip() for page in pages)


def read_pdf(path: Path) -> PaperDocument:
    try:
        source = path.read_bytes()
    except OSError as exc:
        raise PaperReadError(f"PDF를 읽을 수 없습니다. {exc.strerror}") from exc
    if b"%PDF-" not in source[:1024]:
        raise PaperReadError("PDF 형식을 확인할 수 없습니다.")
    pages = _extract_pages(source, layout=True)
    if not any(pages):
        raise PaperReadError("읽을 수 있는 텍스트가 없습니다.")
    try:
        reading_order = _extract_pages(source, layout=False)
    except PaperReadError:
        reading_order = ()
    try:
        raw_order = _extract_pages(source, layout=False, raw=True)
    except PaperReadError:
        raw_order = ()
    return PaperDocument(sha256(source).hexdigest(), pages,
                         reading_order if len(reading_order) == len(pages) else (),
                         raw_order if len(raw_order) == len(pages) else ())
