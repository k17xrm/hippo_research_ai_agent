"""Check archived PDF findings with the current page reader, without a model call."""

import json
from pathlib import Path

from agents.analyst import evidence_warnings, page_groups
from schemas.analysis import PaperAnalysis
from tools.paper_reader import read_pdf


ROOT = Path(__file__).resolve().parent


def check(path: Path) -> dict:
    result = PaperAnalysis.model_validate(json.loads(path.read_text(encoding="utf-8"))[0])
    document = read_pdf(Path(result.path))
    if document.sha256 != result.sha256:
        raise ValueError(f"The recorded source PDF changed for {result.paper_id}.")
    layout = [p for group in page_groups(document.pages) for p in group]
    allowed = {p["page"] for p in layout}
    text_order = [p for group in page_groups(document.reading_order) for p in group if p["page"] in allowed]
    checked = []
    for finding in result.findings:
        warnings = evidence_warnings(finding, layout + text_order)
        checked.append({"id": finding.id, "kind": finding.kind, "claim": finding.claim,
                        "measurement": finding.measurement.model_dump(mode="json") if finding.measurement else None,
                        "pages": [e.page for e in finding.evidence],
                        "previous_status": finding.status, "warnings": warnings})
    return {"paper_id": result.paper_id, "page_count": len(document.pages), "model_calls": len(result.calls),
            "before": sum(f.status == "evidence_matched" for f in result.findings),
            "after": sum(not f["warnings"] for f in checked), "findings": checked}


def run() -> None:
    results = [check(ROOT / f"analysis_{paper_id}.json") for paper_id in ("P04", "P01", "P05")]
    with (ROOT / "analysis_evidence_check.json").open("x", encoding="utf-8") as output:
        json.dump(results, output, ensure_ascii=False, indent=2)
        output.write("\n")


if __name__ == "__main__":
    run()
