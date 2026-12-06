# Planner Baseline Evaluation Report

## Quantitative summary

- Runs: 1 (success: 0, failure: 1)
- Success rate: 0.0
- Latency (ms): {'measured_count': 1, 'unavailable_count': 0, 'mean': 120178.35646099411, 'min': 120178.35646099411, 'max': 120178.35646099411}
- Input tokens: {'measured_count': 0, 'unavailable_count': 1, 'mean': None, 'min': None, 'max': None}
- Output tokens: {'measured_count': 0, 'unavailable_count': 1, 'mean': None, 'min': None, 'max': None}
- Task count: {'measured_count': 0, 'unavailable_count': 1, 'mean': None, 'min': None, 'max': None}
- Confirmed domain recall: {'measured_count': 0, 'unavailable_count': 1, 'mean': None, 'min': None, 'max': None}
- Dependency validity: not_evaluable: current ResearchTask schema has no dependency field.

> Provisional/unreviewed gold cases are shown as review suggestions, not accuracy scores.

## Failure categories

```json
{
  "model_timeout": 1
}
```

## Per-run review

### simple-01 / repeat 1
- Success: False; latency_ms: 120178.35646099411; tasks: None
- Output validity: {'valid': False, 'errors': ['model_timeout']}
