"""Gold dataset and reviewer-overlay loading without external dependencies."""

from __future__ import annotations

import json
from pathlib import Path

from evaluation.models import DomainReview, GoldCase, PairReview, TaskReview


DATA_DIR = Path(__file__).with_name("data")
DEFAULT_GOLD_PATH = DATA_DIR / "planner_gold_v1.json"


def load_gold_cases(path: Path = DEFAULT_GOLD_PATH) -> list[GoldCase]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return [GoldCase.model_validate(case) for case in payload["cases"]]


def load_jsonl_models(path: Path, model: type[DomainReview] | type[PairReview] | type[TaskReview]) -> list:
    if not path.exists():
        return []
    return [
        model.model_validate(json.loads(line))
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def load_domain_reviews(path: Path) -> list[DomainReview]:
    return load_jsonl_models(path, DomainReview)


def load_pair_reviews(path: Path) -> list[PairReview]:
    return load_jsonl_models(path, PairReview)


def load_task_reviews(path: Path) -> list[TaskReview]:
    return load_jsonl_models(path, TaskReview)

