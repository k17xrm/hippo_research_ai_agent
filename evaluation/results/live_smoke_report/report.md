# Planner Baseline Evaluation Report

## Quantitative summary

- Runs: 3 (success: 0, failure: 3)
- Success rate: 0.0
- Latency (ms): {'measured_count': 3, 'unavailable_count': 0, 'mean': 120129.05445268068, 'min': 120091.25939989462, 'max': 120191.97404710576}
- Input tokens: {'measured_count': 0, 'unavailable_count': 3, 'mean': None, 'min': None, 'max': None}
- Output tokens: {'measured_count': 0, 'unavailable_count': 3, 'mean': None, 'min': None, 'max': None}
- Task count: {'measured_count': 0, 'unavailable_count': 3, 'mean': None, 'min': None, 'max': None}
- Retry count: {'measured_count': 3, 'unavailable_count': 0, 'mean': 0.0, 'min': 0.0, 'max': 0.0}
- Output validity: {'valid_count': 0, 'invalid_count': 0, 'not_evaluable_count': 3, 'evaluable_count': 0}
- Confirmed domain recall: {'measured_count': 0, 'unavailable_count': 3, 'mean': None, 'min': None, 'max': None}
- Confirmed task validity: {'measured_count': 0, 'unavailable_count': 3, 'mean': None, 'min': None, 'max': None}
- Confirmed redundancy rate: {'measured_count': 0, 'unavailable_count': 3, 'mean': None, 'min': None, 'max': None}
- Dependency validity: not_evaluable: current ResearchTask schema has no dependency field.

> Provisional/unreviewed gold cases are shown as review suggestions, not accuracy scores.

## Repeat consistency

```json
[
  {
    "case_id": "simple-01",
    "run_count": 3,
    "successful_run_count": 0,
    "distinct_exact_plan_count": 0,
    "exactly_consistent": false,
    "status": "insufficient_successful_repeats"
  }
]
```

## Failure categories

```json
{
  "model_timeout": 3
}
```

## Per-run review

### simple-01 / repeat 1
- Success: False; latency_ms: 120191.97404710576; tasks: None
- Output validity: {'valid': None, 'status': 'not_evaluable', 'errors': ['model_timeout']}

### simple-01 / repeat 2
- Success: False; latency_ms: 120103.92991104163; tasks: None
- Output validity: {'valid': None, 'status': 'not_evaluable', 'errors': ['model_timeout']}

### simple-01 / repeat 3
- Success: False; latency_ms: 120091.25939989462; tasks: None
- Output validity: {'valid': None, 'status': 'not_evaluable', 'errors': ['model_timeout']}
