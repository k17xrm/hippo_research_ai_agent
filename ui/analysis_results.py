"""Plain text Analysis results for terminal interfaces."""

from core.state import ResearchState


def analysis_lines(state: ResearchState) -> list[str]:
    lines = ["원문 분석 (Analysis)"]
    if not state.analysis_results:
        lines.append("분석 결과 없음 · 공개 PDF를 확보했는지 아래 상태에서 확인할 수 있습니다.")
    for source in state.analysis_sources:
        label = "PDF 확보" if source.status == "downloaded" else "PDF 미확보"
        lines.append(f"{label} · {source.title} · {source.detail}")
    for result in state.analysis_results:
        label = {"complete": "완료", "partial": "일부 확인", "unavailable": "분석 실패"}[result.status]
        lines.append(f"{label} · {result.paper_id}")
        for finding in [f for f in result.findings if f.status == "evidence_matched"][:8]:
            pages = ", ".join(str(page) for page in dict.fromkeys(e.page for e in finding.evidence))
            lines.append(f"{finding.kind} · {finding.claim} (PDF {pages}쪽)")
        unchecked = [f for f in result.findings if f.status == "unverified"]
        if unchecked:
            lines.append(f"근거 미확인 {len(unchecked)}건 · 확인된 결과 목록에서 제외")
        if result.unverified_kinds:
            lines.append("확인한 근거가 없는 항목 · " + ", ".join(result.unverified_kinds))
        lines.extend(result.warnings)
    return lines


def critic_lines(state: ResearchState) -> list[str]:
    if not state.critic_results and not state.critic_warnings:
        return []
    lines = ["Critic 원문 검토"]
    labels = {"pass": "통과", "reanalyze": "재분석 제안", "search_again": "재검색 제안", "defer": "판단 보류"}
    for result in state.critic_results:
        lines.append(result.case_id)
        for verdict in result.verdicts:
            lines.append(f"{verdict.claim_id} · {labels[verdict.action]} · {verdict.reason}")
        lines.extend(result.warnings)
    lines.extend(state.critic_warnings)
    return lines
