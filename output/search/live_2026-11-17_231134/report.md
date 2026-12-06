# Search Agent 실제 실행 검증

- 기록 시각: 2026-11-17T23:12:59.710615+09:00
- 사용자 승인 예시: Vision Transformer의 의료 영상 분류 적용 연구 동향
- 이전 평가에 저장된 Planner 계획을 재사용했다. 동일 Planner 생성을 다시 실행하지 않았다.
- 실제 로컬 qwen3:8b 호출 1회로 5개 과제의 검색어 10개를 생성하고 과제 ID·스키마를 검증했다.
- 외부 API 검증 범위는 첫 과제의 검색어 2개와 출처 2개이며, 전체 5개 과제를 실제 검색한 결과는 아니다.
- 검색어 생성 소요 시간: 10.652초; 입력 692 / 출력 241 토큰
- 검색 상태: **partial**; 중복 제거 후 후보 **4건**
- arXiv: 2개 질의 모두 성공, 각 2건의 메타데이터·초록 수신.
- Semantic Scholar: 2개 질의 모두 제한된 재시도 후 HTTP 429. 실패를 기록하고 arXiv 결과는 유지했다.
- 수집된 후보의 관련성·논문 품질·최신성은 별도 검토 대상이다. 후보 수집 성공을 최종 연구 결과의 정확도로 해석하지 않는다.

## 실제 질의

- Vision Transformer medical image classification recent research trends
- Application of Vision Transformer in medical image classification studies

## 후보 논문

- [MedMamba: Vision Mamba for Medical Image Classification](http://arxiv.org/abs/2403.03849v5) (2024), 출처: arxiv, 초록 확보: True
- [Semantic Image Segmentation: Two Decades of Research](http://arxiv.org/abs/2302.06378v1) (2023), 출처: arxiv, 초록 확보: True
- [Transformers in Medical Imaging: A Survey](http://arxiv.org/abs/2201.09873v1) (2022), 출처: arxiv, 초록 확보: True
- [Shifted Windows Transformers for Medical Image Quality Assessment](http://arxiv.org/abs/2208.06034v1) (2022), 출처: arxiv, 초록 확보: True

## 요청별 이력

| 출처 | 질의 | 결과 수 | 경과(ms) | 오류 |
|---|---|---:|---:|---|
| semantic_scholar | Vision Transformer medical image classification recent research trends | 0 | 3035.3 | semantic_scholar HTTP 429 |
| semantic_scholar | Application of Vision Transformer in medical image classification studies | 0 | 3425.8 | semantic_scholar HTTP 429 |
| arxiv | Vision Transformer medical image classification recent research trends | 2 | 1046.1 | 없음 |
| arxiv | Application of Vision Transformer in medical image classification studies | 2 | 2660.0 | 없음 |

## 파일

- `protocol.json`: 승인 범위·질의·예산
- `result.json`: 후보·출처·질의별 결과·실패 이력
- `../local_query_2026-11-17_231008/queries.json`: 전체 검색어 생성 결과
- `../local_query_2026-11-17_231008/call.json`: 실제 로컬 LLM 요청·응답·시간·토큰 원본

## 자동 테스트

- 69개 통과. 실제 네트워크를 쓰지 않고 소스 파싱·질의 생성 계약·중복 제거·부분 실패·전체 실패·요청 간격·재시도·과제 동시성·CLI/TUI·실패 세션 저장을 검증했다.
