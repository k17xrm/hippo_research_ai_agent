"""JSON, CSV, and Markdown reports for saved baseline runs."""

from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from evaluation.gold import load_domain_reviews, load_gold_cases, load_pair_reviews, load_task_reviews
from evaluation.metrics import aggregate_numbers, domain_recall, failure_categories, plan_fingerprint, redundancy_rate, task_validity, task_validity_checks, validate_output, validate_raw_output
from evaluation.runner import load_runs


def _format_summary(details: list[dict[str, Any]]) -> dict[str, Any]:
    valid = sum(detail["raw_output_validity"]["valid"] is True for detail in details)
    invalid = sum(detail["raw_output_validity"]["valid"] is False for detail in details)
    return {
        "valid_count": valid,
        "invalid_count": invalid,
        "not_evaluable_count": len(details) - valid - invalid,
        "rate_all_attempts": valid / len(details) if details and all(detail["run"]["record_version"] >= 2 for detail in details) else None,
        "rate_among_evaluable_responses": valid / (valid + invalid) if valid + invalid else None,
        "definition": "Raw JSON, before normalization: strict ResearchPlan types and exactly the requested top-level/task fields. All-attempt rate includes requests without a response; legacy records without raw data stay unknown.",
    }


def _measurements(runs: list) -> dict[str, Any]:
    return {
        field: aggregate_numbers([getattr(run, field) for run in runs])
        for field in (
            "latency_ms", "model_total_duration_ms", "load_duration_ms",
            "prompt_eval_duration_ms", "generation_duration_ms", "input_tokens", "output_tokens",
        )
    }


def build_report(runs_path: Path, reviews_dir: Path | None = None) -> dict[str, Any]:
    cases = {case.case_id: case for case in load_gold_cases()}
    runs = load_runs(runs_path)
    reviews_dir = reviews_dir or runs_path.parent / "reviews"
    domain_reviews = load_domain_reviews(reviews_dir / "domain_reviews.jsonl")
    pair_reviews = load_pair_reviews(reviews_dir / "pair_reviews.jsonl")
    task_reviews = load_task_reviews(reviews_dir / "task_reviews.jsonl")
    details, failures = [], Counter()
    for run in runs:
        output = validate_output(run.plan) if run.success else {"valid": None, "status": "not_evaluable", "errors": [run.error_type or "unknown"]}
        failures.update(failure_categories(run.model_dump(), output))
        detail: dict[str, Any] = {"run": run.model_dump(mode="json"), "output_validity": output, "raw_output_validity": validate_raw_output(run.raw_response)}
        if run.success and run.plan and run.case_id in cases:
            case = cases[run.case_id]
            detail.update({
                "gold_status": case.gold_status.value,
                "required_domains": [domain.model_dump() for domain in case.required_research_domains],
                "domain_recall": domain_recall(case, run.run_id, run.plan, domain_reviews),
                "task_validity_screening": task_validity_checks(case, run.plan),
                "task_validity": task_validity(case, run.run_id, run.plan, task_reviews),
                "redundancy": redundancy_rate(case.case_id, run.run_id, run.plan, pair_reviews),
            })
        details.append(detail)

    def confirmed_values(metric: str, field: str) -> list:
        return [detail.get(metric, {}).get(field) if detail.get(metric, {}).get("status") == "confirmed" else None for detail in details]

    confirmed_recalls = confirmed_values("domain_recall", "recall")
    confirmed_task_validity = confirmed_values("task_validity", "score")
    confirmed_redundancy = confirmed_values("redundancy", "rate")
    by_case: dict[str, list] = defaultdict(list)
    for run in runs:
        by_case[run.case_id].append(run)
    consistency, case_summaries = [], []
    for case_id, case_runs in sorted(by_case.items()):
        successful = [run for run in case_runs if run.success and run.plan]
        fingerprints = {plan_fingerprint(run.plan) for run in successful}
        consistency.append({"case_id": case_id, "run_count": len(case_runs), "successful_run_count": len(successful), "distinct_exact_plan_count": len(fingerprints), "exactly_consistent": len(successful) >= 2 and len(fingerprints) == 1, "status": "measured" if len(successful) >= 2 else "insufficient_successful_repeats"})
        case_details = [detail for detail in details if detail["run"]["case_id"] == case_id]
        case = cases.get(case_id)
        case_summaries.append({
            "case_id": case_id, "research_topic": case_runs[0].research_topic or (case.research_topic if case else None),
            "difficulty": case_runs[0].difficulty.value if case_runs[0].difficulty else (case.difficulty.value if case else None),
            "run_count": len(case_runs), "success_count": sum(run.success for run in case_runs),
            "success_rate": sum(run.success for run in case_runs) / len(case_runs),
            "format_compliance": _format_summary(case_details), **_measurements(case_runs),
        })
    return {
        "summary": {
            "run_count": len(runs), "success_count": sum(run.success for run in runs),
            "failure_count": sum(not run.success for run in runs),
            "success_rate": (sum(run.success for run in runs) / len(runs)) if runs else None,
            **_measurements(runs),
            "format_compliance": _format_summary(details),
            "task_count": aggregate_numbers([run.task_count for run in runs]),
            "retry_count": aggregate_numbers([run.retry_count for run in runs]),
            "confirmed_domain_recall": aggregate_numbers(confirmed_recalls),
            "confirmed_task_validity": aggregate_numbers(confirmed_task_validity),
            "confirmed_redundancy_rate": aggregate_numbers(confirmed_redundancy),
            "output_validity": {
                "valid_count": sum(detail["output_validity"]["valid"] is True for detail in details),
                "invalid_count": sum(detail["output_validity"]["valid"] is False for detail in details),
                "not_evaluable_count": sum(detail["output_validity"]["valid"] is None for detail in details),
                "evaluable_count": sum(detail["output_validity"]["valid"] is not None for detail in details),
            },
            "repeat_consistency": consistency,
            "failure_categories": dict(failures),
            "dependency_validity": "not_evaluable: current ResearchTask schema has no dependency field.",
            "gold_notice": "Provisional/unreviewed gold cases are shown as review suggestions, not accuracy scores.",
        },
        "cases": case_summaries,
        "runs": details,
    }


def write_reports(report: dict[str, Any], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = [output_dir / f"report.{suffix}" for suffix in ("json", "csv", "md")]
    if any(path.exists() for path in paths):
        raise FileExistsError("Reports already exist; choose a new output directory to preserve them.")
    rows = []
    for detail in report["runs"]:
        run, output = detail["run"], detail["output_validity"]
        recall = detail.get("domain_recall", {})
        validity, redundancy = detail.get("task_validity", {}), detail.get("redundancy", {})
        rows.append({
            "run_id": run["run_id"], "case_id": run["case_id"], "difficulty": run["difficulty"],
            "repeat_index": run["repeat_index"], "success": run["success"], "error_type": run["error_type"],
            "raw_format_valid": detail["raw_output_validity"]["valid"], "output_valid": output["valid"],
            **{key: run[key] for key in ("latency_ms", "load_duration_ms", "prompt_eval_duration_ms", "generation_duration_ms", "input_tokens", "output_tokens", "task_count", "model_id", "temperature")},
            "domain_recall_status": recall.get("status", "not_evaluable"),
            "confirmed_domain_recall": recall.get("recall") if recall.get("status") == "confirmed" else None,
            "task_validity_status": validity.get("status", "not_evaluable"),
            "confirmed_task_validity": validity.get("score") if validity.get("status") == "confirmed" else None,
            "partial_task_validity": validity.get("partial_score"),
            "redundancy_status": redundancy.get("status", "not_evaluable"),
            "confirmed_redundancy_rate": redundancy.get("rate") if redundancy.get("status") == "confirmed" else None,
            "partial_redundancy_rate": redundancy.get("partial_rate"),
        })

    def number(value: Any) -> str:
        return "미확보" if value is None else f"{value:.2f}"

    summary = report["summary"]
    compliance = summary["format_compliance"]
    lines = [
        "# Planner 실행 평가 결과", "", "## 전체 결과", "",
        f"- 실행: {summary['run_count']}회 / 성공: {summary['success_count']}회 / 실패: {summary['failure_count']}회",
        f"- 성공률: {number(summary['success_rate'] * 100 if summary['success_rate'] is not None else None)}%",
        f"- 원본 응답 형식 준수: {compliance['valid_count']}회 / 비준수: {compliance['invalid_count']}회 / 미평가: {compliance['not_evaluable_count']}회",
        f"- 전체 요청 기준 형식 준수율: {number(compliance['rate_all_attempts'] * 100 if compliance['rate_all_attempts'] is not None else None)}%",
        f"- 평가 가능한 응답 기준 형식 준수율: {number(compliance['rate_among_evaluable_responses'] * 100 if compliance['rate_among_evaluable_responses'] is not None else None)}%",
        "", "성공은 Planner가 유효한 계획을 반환했다는 뜻이며 계획 내용의 연구 품질을 뜻하지 않습니다. 형식 준수는 보정 전 원본 JSON의 타입과 필드 구성을 검사합니다. 전체 요청 기준 분모에는 응답을 받지 못한 요청도 포함됩니다. 옛 기록에 원본 응답이 없으면 소급해서 준수 여부를 추정하지 않습니다.",
        "", "## 시간과 토큰", "",
        "| 항목 | 측정 수 | 평균 | 중앙값 | p95 | 최소 | 최대 | 합계 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for key, label in (
        ("latency_ms", "전체 응답 시간 (ms)"),
        ("model_total_duration_ms", "서버 총 처리 시간 (ms)"),
        ("load_duration_ms", "모델 로딩 시간 (ms)"),
        ("prompt_eval_duration_ms", "입력 처리 시간 (ms)"),
        ("generation_duration_ms", "출력 생성 시간 (ms)"),
        ("input_tokens", "입력 토큰"), ("output_tokens", "출력 토큰"),
    ):
        stats = summary[key]
        lines.append(f"| {label} | {stats['measured_count']} | " + " | ".join(number(stats[field]) for field in ("mean", "p50", "p95", "min", "max", "total")) + " |")
    lines += [
        "", "전체 응답 시간은 클라이언트에서 잰 경과 시간입니다. 서버 시간은 Ollama가 반환한 나노초 값을 ms로 변환했습니다. 생성 시간은 eval_duration이며 로딩·입력 처리·대기 시간을 포함하지 않습니다. null은 미확보이며 0으로 대체하지 않습니다. p50/p95는 선형 보간값이며, 소표본 기술 통계입니다. 첫 요청과 이후 요청의 로딩·캐시 상태가 다를 수 있고 반복 요청은 독립 질문 표본이 아닙니다.",
        "", "## 질문별 결과", "",
        "| 질문 ID | 난이도 | 성공/실행 | 원본 형식 준수 | 평균 응답(ms) | 평균 로딩(ms) | 평균 생성(ms) |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for case in report["cases"]:
        lines.append(f"| {case['case_id']} | {case['difficulty']} | {case['success_count']}/{case['run_count']} | {case['format_compliance']['valid_count']}/{case['run_count']} | {number(case['latency_ms']['mean'])} | {number(case['load_duration_ms']['mean'])} | {number(case['generation_duration_ms']['mean'])} |")
    lines += ["", "## 실제 요청 설정", ""]
    seen = set()
    for detail in report["runs"]:
        run = detail["run"]
        request = run["request_parameters"] or {}
        config = {key: run[key] for key in ("model_provider", "model_id", "model_host", "timeout_seconds", "prompt_sha256")}
        config.update({key: request.get(key) for key in ("options", "think", "stream")})
        serialized = json.dumps(config, ensure_ascii=False, sort_keys=True)
        if serialized not in seen:
            lines += ["```json", json.dumps(config, ensure_ascii=False, indent=2), "```", ""]
            seen.add(serialized)
    lines += [
        "명시하지 않은서버 기본값은 추정하지 않습니다. 전체 요청(프롬프트·스키마 포함), 원본 응답, 서버 측정값은 runs.jsonl과 report.json에 보존됩니다.",
        "", "## 오류 종류", "", "```json", json.dumps(summary["failure_categories"], ensure_ascii=False, indent=2), "```",
        "", "## 내용 검토 상태", "",
        f"- 검토 완료 영역 재현율: {summary['confirmed_domain_recall']}",
        f"- 검토 완료 과제 타당성: {summary['confirmed_task_validity']}",
        f"- 검토 완료 중복률: {summary['confirmed_redundancy_rate']}",
        "- 미검토·부분 검토 점수는 검토 완료 집계에서 제외됩니다. 부분 검토 값은 JSON/CSV에 별도 보관합니다.",
        "- 기존 정답 질문은 provisional 상태입니다. 이번 실행만으로 내용 정확도를 확정하지 않습니다.",
        "", "## 반복별 기록", "",
        "| 질문 ID | 반복 | 성공 | 형식 준수 | 응답(ms) | 로딩(ms) | 생성(ms) | 입력 토큰 | 출력 토큰 | 오류 |",
        "|---|---:|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for row in rows:
        lines.append(f"| {row['case_id']} | {row['repeat_index']} | {row['success']} | {row['raw_format_valid']} | {number(row['latency_ms'])} | {number(row['load_duration_ms'])} | {number(row['generation_duration_ms'])} | {row['input_tokens']} | {row['output_tokens']} | {row['error_type'] or '없음'} |")
    lines += ["", "## 고정 질문", ""]
    for case in report["cases"]:
        lines.append(f"- **{case['case_id']}** ({case['difficulty']}): {case['research_topic']}")
    lines += ["", "## 정확히 같은 출력의 반복 여부", "", "```json", json.dumps(summary["repeat_consistency"], ensure_ascii=False, indent=2), "```", "", "문자열 일치는 재현성 참고값이며, 의미가 같은 계획인지 또는 유용한 계획인지를 판정하지 않습니다.", ""]
    with paths[0].open("x", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    with paths[1].open("x", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["run_id", "case_id"])
        writer.writeheader()
        writer.writerows(rows)
    with paths[2].open("x", encoding="utf-8") as handle:
        handle.write("\n".join(lines))
