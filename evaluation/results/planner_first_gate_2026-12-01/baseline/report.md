# Planner 실행 평가 결과

## 전체 결과

- 실행: 8회 / 성공: 8회 / 실패: 0회
- 성공률: 100.00%
- 원본 응답 형식 준수: 8회 / 비준수: 0회 / 미평가: 0회
- 전체 요청 기준 형식 준수율: 100.00%
- 평가 가능한 응답 기준 형식 준수율: 100.00%

성공은 Planner가 유효한 계획을 반환했다는 뜻이며 계획 내용의 연구 품질을 뜻하지 않습니다. 형식 준수는 보정 전 원본 JSON의 타입과 필드 구성을 검사합니다. 전체 요청 기준 분모에는 응답을 받지 못한 요청도 포함됩니다. 옛 기록에 원본 응답이 없으면 소급해서 준수 여부를 추정하지 않습니다.

## 시간과 토큰

| 항목 | 측정 수 | 평균 | 중앙값 | p95 | 최소 | 최대 | 합계 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 전체 응답 시간 (ms) | 8 | 25966.54 | 26001.44 | 30395.08 | 18578.86 | 31057.56 | 207732.31 |
| 서버 총 처리 시간 (ms) | 8 | 25942.95 | 25985.04 | 30333.64 | 18565.73 | 30969.63 | 207543.63 |
| 모델 로딩 시간 (ms) | 8 | 385.75 | 0.94 | 2000.94 | 0.79 | 3076.31 | 3086.03 |
| 입력 처리 시간 (ms) | 8 | 342.77 | 227.47 | 799.97 | 217.13 | 1042.22 | 2742.15 |
| 출력 생성 시간 (ms) | 8 | 25205.20 | 25683.66 | 28501.79 | 18341.51 | 28920.37 | 201641.64 |
| 입력 토큰 | 8 | 950.12 | 951.00 | 955.65 | 944.00 | 956.00 | 7601.00 |
| 출력 토큰 | 8 | 651.25 | 666.00 | 738.95 | 466.00 | 747.00 | 5210.00 |

전체 응답 시간은 클라이언트에서 잰 경과 시간입니다. 서버 시간은 Ollama가 반환한 나노초 값을 ms로 변환했습니다. 생성 시간은 eval_duration이며 로딩·입력 처리·대기 시간을 포함하지 않습니다. null은 미확보이며 0으로 대체하지 않습니다. p50/p95는 선형 보간값이며, 소표본 기술 통계입니다. 첫 요청과 이후 요청의 로딩·캐시 상태가 다를 수 있고 반복 요청은 독립 질문 표본이 아닙니다.

## 질문별 결과

| 질문 ID | 난이도 | 성공/실행 | 원본 형식 준수 | 평균 응답(ms) | 평균 로딩(ms) | 평균 생성(ms) |
|---|---|---:|---:|---:|---:|---:|
| complex-01 | complex | 1/1 | 1/1 | 24437.61 | 0.79 | 24182.91 |
| medium-01 | medium | 1/1 | 1/1 | 31057.56 | 3076.31 | 26827.69 |
| medium-02 | medium | 1/1 | 1/1 | 18578.86 | 0.82 | 18341.51 |
| medium-05 | medium | 1/1 | 1/1 | 27966.69 | 1.57 | 27724.44 |
| medium-08 | medium | 1/1 | 1/1 | 25486.75 | 0.91 | 25235.31 |
| simple-01 | simple | 1/1 | 1/1 | 26516.12 | 3.84 | 26132.02 |
| simple-02 | simple | 1/1 | 1/1 | 24523.96 | 0.96 | 24277.39 |
| simple-03 | simple | 1/1 | 1/1 | 29164.76 | 0.83 | 28920.37 |

## 실제 요청 설정

```json
{
  "model_provider": "ollama",
  "model_id": "qwen3:8b",
  "model_host": "http://127.0.0.1:11434",
  "timeout_seconds": 120.0,
  "prompt_sha256": "d020d9a43107d2c9e4edf09965e5979f7de4bfb111992bdddf2622585fded440",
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

- 검토 완료 영역 재현율: {'measured_count': 0, 'unavailable_count': 8, 'mean': None, 'min': None, 'max': None, 'p50': None, 'p95': None, 'total': None}
- 검토 완료 과제 타당성: {'measured_count': 0, 'unavailable_count': 8, 'mean': None, 'min': None, 'max': None, 'p50': None, 'p95': None, 'total': None}
- 검토 완료 중복률: {'measured_count': 0, 'unavailable_count': 8, 'mean': None, 'min': None, 'max': None, 'p50': None, 'p95': None, 'total': None}
- 미검토·부분 검토 점수는 검토 완료 집계에서 제외됩니다. 부분 검토 값은 JSON/CSV에 별도 보관합니다.
- 기존 정답 질문은 provisional 상태입니다. 이번 실행만으로 내용 정확도를 확정하지 않습니다.

## 반복별 기록

| 질문 ID | 반복 | 성공 | 형식 준수 | 응답(ms) | 로딩(ms) | 생성(ms) | 입력 토큰 | 출력 토큰 | 오류 |
|---|---:|---|---|---:|---:|---:|---:|---:|---|
| medium-01 | 1 | True | True | 31057.56 | 3076.31 | 26827.69 | 955 | 684 | 없음 |
| simple-01 | 1 | True | True | 26516.12 | 3.84 | 26132.02 | 944 | 684 | 없음 |
| simple-02 | 1 | True | True | 24523.96 | 0.96 | 24277.39 | 949 | 637 | 없음 |
| medium-05 | 1 | True | True | 27966.69 | 1.57 | 27724.44 | 953 | 724 | 없음 |
| simple-03 | 1 | True | True | 29164.76 | 0.83 | 28920.37 | 946 | 747 | 없음 |
| medium-02 | 1 | True | True | 18578.86 | 0.82 | 18341.51 | 945 | 466 | 없음 |
| medium-08 | 1 | True | True | 25486.75 | 0.91 | 25235.31 | 953 | 648 | 없음 |
| complex-01 | 1 | True | True | 24437.61 | 0.79 | 24182.91 | 956 | 620 | 없음 |

## 고정 질문

- **complex-01** (complex): 스마트 그리드에서 연합학습 기반 침입 탐지와 프라이버시 보존
- **medium-01** (medium): 열화상 이미지와 센서 데이터를 활용한 배터리 열폭주 조기 예측 연구
- **medium-02** (medium): 그래프 신경망을 활용한 신약 재창출 연구
- **medium-05** (medium): 위성 영상과 딥러닝을 이용한 농작물 수확량 예측
- **medium-08** (medium): 멀티모달 감정 인식에서 음성·텍스트·표정 정보 융합
- **simple-01** (simple): Vision Transformer의 의료 영상 분류 적용 연구 동향
- **simple-02** (simple): 대규모 언어 모델의 환각 현상 완화 기법
- **simple-03** (simple): 드론 영상 기반 산불 탐지 시스템

## 정확히 같은 출력의 반복 여부

```json
[
  {
    "case_id": "complex-01",
    "run_count": 1,
    "successful_run_count": 1,
    "distinct_exact_plan_count": 1,
    "exactly_consistent": false,
    "status": "insufficient_successful_repeats"
  },
  {
    "case_id": "medium-01",
    "run_count": 1,
    "successful_run_count": 1,
    "distinct_exact_plan_count": 1,
    "exactly_consistent": false,
    "status": "insufficient_successful_repeats"
  },
  {
    "case_id": "medium-02",
    "run_count": 1,
    "successful_run_count": 1,
    "distinct_exact_plan_count": 1,
    "exactly_consistent": false,
    "status": "insufficient_successful_repeats"
  },
  {
    "case_id": "medium-05",
    "run_count": 1,
    "successful_run_count": 1,
    "distinct_exact_plan_count": 1,
    "exactly_consistent": false,
    "status": "insufficient_successful_repeats"
  },
  {
    "case_id": "medium-08",
    "run_count": 1,
    "successful_run_count": 1,
    "distinct_exact_plan_count": 1,
    "exactly_consistent": false,
    "status": "insufficient_successful_repeats"
  },
  {
    "case_id": "simple-01",
    "run_count": 1,
    "successful_run_count": 1,
    "distinct_exact_plan_count": 1,
    "exactly_consistent": false,
    "status": "insufficient_successful_repeats"
  },
  {
    "case_id": "simple-02",
    "run_count": 1,
    "successful_run_count": 1,
    "distinct_exact_plan_count": 1,
    "exactly_consistent": false,
    "status": "insufficient_successful_repeats"
  },
  {
    "case_id": "simple-03",
    "run_count": 1,
    "successful_run_count": 1,
    "distinct_exact_plan_count": 1,
    "exactly_consistent": false,
    "status": "insufficient_successful_repeats"
  }
]
```

문자열 일치는 재현성 참고값이며, 의미가 같은 계획인지 또는 유용한 계획인지를 판정하지 않습니다.
