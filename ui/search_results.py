"""Presentation helpers for Search results only."""

from schemas.relevance import RelevanceLabel

LABELS = {RelevanceLabel.DIRECT: '직접 관련', RelevanceLabel.BACKGROUND: '배경', RelevanceLabel.UNASSESSED: '미검토', RelevanceLabel.EXCLUDED: '제외'}


def visible_papers(papers):
    return [paper for paper in papers if paper.relevance_label is not RelevanceLabel.EXCLUDED]


def relevance_summary(papers) -> str:
    labels = ' | '.join(f'{label}: {sum(paper.relevance_label is key for paper in papers)}' for key, label in LABELS.items())
    stats = review_statistics(papers)
    return labels + f"\n초록 확보: {stats['abstracts']}/{stats['total']} | 판정 완료: {stats['assessed']}/{stats['total']} | 직접 관련 후보: {stats['direct']}/{stats['total']} (정확도 지표 아님)"


def review_statistics(papers) -> dict:
    total = len(papers)
    abstracts = sum(bool(paper.abstract and paper.abstract.strip()) for paper in papers)
    assessed = sum(paper.relevance_label is not RelevanceLabel.UNASSESSED for paper in papers)
    direct = sum(paper.relevance_label is RelevanceLabel.DIRECT for paper in papers)
    return {'total': total, 'abstracts': abstracts, 'assessed': assessed, 'direct': direct,
            'abstract_rate': abstracts / total if total else None,
            'assessment_rate': assessed / total if total else None,
            'direct_share': direct / total if total else None}


def review_text(paper) -> str:
    return '; '.join(f'{review.task_id}: {LABELS[review.label]} — {review.reason}' for review in paper.relevance) or '미검토'


def availability_lines(state) -> list[str]:
    lines = []
    for row in state.search_availability:
        rate = f'{row.success_rate:.0%}' if row.success_rate is not None else '요청 없음'
        lines.append(f'API {row.source}: 정상 응답 {row.successes}/{row.requests} ({rate}), 정상 0건 {row.empty_responses}, 실패 {row.failures}, 대기 중 생략 {row.skipped}; {row.error_counts}')
    return lines


def filter_text(result) -> str:
    filters = result.filters
    if filters.start_date or filters.end_date:
        return f'기간: {filters.start_date or "제한 없음"} ~ {filters.end_date or "제한 없음"}'
    return '기간 제한 없음'
