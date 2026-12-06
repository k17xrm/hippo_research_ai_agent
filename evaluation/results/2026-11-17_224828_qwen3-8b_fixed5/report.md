# Planner 실행 평가 결과

## 전체 결과

- 실행: 15회 / 성공: 15회 / 실패: 0회
- 성공률: 100.00%
- 원본 응답 형식 준수: 15회 / 비준수: 0회 / 미평가: 0회
- 전체 요청 기준 형식 준수율: 100.00%
- 평가 가능한 응답 기준 형식 준수율: 100.00%

성공은 Planner가 유효한 계획을 반환했다는 뜻이며 계획 내용의 연구 품질을 뜻하지 않습니다. 형식 준수는 보정 전 원본 JSON의 타입과 필드 구성을 검사합니다. 전체 요청 기준 분모에는 응답을 받지 못한 요청도 포함됩니다. 옛 기록에 원본 응답이 없으면 소급해서 준수 여부를 추정하지 않습니다.

## 시간과 토큰

| 항목 | 측정 수 | 평균 | 중앙값 | p95 | 최소 | 최대 | 합계 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 전체 응답 시간 (ms) | 15 | 19312.43 | 18810.62 | 24140.54 | 16358.63 | 24861.75 | 289686.48 |
| 서버 총 처리 시간 (ms) | 15 | 19292.93 | 18799.08 | 24117.85 | 16339.23 | 24834.29 | 289393.99 |
| 모델 로딩 시간 (ms) | 15 | 155.06 | 1.48 | 693.28 | 0.97 | 2302.70 | 2325.91 |
| 입력 처리 시간 (ms) | 15 | 140.57 | 37.09 | 363.31 | 25.79 | 460.89 | 2108.57 |
| 출력 생성 시간 (ms) | 15 | 18966.87 | 18443.44 | 23533.80 | 16225.34 | 23579.80 | 284503.10 |
| 입력 토큰 | 15 | 277.00 | 277.00 | 282.00 | 270.00 | 282.00 | 4155.00 |
| 출력 토큰 | 15 | 486.60 | 462.00 | 618.00 | 399.00 | 618.00 | 7299.00 |

전체 응답 시간은 클라이언트에서 잰 경과 시간입니다. 서버 시간은 Ollama가 반환한 나노초 값을 ms로 변환했습니다. 생성 시간은 eval_duration이며 로딩·입력 처리·대기 시간을 포함하지 않습니다. null은 미확보이며 0으로 대체하지 않습니다. p50/p95는 선형 보간값이며, 소표본 기술 통계입니다. 첫 요청과 이후 요청의 로딩·캐시 상태가 다를 수 있고 반복 요청은 독립 질문 표본이 아닙니다.

## 질문별 결과

| 질문 ID | 난이도 | 성공/실행 | 원본 형식 준수 | 평균 응답(ms) | 평균 로딩(ms) | 평균 생성(ms) |
|---|---|---:|---:|---:|---:|---:|
| complex-01 | complex | 3/3 | 3/3 | 23770.83 | 1.58 | 23514.95 |
| medium-01 | medium | 3/3 | 3/3 | 19057.93 | 2.03 | 18896.17 |
| medium-04 | medium | 3/3 | 3/3 | 16402.57 | 1.85 | 16264.73 |
| simple-01 | simple | 3/3 | 3/3 | 20031.50 | 768.46 | 19042.17 |
| simple-02 | simple | 3/3 | 3/3 | 17299.34 | 1.39 | 17116.34 |

## 실제 요청 설정

```json
{
  "model_provider": "ollama",
  "model_id": "qwen3:8b",
  "model_host": "http://localhost:11434",
  "timeout_seconds": 600.0,
  "prompt_sha256": "d7200f1692ac5c4caec020cc2863efb2c0e33d6f059a4f358537ee62f319b6b0",
  "options": {
    "temperature": 0,
    "num_ctx": 4096,
    "num_gpu": -1
  },
  "think": false,
  "stream": false
}
```

명시하지 않은서버 기본값은 추정하지 않습니다. 전체 요청(프롬프트·스키마 포함), 원본 응답, 서버 측정값은 runs.jsonl과 report.json에 보존됩니다.

## 오류 종류

```json
{}
```

## 내용 검토 상태

- 검토 완료 영역 재현율: {'measured_count': 0, 'unavailable_count': 15, 'mean': None, 'min': None, 'max': None, 'p50': None, 'p95': None, 'total': None}
- 검토 완료 과제 타당성: {'measured_count': 0, 'unavailable_count': 15, 'mean': None, 'min': None, 'max': None, 'p50': None, 'p95': None, 'total': None}
- 검토 완료 중복률: {'measured_count': 0, 'unavailable_count': 15, 'mean': None, 'min': None, 'max': None, 'p50': None, 'p95': None, 'total': None}
- 미검토·부분 검토 점수는 검토 완료 집계에서 제외됩니다. 부분 검토 값은 JSON/CSV에 별도 보관합니다.
- 기존 정답 질문은 provisional 상태입니다. 이번 실행만으로 내용 정확도를 확정하지 않습니다.

## 반복별 기록

| 질문 ID | 반복 | 성공 | 형식 준수 | 응답(ms) | 로딩(ms) | 생성(ms) | 입력 토큰 | 출력 토큰 | 오류 |
|---|---:|---|---|---:|---:|---:|---:|---:|---|
| simple-01 | 1 | True | True | 24861.75 | 2302.70 | 22060.17 | 270 | 486 | 없음 |
| simple-02 | 1 | True | True | 18810.62 | 1.07 | 18443.44 | 275 | 399 | 없음 |
| medium-01 | 1 | True | True | 19474.32 | 0.97 | 19199.34 | 281 | 493 | 없음 |
| medium-04 | 1 | True | True | 16475.69 | 1.42 | 16225.34 | 277 | 429 | 없음 |
| complex-01 | 1 | True | True | 23776.24 | 1.57 | 23514.09 | 282 | 618 | 없음 |
| simple-01 | 2 | True | True | 17607.90 | 1.40 | 17509.99 | 270 | 462 | 없음 |
| simple-02 | 2 | True | True | 16517.27 | 1.48 | 16418.52 | 275 | 435 | 없음 |
| medium-01 | 2 | True | True | 18841.01 | 1.58 | 18715.20 | 281 | 493 | 없음 |
| medium-04 | 2 | True | True | 16358.63 | 2.78 | 16269.80 | 277 | 429 | 없음 |
| complex-01 | 2 | True | True | 23704.79 | 1.77 | 23450.96 | 282 | 618 | 없음 |
| simple-01 | 3 | True | True | 17624.84 | 1.27 | 17556.36 | 270 | 462 | 없음 |
| simple-02 | 3 | True | True | 16570.12 | 1.61 | 16487.07 | 275 | 435 | 없음 |
| medium-01 | 3 | True | True | 18858.47 | 3.52 | 18773.98 | 281 | 493 | 없음 |
| medium-04 | 3 | True | True | 16373.40 | 1.34 | 16299.06 | 277 | 429 | 없음 |
| complex-01 | 3 | True | True | 23831.45 | 1.40 | 23579.80 | 282 | 618 | 없음 |

## 고정 질문

- **complex-01** (complex): 스마트 그리드에서 연합학습 기반 침입 탐지와 프라이버시 보존
- **medium-01** (medium): 열화상 이미지와 센서 데이터를 활용한 배터리 열폭주 조기 예측 연구
- **medium-04** (medium): 생성형 AI를 활용한 코드 자동 수정 기술의 신뢰성 평가
- **simple-01** (simple): Vision Transformer의 의료 영상 분류 적용 연구 동향
- **simple-02** (simple): 대규모 언어 모델의 환각 현상 완화 기법

## 정확히 같은 출력의 반복 여부

```json
[
  {
    "case_id": "complex-01",
    "run_count": 3,
    "successful_run_count": 3,
    "distinct_exact_plan_count": 1,
    "exactly_consistent": true,
    "status": "measured"
  },
  {
    "case_id": "medium-01",
    "run_count": 3,
    "successful_run_count": 3,
    "distinct_exact_plan_count": 1,
    "exactly_consistent": true,
    "status": "measured"
  },
  {
    "case_id": "medium-04",
    "run_count": 3,
    "successful_run_count": 3,
    "distinct_exact_plan_count": 1,
    "exactly_consistent": true,
    "status": "measured"
  },
  {
    "case_id": "simple-01",
    "run_count": 3,
    "successful_run_count": 3,
    "distinct_exact_plan_count": 2,
    "exactly_consistent": false,
    "status": "measured"
  },
  {
    "case_id": "simple-02",
    "run_count": 3,
    "successful_run_count": 3,
    "distinct_exact_plan_count": 2,
    "exactly_consistent": false,
    "status": "measured"
  }
]
```

문자열 일치는 재현성 참고값이며, 의미가 같은 계획인지 또는 유용한 계획인지를 판정하지 않습니다.
