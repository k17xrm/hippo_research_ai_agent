"""Expand candidates through SearchAgent while replaying existing paper judgments."""

import asyncio
import json
from pathlib import Path

from agents.search import SearchAgent
from evaluation.battery_search import DATA, FixedCorpus, read_jsonl, score
from llm.search_relevance import RelevanceAssessment, unassessed
from schemas.relevance import PaperRelevance
from schemas.research import ResearchPlan


RESULTS = Path(__file__).resolve().parent
BASELINE = RESULTS.parent / "battery_search_grounding_recall_2026-11-25" / "search_span.jsonl"
QUERIES = RESULTS.parent / "battery_planner_search_pilot_2026-11-25" / "search_queries.jsonl"


def reviews(row: dict | None) -> dict:
    if row is None:
        return {}
    return {paper["source_id"]: [PaperRelevance.model_validate(item) for item in paper["relevance"]]
            for paper in row["search"]["papers"]}


class FixedReviews:
    def __init__(self, stored: dict):
        self.stored = stored

    async def assess(self, topic, task, papers, filters):
        checked = [
            paper.model_copy(update={"relevance": self.stored[paper.source_id]})
            if paper.source_id in self.stored
            else unassessed(paper, task.id, "이 비교에서 새로 발견해 판정을 보류했습니다.")
            for paper in papers
        ]
        return RelevanceAssessment(checked)


async def run() -> None:
    before = {row["task_id"]: row for row in read_jsonl(BASELINE)}
    # These were the two completed axes used to annotate new candidates for this comparison.
    fresh = {row["task_id"]: row for row in read_jsonl(RESULTS / "search_depth12.jsonl")[:2]}
    query_plan = next(row["query_plan"] for row in read_jsonl(QUERIES) if row["label"] == "fixed")
    queries = {item["task_id"]: item["queries"] for item in query_plan["tasks"]}
    plan = ResearchPlan.model_validate_json((DATA / "inputs" / "search_plan.json").read_text())
    output = RESULTS / "search_depth12_frozen_reviews.jsonl"
    with output.open("x", encoding="utf-8") as file:
        for task in plan.tasks:
            old = reviews(before[task.id])
            live = reviews(fresh.get(task.id))
            stored = {**live, **old}
            corpus = FixedCorpus()
            agent = SearchAgent([corpus], relevance_assessor=FixedReviews(stored), candidate_limit=12)
            result = await agent.run(task, queries=queries[task.id], research_query=plan.original_query)
            ids = {paper.source_id for paper in result.papers}
            if not old.keys() <= ids:
                raise ValueError(f"Original candidate set changed in {task.id}.")
            file.write(json.dumps({
                "task_id": task.id, "candidates_by_query": corpus.matches,
                "new_candidate_ids": sorted(ids - old.keys()),
                "new_candidates_with_no_live_review": sorted(ids - stored.keys()),
                "search": result.model_dump(mode="json"),
            }, ensure_ascii=False) + "\n")
    score(output, RESULTS / "search_score12_frozen_reviews.json")


if __name__ == "__main__":
    asyncio.run(run())
