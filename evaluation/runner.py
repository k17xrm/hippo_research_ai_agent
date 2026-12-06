"""Baseline runner that calls the existing PlannerAgent without changing it."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from agents.planner import PlannerAgent
from config.settings import Settings
from core.state import ResearchState
from evaluation.gold import load_gold_cases
from evaluation.models import PlannerRun
from llm.client import LLMCallRecord, create_llm_client


def _failure_type(error: Exception) -> str:
    message = str(error).lower()
    if "timed out" in message:
        return "model_timeout"
    if "invalid" in message:
        return "output_format_error"
    return "model_call_failure"


def _call_measurements(call: LLMCallRecord | None) -> dict:
    if call is None:
        return {}
    response = call.response or {}
    options = call.request.get("options", {})
    values = {
        "request_parameters": call.request,
        "raw_response": call.response,
        "temperature": options.get("temperature"),
        "input_tokens": response.get("prompt_eval_count"),
        "output_tokens": response.get("eval_count"),
    }
    for field, source in (
        ("model_total_duration_ms", "total_duration"),
        ("load_duration_ms", "load_duration"),
        ("prompt_eval_duration_ms", "prompt_eval_duration"),
        ("generation_duration_ms", "eval_duration"),
    ):
        value = response.get(source)
        values[field] = value / 1_000_000 if value is not None else None
    return values


async def execute_baseline(
    output_path: Path,
    repeats: int = 3,
    limit: int | None = None,
    *,
    case_ids: list[str] | None = None,
) -> list[PlannerRun]:
    """Append independent runs. Existing records are retained for offline re-evaluation."""
    if repeats < 1 or (limit is not None and limit < 1):
        raise ValueError("repeats and limit must be positive")
    if case_ids is not None and (not case_ids or len(set(case_ids)) != len(case_ids) or limit is not None):
        raise ValueError("case_ids must be nonempty, unique, and used without limit")
    settings = Settings.from_env()
    prompt_path = Path(__file__).parents[1] / "prompts" / "planner.md"
    prompt_sha256 = hashlib.sha256(prompt_path.read_bytes()).hexdigest()
    available = load_gold_cases()
    if case_ids is None:
        cases = available[:limit]
    else:
        by_id = {case.case_id: case for case in available}
        unknown = set(case_ids) - by_id.keys()
        if unknown:
            raise ValueError(f"Unknown case IDs: {sorted(unknown)}")
        cases = [by_id[case_id] for case_id in case_ids]
    records: list[PlannerRun] = []
    output_path.parent.mkdir(parents=True, exist_ok=True)
    # Round-robin repetitions preserve the fixed case order without grouping all
    # repetitions of one question into the same point in the model's warm state.
    for repeat_index in range(1, repeats + 1):
        for case in cases:
            started = datetime.now(timezone.utc)
            timer = time.perf_counter()
            state = ResearchState(user_query=case.research_topic)
            client = None
            plan = None
            error = None
            try:
                # A new client and PlannerAgent per run avoid state leakage between repetitions.
                client = create_llm_client(settings)
                plan = await PlannerAgent(client).run(case.research_topic, state)
            except Exception as exc:
                error = exc
            latency_ms = (time.perf_counter() - timer) * 1000
            call = getattr(client, "last_call", None)
            actual_prompt = next(
                (message["content"] for message in call.request.get("messages", []) if message["role"] == "system"),
                None,
            ) if call else None
            record = PlannerRun(
                record_version=2, case_id=case.case_id, research_topic=case.research_topic,
                difficulty=case.difficulty, repeat_index=repeat_index, started_at=started,
                completed_at=datetime.now(timezone.utc), success=error is None,
                plan=plan.model_dump() if plan is not None else None,
                task_count=len(plan.tasks) if plan is not None else None,
                error_type=(call.error_type if call and call.error_type else _failure_type(error)) if error else None,
                error_message=str(error) if error else None, latency_ms=latency_ms,
                model_provider=call.provider if call else settings.llm_provider,
                model_id=call.request["model"] if call else settings.llm_model,
                model_host=call.host if call else settings.llm_host,
                timeout_seconds=call.timeout_seconds if call else settings.llm_timeout,
                retry_count=0,
                prompt_sha256=hashlib.sha256(actual_prompt.encode()).hexdigest() if actual_prompt is not None else prompt_sha256,
                prompt_path=str(prompt_path), **_call_measurements(call),
            )
            records.append(record)
            # Persist each attempt so a later server failure or interruption cannot
            # discard completed runs; reporting can be rerun offline from this JSONL.
            with output_path.open("a", encoding="utf-8") as handle:
                handle.write(record.model_dump_json() + "\n")
            print(
                f"{case.case_id} repeat {repeat_index}/{repeats}: "
                f"{'success' if record.success else record.error_type} ({record.latency_ms / 1000:.2f}s)",
                flush=True,
            )
    return records


def load_runs(path: Path) -> list[PlannerRun]:
    if not path.exists():
        return []
    return [PlannerRun.model_validate(json.loads(line)) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

