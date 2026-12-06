"""Deterministic checks and review-aware Planner metrics.

Semantic matches are triage suggestions only. Confirmed scores require approved
gold plus a human review record, so provisional data is never reported as truth.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from itertools import combinations
from typing import Any

from pydantic import ValidationError

from evaluation.models import CriterionVerdict, DomainReview, GoldCase, GoldStatus, PairReview, TaskReview, Verdict
from schemas.research import ResearchPlan


STOP_WORDS = {
    "the", "and", "for", "with", "using", "study", "research", "analysis", "of", "to",
    "및", "과", "와", "을", "를", "에", "의", "연구", "분석", "기반", "활용", "방법",
}


def tokens(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[A-Za-z0-9가-힣]+", text.lower())
        if len(token) > 1 and token not in STOP_WORDS
    }


def task_text(task: dict[str, Any]) -> str:
    return f"{task.get('title', '')} {task.get('objective', '')}"


def validate_output(payload: dict[str, Any] | None) -> dict[str, Any]:
    """Check the current ResearchPlan contract and record actionable failure codes."""
    if payload is None:
        return {"valid": False, "errors": ["no_output"]}
    try:
        ResearchPlan.model_validate(payload)
    except ValidationError as exc:
        errors = []
        for error in exc.errors():
            location = ".".join(str(item) for item in error["loc"])
            errors.append(f"{location}:{error['type']}")
        return {"valid": False, "errors": errors}

    tasks = payload["tasks"]
    dependency_supported = any("dependencies" in task for task in tasks)
    return {
        "valid": True,
        "errors": [],
        "task_count": len(tasks),
        "dependency_status": "not_evaluable" if not dependency_supported else "unsupported_schema",
    }


def validate_raw_output(response: dict[str, Any] | None) -> dict[str, Any]:
    """Check the response before Qwen normalization; legacy missing raw data is unknown."""
    if response is None:
        return {"valid": None, "errors": ["raw_response_unavailable"]}
    raw = (response.get("message") or {}).get("content") or ""
    try:
        ResearchPlan.model_validate_json(raw, strict=True)
        payload = json.loads(raw)
        if set(payload) != {"original_query", "research_goal", "tasks"}:
            return {"valid": False, "errors": ["unexpected_top_level_fields"]}
        if any(set(task) != {"id", "title", "objective"} for task in payload["tasks"]):
            return {"valid": False, "errors": ["unexpected_task_fields"]}
    except (ValidationError, ValueError, TypeError):
        return {"valid": False, "errors": ["raw_research_plan_schema_error"]}
    return {"valid": True, "errors": []}


def suggested_domain_matches(case: GoldCase, plan: dict[str, Any]) -> list[dict[str, Any]]:
    """Conservative lexical candidate matches for a human to confirm or correct."""
    results = []
    for domain in case.required_research_domains:
        phrases = [domain.name, *domain.aliases]
        matched_task_ids = []
        evidence = []
        for task in plan.get("tasks", []):
            text = task_text(task).lower()
            hits = [phrase for phrase in phrases if phrase.lower() in text]
            phrase_tokens = set().union(*(tokens(phrase) for phrase in phrases))
            overlap = phrase_tokens & tokens(text)
            if hits or (phrase_tokens and len(overlap) >= min(2, len(phrase_tokens))):
                matched_task_ids.append(str(task.get("id", "")))
                evidence.append({"task_id": task.get("id"), "hits": hits, "token_overlap": sorted(overlap)})
        results.append({"domain_id": domain.id, "suggested_task_ids": matched_task_ids, "evidence": evidence})
    return results


def domain_recall(case: GoldCase, run_id: str, plan: dict[str, Any], reviews: list[DomainReview]) -> dict[str, Any]:
    relevant = [review for review in reviews if review.case_id == case.case_id and review.run_id == run_id]
    by_domain = {review.domain_id: review for review in relevant}
    suggestions = suggested_domain_matches(case, plan)
    required_ids = {domain.id for domain in case.required_research_domains}
    confirmed = case.gold_status is GoldStatus.APPROVED and all(
        domain_id in by_domain and by_domain[domain_id].verdict in {Verdict.MATCHED, Verdict.MISSED}
        for domain_id in required_ids
    )
    if not confirmed:
        return {
            "status": "provisional_or_unreviewed",
            "recall": None,
            "matched_domains": [],
            "missed_domains": [],
            "suggestions": suggestions,
        }
    matched = [domain.id for domain in case.required_research_domains if by_domain[domain.id].verdict is Verdict.MATCHED]
    missed = [domain.id for domain in case.required_research_domains if domain.id not in matched]
    return {
        "status": "confirmed",
        "recall": len(matched) / len(case.required_research_domains),
        "matched_domains": matched,
        "missed_domains": missed,
        "suggestions": suggestions,
    }


def task_validity_checks(case: GoldCase, plan: dict[str, Any]) -> list[dict[str, Any]]:
    """Rule-based screening; semantic relevance remains explicitly unassessed."""
    domain_terms = set().union(*(tokens(domain.name) for domain in case.required_research_domains))
    question_verbs = {"compare", "identify", "analyze", "investigate", "define", "evaluate", "조사", "분석", "비교", "정의", "파악", "평가"}
    results = []
    for task in plan.get("tasks", []):
        body = task_text(task)
        body_tokens = tokens(body)
        objective = str(task.get("objective", ""))
        results.append({
            "task_id": task.get("id"),
            "related_to_topic": "not_assessed",
            "research_question_defined": len(tokens(objective)) >= 4 and bool(body_tokens & question_verbs),
            "searchable": len(body_tokens) >= 4,
            "keywords_or_scope_definable": bool(body_tokens & (domain_terms | tokens(case.research_topic))),
            "expected_output_and_done_condition": "not_assessed",
            "screening_note": "Semantic relevance and completion conditions require reviewer confirmation.",
        })
    return results


TASK_VALIDITY_CRITERIA = (
    "related_to_topic",
    "research_question_defined",
    "searchable",
    "keywords_or_scope_definable",
    "expected_output_and_done_condition",
)


def task_validity(case: GoldCase, run_id: str, plan: dict[str, Any], reviews: list[TaskReview]) -> dict[str, Any]:
    """Score only fully human-reviewed tasks; rule checks remain separate triage."""
    review_map = {review.task_id: review for review in reviews if review.case_id == case.case_id and review.run_id == run_id}
    results = []
    for task in plan.get("tasks", []):
        task_id = str(task.get("id", ""))
        review = review_map.get(task_id)
        if review is None:
            results.append({"task_id": task_id, "status": "unreviewed", "score": None})
            continue
        verdicts = {criterion: getattr(review, criterion) for criterion in TASK_VALIDITY_CRITERIA}
        if any(verdict is CriterionVerdict.NOT_ASSESSED for verdict in verdicts.values()):
            results.append({"task_id": task_id, "status": "not_evaluable", "score": None, "criteria": {key: value.value for key, value in verdicts.items()}})
            continue
        passed = sum(verdict is CriterionVerdict.PASS for verdict in verdicts.values())
        results.append({"task_id": task_id, "status": "confirmed", "score": passed / len(TASK_VALIDITY_CRITERIA), "criteria": {key: value.value for key, value in verdicts.items()}})
    confirmed = [result["score"] for result in results if result["score"] is not None]
    complete = bool(results) and len(confirmed) == len(results)
    partial_score = sum(confirmed) / len(confirmed) if confirmed else None
    return {"status": "confirmed" if complete else "partial_or_unreviewed", "score": partial_score if complete else None, "partial_score": partial_score if not complete else None, "confirmed_task_count": len(confirmed), "task_count": len(results), "tasks": results}


def redundancy_candidates(plan: dict[str, Any], threshold: float = 0.70) -> list[dict[str, Any]]:
    """Flag only high lexical overlap; a reviewer decides duplicate vs distinct."""
    candidates = []
    for first, second in combinations(plan.get("tasks", []), 2):
        first_tokens, second_tokens = tokens(task_text(first)), tokens(task_text(second))
        similarity = len(first_tokens & second_tokens) / len(first_tokens | second_tokens) if first_tokens | second_tokens else 0.0
        if similarity >= threshold:
            candidates.append({"task_id_a": first.get("id"), "task_id_b": second.get("id"), "jaccard": round(similarity, 3)})
    return candidates


def redundancy_rate(case_id: str, run_id: str, plan: dict[str, Any], reviews: list[PairReview]) -> dict[str, Any]:
    task_ids = [str(task.get("id")) for task in plan.get("tasks", [])]
    pairs = list(combinations(sorted(task_ids), 2))
    review_map = {
        tuple(sorted((review.task_id_a, review.task_id_b))): review
        for review in reviews
        if review.case_id == case_id and review.run_id == run_id
    }
    reviewed = [review_map[pair] for pair in pairs if pair in review_map and review_map[pair].verdict in {Verdict.DUPLICATE, Verdict.DISTINCT}]
    duplicates = [review for review in reviewed if review.verdict is Verdict.DUPLICATE]
    complete = bool(pairs) and len(reviewed) == len(pairs)
    partial_rate = len(duplicates) / len(reviewed) if reviewed else None
    return {
        "status": "confirmed" if complete else "unreviewed",
        "rate": partial_rate if complete else None,
        "partial_rate": partial_rate if not complete else None,
        "reviewed_pair_count": len(reviewed),
        "all_pair_count": len(pairs),
        "candidates": redundancy_candidates(plan),
    }


def failure_categories(run: dict[str, Any], output: dict[str, Any]) -> list[str]:
    if not run.get("success"):
        if run.get("error_type") in {"model_timeout", "output_format_error", "model_call_failure"}:
            return [run["error_type"]]
        error = (run.get("error_message") or "").lower()
        if "timed out" in error:
            return ["model_timeout"]
        if "invalid" in error or "json" in error:
            return ["output_format_error"]
        return ["model_call_failure"]
    if not output["valid"]:
        return ["output_format_error"]
    return []


def aggregate_numbers(values: list[float | int | None]) -> dict[str, Any]:
    measured = [float(value) for value in values if value is not None]
    if not measured:
        return {"measured_count": 0, "unavailable_count": len(values), "mean": None, "min": None, "max": None, "p50": None, "p95": None, "total": None}
    ordered = sorted(measured)

    def percentile(fraction: float) -> float:
        position = (len(ordered) - 1) * fraction
        lower, upper = math.floor(position), math.ceil(position)
        return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)

    return {"measured_count": len(measured), "unavailable_count": len(values) - len(measured), "mean": sum(measured) / len(measured), "min": min(measured), "max": max(measured), "p50": percentile(0.5), "p95": percentile(0.95), "total": sum(measured)}


def plan_fingerprint(plan: dict[str, Any] | None) -> tuple[tuple[str, str], ...] | None:
    """Stable exact-output signature used only for repeat consistency reporting."""
    if not plan:
        return None
    return tuple((" ".join(str(task.get("title", "")).lower().split()), " ".join(str(task.get("objective", "")).lower().split())) for task in plan.get("tasks", []))

