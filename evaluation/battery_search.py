"""Replay the battery pilot against a fixed local corpus and optional assessment records."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from agents.search import SearchAgent
from config.settings import Settings
from llm.search import OllamaSearchQueryGenerator
from llm.search_relevance import OllamaRelevanceAssessor
from schemas.paper import Paper, SearchAttempt
from schemas.relevance import RelevanceLabel
from schemas.research import ResearchPlan
from schemas.search import SearchQueryPlan
from tools.base import PaperSearchProvider
from tools.search_availability import summarize_availability

DATA = Path(__file__).parent / "data" / "battery_pilot_v1"


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_json(path: Path, data: dict) -> None:
    with path.open("x", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)
        file.write("\n")


def terms(text: str) -> set[str]:
    return set(re.findall("[a-z0-9]+", text.casefold())) - {
        "a", "an", "and", "for", "in", "of", "on", "the", "to", "using", "with",
    }


class FixedCorpus(PaperSearchProvider):
    name = "fixed_corpus"

    def __init__(self, data_dir: Path | None = None) -> None:
        self.rows = read_jsonl((data_dir or DATA) / "inputs" / "search_corpus.jsonl")
        self.matches: list[dict] = []

    async def search(self, query: str, limit: int) -> list[Paper]:
        query_terms = terms(query)
        matches = []
        for row in self.rows:
            document_terms = terms(f"{row['title']} {row['search_text']}")
            overlap = len(query_terms & document_terms)
            if overlap:
                matches.append((overlap, row))
        matches.sort(key=lambda item: -item[0])
        papers = []
        for _, row in matches[:limit]:
            identifier = row["identifier"]
            arxiv_id = identifier.removeprefix("arxiv:") if identifier.startswith("arxiv:") else None
            papers.append(Paper(
                source="arxiv" if arxiv_id else "crossref", source_id=row["paper_id"],
                title=row["title"], abstract=row["search_text"], year=row["year"],
                doi=identifier if arxiv_id is None else None, arxiv_id=arxiv_id,
                url=row["source_url"], search_query=query,
            ))
        self.matches.append({"query": query, "paper_ids": [paper.source_id for paper in papers]})
        return papers


async def capture_queries(planner_run: Path, output: Path, settings: Settings, data_dir: Path | None = None) -> None:
    run, = read_jsonl(planner_run)
    fixed = ResearchPlan.model_validate_json(((data_dir or DATA) / "inputs" / "search_plan.json").read_text(encoding="utf-8"))
    with output.open("x", encoding="utf-8") as file:
        for label, plan in (("fixed", fixed), ("generated", run["plan"])):
            generator = OllamaSearchQueryGenerator(settings)
            queries, error = None, None
            try:
                queries = await generator.generate(ResearchPlan.model_validate(plan))
            except (RuntimeError, ValueError) as exc:
                error = str(exc)
            calls = [asdict(call) for call in generator.call_history]
            record = {"label": label, "query_plan": queries.model_dump(mode="json") if queries else None,
                      "error": error, "calls": calls}
            file.write(json.dumps(record, ensure_ascii=False) + "\n")
            file.flush()
            print(f"{label}: {'queries ready' if queries else error}", flush=True)


def request_key(request: dict) -> str:
    return json.dumps(request, sort_keys=True, ensure_ascii=False)


def task_label(paper: dict, task_id: str) -> RelevanceLabel:
    """Read this task's verdict, retaining compatibility with single-review legacy records."""
    reviews = paper.get("relevance", [])
    matching = [review for review in reviews if review.get("task_id") == task_id]
    if len(matching) > 1:
        raise ValueError(f"Duplicate relevance reviews for {task_id}.")
    if matching:
        return RelevanceLabel(matching[0]["label"])
    if len(reviews) == 1 and "task_id" not in reviews[0]:
        return RelevanceLabel(reviews[0]["label"])
    return RelevanceLabel.UNASSESSED


def reference_paper_id(paper: dict, identifiers: dict[tuple[str, str], str], known_ids: set[str]) -> str:
    """Match stable DOI/arXiv metadata before provider-local IDs."""
    matches = set()
    if paper.get("doi"):
        identifier = identifiers.get(("doi", Paper.normalize_doi(paper["doi"])))
        if identifier:
            matches.add(identifier)
    if paper.get("arxiv_id"):
        identifier = identifiers.get(("arxiv", re.sub(r"v\d+$", "", paper["arxiv_id"])))
        if identifier:
            matches.add(identifier)
    if paper["source_id"] in known_ids:
        matches.add(paper["source_id"])
    if len(matches) > 1:
        raise ValueError("Paper IDs and DOI/arXiv metadata refer to different reference papers.")
    return next(iter(matches), paper["source_id"])


async def rank(
    query_file: Path, output: Path, settings: Settings, replay: Path | None,
    replay_grounding: bool, per_query_limit: int = 10, refresh_missing_grounding: bool = False,
    data_dir: Path | None = None,
) -> None:
    from ollama import AsyncClient, ChatResponse

    plan = ResearchPlan.model_validate_json(((data_dir or DATA) / "inputs" / "search_plan.json").read_text(encoding="utf-8"))
    fixed = next(row for row in read_jsonl(query_file) if row["label"] == "fixed")
    queries = SearchQueryPlan.model_validate(fixed["query_plan"])
    queries_by_id = {row.task_id: row.queries for row in queries.tasks}
    if queries_by_id.keys() != {task.id for task in plan.tasks}:
        raise ValueError("Query plan and fixed research plan have different task IDs.")

    prior = {}
    if replay is not None:
        for row in read_jsonl(replay):
            for call in row["search"]["relevance_calls"]:
                if (call["stage"] == "assessment" or replay_grounding) and call["response"] is not None:
                    prior[request_key(call["request"])] = call["response"]

    class ReplayClient(AsyncClient):
        async def chat(self, **request):
            if replay_grounding or "decisions" in request["format"]["properties"]:
                key = request_key(request)
                if key in prior:
                    return ChatResponse.model_validate(prior[key])
                if not refresh_missing_grounding or "reviews" not in request["format"]["properties"]:
                    raise RuntimeError("No recorded response for this exact request.")
            return await super().chat(**request)

    with output.open("x", encoding="utf-8") as file, patch(
        "ollama.AsyncClient", ReplayClient if replay is not None else AsyncClient
    ):
        for task in plan.tasks:
            provider = FixedCorpus(data_dir)
            search = SearchAgent(providers=[provider], relevance_assessor=OllamaRelevanceAssessor(settings))
            result = await search.run(task, limit_per_source=per_query_limit, queries=queries_by_id[task.id],
                                      research_query=plan.original_query)
            record = {"task_id": task.id, "candidates_by_query": provider.matches,
                      "search": result.model_dump(mode="json")}
            file.write(json.dumps(record, ensure_ascii=False) + "\n")
            file.flush()
            print(task.id, Counter(paper.relevance_label.value for paper in result.papers), flush=True)


def score(ranks: Path, output: Path, data_dir: Path | None = None) -> None:
    data_dir = data_dir or DATA
    gold = json.loads((data_dir / "search_gold.json").read_text(encoding="utf-8"))
    labels = {axis["axis_id"]: axis for axis in gold["axes"]}
    corpus_path = data_dir / "inputs" / "search_corpus.jsonl"
    corpus = {paper["paper_id"]: paper for paper in read_jsonl(corpus_path)} if corpus_path.exists() else {}
    identifiers = {}
    for paper_id, paper in corpus.items():
        identifier = paper["identifier"]
        key = ("arxiv", re.sub(r"v\d+$", "", identifier.removeprefix("arxiv:"))) if identifier.startswith("arxiv:") else ("doi", Paper.normalize_doi(identifier))
        if key in identifiers and identifiers[key] != paper_id:
            raise ValueError("Reference corpus assigns one stable identifier to multiple papers.")
        identifiers[key] = paper_id
    rows = []
    all_attempts = []
    for row in read_jsonl(ranks):
        axis = labels[row["task_id"]]
        key = set(axis["key_paper_ids"])
        relevant = set(axis["relevant_paper_ids"])
        search = row["search"]
        papers = [
            {**paper, "source_id": reference_paper_id(paper, identifiers, set(corpus))}
            for paper in search["papers"]
        ]
        found = {paper["source_id"] for paper in papers}
        assessed = {}
        for paper in papers:
            # The saved ranking already follows deduplication; a repeated row must
            # not overwrite the first occurrence's task-specific verdict.
            assessed.setdefault(paper["source_id"], task_label(paper, row["task_id"]))
        top_ids = [paper_id for paper_id in assessed if assessed[paper_id] != RelevanceLabel.EXCLUDED][:10]
        top = set(top_ids)
        direct = {paper_id for paper_id, label in assessed.items() if label == RelevanceLabel.DIRECT}
        errors = Counter(
            f"{call['stage']}:{call['error_type']}" for call in search["relevance_calls"] if call["error_type"]
        )
        attempts = [SearchAttempt.model_validate(item) for item in search.get("attempts", [])]
        all_attempts.extend(attempts)
        identity_mismatches = []
        for paper in papers:
            reference = corpus.get(paper["source_id"])
            if reference is None:
                continue
            identifier = reference["identifier"]
            if identifier.startswith("arxiv:"):
                observed = paper.get("arxiv_id")
                expected = identifier.removeprefix("arxiv:")
                matches = observed is not None and re.sub(r"v\d+$", "", observed) == expected
            else:
                observed = paper.get("doi")
                matches = observed is not None and Paper.normalize_doi(observed) == Paper.normalize_doi(identifier)
            if not matches:
                identity_mismatches.append(paper["source_id"])
        unjudged = sorted(top - set(corpus)) if corpus else []
        rows.append({
            "axis_id": axis["axis_id"], "key_count": len(key), "candidate_count": len(found),
            "relevant_count": len(relevant),
            "max_possible_precision_at_10": min(len(relevant), 10) / 10,
            "candidate_key_hits": len(found & key), "key_missing_before_ranking": sorted(key - found),
            "key_lost_at_top_10": sorted((key & found) - top),
            "recall_at_10": len(top & key) / len(key),
            "precision_at_10": len(top & relevant) / 10,
            "top_ids": top_ids,
            "labels": assessed, "unassessed": sum(label == RelevanceLabel.UNASSESSED for label in assessed.values()),
            "assessed_count": sum(label != RelevanceLabel.UNASSESSED for label in assessed.values()),
            "abstract_count": sum(bool(paper.get("abstract", "").strip()) for paper in papers if paper.get("abstract")),
            "duplicate_record_count": len(papers) - len(found),
            "identity_checked_count": sum(paper["source_id"] in corpus for paper in papers),
            "identity_mismatches": identity_mismatches,
            "unjudged_top_ids": unjudged,
            "direct_precision": len(direct & relevant) / len(direct) if direct else None,
            "key_direct_recall": len(direct & key) / len(key),
            "availability": [item.model_dump(mode="json") for item in summarize_availability(attempts)],
            "relevant_direct": sorted(direct & relevant), "other_direct": sorted(direct - relevant),
            "call_errors": errors, "relevance_errors": search["relevance_errors"],
        })
    count = len(rows)
    precision_ceiling = sum(row["max_possible_precision_at_10"] for row in rows) / count if count else None
    recall = sum(row["recall_at_10"] for row in rows) / count if count else None
    precision = sum(row["precision_at_10"] for row in rows) / count if count else None
    complete = count == len(labels) and {row["axis_id"] for row in rows} == set(labels)
    unresolved = any(row["unjudged_top_ids"] or row["identity_mismatches"] for row in rows)
    total = sum(row["candidate_count"] for row in rows)
    assessed_count = sum(row["assessed_count"] for row in rows)
    direct_count = sum(len(row["relevant_direct"]) + len(row["other_direct"]) for row in rows)
    direct_correct = sum(len(row["relevant_direct"]) for row in rows)
    write_json(output, {
        "gold_status": gold["gold_status"], "scored_axes": count, "axes": rows,
        "macro_recall_at_10": recall,
        "macro_precision_at_10": precision,
        "max_possible_macro_precision_at_10": precision_ceiling,
        "diagnostics": {
            "candidate_task_pairs": total,
            "assessed_count": assessed_count,
            "assessment_completion_rate": assessed_count / total if total else None,
            "direct_count": direct_count,
            "direct_correct": direct_correct,
            "direct_precision": direct_correct / direct_count if direct_count else None,
            "key_direct_hits": sum(len(set(row["relevant_direct"]) & set(labels[row["axis_id"]]["key_paper_ids"])) for row in rows),
            "key_reference_pairs": sum(row["key_count"] for row in rows),
            "duplicate_record_count": sum(row["duplicate_record_count"] for row in rows),
            "identity_checked_count": sum(row["identity_checked_count"] for row in rows),
            "identity_mismatch_count": sum(len(row["identity_mismatches"]) for row in rows),
            "availability": [item.model_dump(mode="json") for item in summarize_availability(all_attempts)],
        },
        "first_gate": {
            "evaluated_all_axes": complete,
            "recall_threshold": 0.8,
            "precision_threshold": 0.7,
            "recall_met": recall >= 0.8 if recall is not None else None,
            "precision_met": precision >= 0.7 if precision is not None else None,
            "status": "not_evaluable" if not complete or unresolved or precision_ceiling is None or precision_ceiling < 0.7
                      else "provisional_pass" if recall >= 0.8 and precision >= 0.7
                      else "below_threshold",
            "reason": "Every reference axis must be evaluated exactly once." if not complete
                      else "Unjudged top results or reference identity mismatches need review." if unresolved
                      else "The fixed corpus cannot reach Precision@10 >= 0.7."
                      if precision_ceiling is not None and precision_ceiling < 0.7
                      else "Scores use provisional relevance labels.",
        },
    })


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command, input_name in (("queries", "planner"), ("rank", "queries"), ("score", "ranks")):
        subparser = subparsers.add_parser(command)
        subparser.add_argument(input_name, type=Path)
        subparser.add_argument("output", type=Path)
        subparser.add_argument("--data-dir", type=Path, help="Use a separately versioned fixed corpus and gold labels")
        if command == "rank":
            subparser.add_argument("--replay-assessment", type=Path)
            subparser.add_argument("--replay-grounding", action="store_true", help="also reuse the recorded second-pass responses")
            subparser.add_argument("--refresh-missing-grounding", action="store_true",
                                   help="call the model only for new second-pass requests")
            subparser.add_argument("--per-query-limit", type=int, default=10)
    args = parser.parse_args()
    if args.command == "queries":
        asyncio.run(capture_queries(args.planner, args.output, Settings.from_env(), args.data_dir))
    elif args.command == "rank":
        if args.replay_grounding and args.replay_assessment is None:
            parser.error("--replay-grounding requires --replay-assessment")
        if args.refresh_missing_grounding and not args.replay_grounding:
            parser.error("--refresh-missing-grounding requires --replay-grounding")
        asyncio.run(rank(args.queries, args.output, Settings.from_env(), args.replay_assessment,
                         args.replay_grounding, args.per_query_limit, args.refresh_missing_grounding, args.data_dir))
    else:
        score(args.ranks, args.output, args.data_dir)


if __name__ == "__main__":
    main()
