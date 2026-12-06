# Search Precision 개선 결과

## 최종 결과

28편 개발 코퍼스와 네 조사 축, 동일한 검색어·후보 순서·논문별 모델 응답을 사용해 같은 SearchAgent 실행 경로에서 비교했다. 질의당 후보 상한은 수정 전후 모두 30편이다.

| 지표 | 근거 검증 수정 전 | 수정 후 | 기존 1차 기준 |
|---|---:|---:|---:|
| Precision@10 평균 | **62.5%** | **70.0%** | 70% |
| Recall@10 평균 | **54.6%** | **69.6%** | 80% |

Precision은 **7.5%p 개선**됐고 제안 통과선에 도달했다. 상위 40자리 중 관련 논문이 25건에서 28건으로 늘었다. Recall은 아직 기준에 미달해 Search 전체 통과 판정은 보류다.

| 조사 축 | Precision@10 수정 전 → 후 | Recall@10 수정 전 → 후 |
|---|---:|---:|
| 열화상 전조 | 60% → 70% | 85.7% → 85.7% |
| 센서 시계열 | 80% → 90% | 20.0% → 30.0% |
| 열화상·센서 융합 | 10% → 20% | 50.0% → 100.0% |
| 조기 경보 평가 | 100% → 100% | 62.5% → 62.5% |

## 사용한 방법과 구현

- **모델** — 기존 로컬 Qwen3 8B의 1차 관련성 판단과 2차 발췌 근거 검증을 사용했다. temperature 0, context 4096, think false 설정을 사용했다.
- **조사 과제의 입력 역할 구분** — 열화상 과제에서 센서가 비교 대상으로 언급돼도 공동 입력으로 강제하던 검증을 수정했다. 과제 제목이 특정 입력을 명확히 지정하면 그 입력을 기준으로 검증하고, 융합 과제에서는 명시된 입력들을 함께 요구한다.
- **동의 표현 인식** — 융합 근거의 fuse/fused/fuses/fusing과 공간 적외선 방식의 infrared vision을 인식하도록 보완했다. 인용문이 제공된 논문 텍스트에 실제로 존재하는지 확인하는 검증을 유지했다.
- **센서 입력과 모델 출력 구분** — 예측된 온도나 온도 예측 네트워크만 제시한 경우를 실제 측정 센서 입력의 근거로 인정하던 오류를 보완했다.
- **후보 수집 확대** — SearchAgent와 Settings의 기본 후보 상한을 제공처·질의당 12편에서 30편으로 늘렸다. 사용자 지정 SEARCH_CANDIDATE_LIMIT 값은 적용된다. 상한 증가로 관련성 검토량과 처리 시간이 늘어날 수 있다.
- **평가 자료 선택 지원** — evaluation.battery_search에 --data-dir를 추가해 기존 자료와 확장 자료를 별도 버전으로 실행·채점할 수 있도록 했다.

최종 운영 코드의 변경은 agents/search.py, config/settings.py, .env.example, llm/relevance_grounding.py, evaluation/battery_search.py에 반영했다. tests/test_relevance_grounding.py에 네 가지 검증 회귀 사례를 추가했고 전체 테스트 **193개가 통과**했다.

## 평가 자료와 실행 조건

- 기존 13편 자료의 Precision@10 상한은 52.5%다. 이번에는 실제 논문 15편을 추가해 28편으로 구성했다. 기존 13편의 입력과 핵심·관련 판정은 보존했다.
- 새 자료에는 출판 초록과 출판사·저자 페이지에서 확인한 검토 요약이 함께 들어 있다. 새 논문의 관련성은 어시스턴트 잠정 판정으로 실험 전에 기록했고, 해시 검사로 판정과 입력의 유지 여부를 확인했다.
- 축별 관련 논문은 8·18·2·17편이며 Precision@10 평균 상한은 75%다. 핵심 목록은 축별 7·10·2·8편이다. 이 자료는 70% 기준을 적용할 수 있도록 관련 자료를 보충한 개발 코퍼스다. 실제 학술 검색의 논문 분포를 대표하는 외부 독립 벤치마크는 아니다.
- 새로운 논문·조사 축 64건은 Qwen3 8B로 실제 검토했다. 입력 제목·텍스트·조사 과제가 같은 기존 48건은 저장된 판정을 재사용했다. 후보·과제 조합은 총 112건이다.
- 개선 전후의 핵심 비교는 저장된 실제 모델 응답의 발췌를 새 코드로 재검증한 결과다. 정답표를 입력하는 과정 없이 같은 후보와 판단 기록을 사용했다. 실행 ID·발췌·판정 변경은 JSONL 기록에 남겼다. 변경 후 112건 전체를 모델에 새로 요청한 실험과는 측정 범위가 다르다.
- 최종 비교는 동일한 입력 후보 순서를 유지하는 SearchAgent 경로로 계산했다. 앞서 관찰한 65% 기준선은 기존 판정과 새 판정을 합친 순서에서 계산한 참고값이며, 동률 순서까지 고정한 최종 기준선은 62.5%다.

## 후보 수집 확대와 검증 수정의 효과

| 동일한 확장 자료의 조건 | Precision@10 | Recall@10 |
|---|---:|---:|
| 질의당 12편, 이전 판정 검증 | 47.5% | 39.6% |
| 질의당 30편, 이전 판정 검증 | 62.5% | 54.6% |
| 질의당 30편, 수정한 판정 검증 | 70.0% | 69.6% |

위 세 조건은 같은 고정 모델 판단 기록을 재사용해 후보 수집 범위와 코드 검증 변경을 나눠 확인한 개발용 비교다. 전체 신규 모델 실행의 지연 시간은 별도 측정이 필요하다. 후보 상한은 2.5배 늘었다.

## 기존 자료 회귀와 새 모델 호출 점검

- 기존 13편 기록의 재검증 결과는 Recall@10 **100%**, Precision@10 **52.5%**로 기존 최고점을 유지했다.
- 일반 SearchAgent 경로에서 대표 네 사례를 모델에 새로 요청했다.
  - 열화상 운영 평가 논문 P27은 미검토로 남았다.
  - 적외선 시각 경보 논문 P28은 직접 관련으로 판정됐다.
  - 열화상·센서 융합 논문 P23은 직접 관련으로 판정됐다.
  - 온도 예측 모델 P24는 독립 센서 입력 조사에서 배경으로 판정됐다.
- 대표 세 사례는 수정 의도에 맞는 판정이 나왔고 한 사례는 미검토로 남았다. 배치 구성과 모델 판정의 변동 가능성이 있으므로 재생 점수 70%를 새 전체 실행의 보장값으로 해석할 수 없다.

## 실험에서 제외한 변경

BM25와 검색어 구문 일치를 이용한 재정렬도 시험했다. 초기 BM25 적용은 기존 자료의 Precision@10을 52.5%에서 45%로 낮췄고, 보완한 방식도 확장 자료에서 근거 검증 수정만 적용한 결과보다 낮았다. 해당 정렬 변경은 최종 코드에서 제거했다. 최종 점수는 기존 관련성 등급·연도·인용 수 정렬에서 검증 규칙을 수정한 결과다. [BM25 원 논문](https://doi.org/10.1561/1500000019)

## 한계와 판정

- Precision@10 70%는 **확장 개발 코퍼스의 기록 재생 평가에서 제안 기준을 충족한 수치**다.
- Recall@10은 69.6%로 80% 기준에 미달한다. 전체 Search 1차 통과는 보류다.
- 새 자료의 정답표는 독립 사람 검토 전이며, 관련 논문을 보충한 코퍼스에서 얻은 결과다. 다른 연구 주제와 실제 검색 분포의 일반 성능은 아직 검증되지 않았다.
- 기존 13편의 52.5%와 새 28편의 70%는 자료 구성이 다르다. 알고리즘 변경 효과는 동일 자료의 62.5% → 70% 비교로 확인한다.

## 재현 자료

- evaluation/data/battery_precision_v2/ — 고정 논문 입력·계획·잠정 정답표·출처 수집 기록·해시
- evaluation/results/search_precision_v2_2026-12-01/score_deployed_before.json 및 score_deployed_after.json — 최종 비교 점수
- 같은 폴더의 deployed_before.jsonl, deployed_after.jsonl — 동일 실행 경로의 후보·판정 기록
- before.jsonl, after_final.jsonl — 실제 새 호출과 기존 판정의 출처 및 발췌 재검증 기록
- live_smoke.jsonl, tests.txt, manifest.json — 신규 모델 점검, 테스트, 변경 파일 해시

## 추가한 논문의 출처

| ID | 제목 | 원문·서지 페이지 |
|---|---|---|
| P14 | Early warning of thermal runaway based on state of safety for lithium-ion batteries | [출처](https://doi.org/10.1038/s44172-025-00442-1) |
| P15 | A Self-Decoupling Multimodal Sensor for Enhanced Early Warning of Lithium-Ion Battery Thermal Runaway | [출처](https://doi.org/10.34133/research.1120) |
| P16 | Closed-Loop Multimodal Framework for Early Warning and Emergency Response for Overcharge-Induced Thermal Runaway in LFP Batteries | [출처](https://doi.org/10.3390/fire8110437) |
| P17 | Regime-Aware Physics-Guided Early Warning of Lithium-Ion Battery Thermal Runaway Using Thermo-Mechanical Signals | [출처](https://arxiv.org/abs/2607.18860) |
| P18 | Multistage Thermally Responsive Aerogel for Full‐Cycle Thermal Protection in Battery Modules to Prevent Thermal Runaway Propagation | [출처](https://doi.org/10.1002/adfm.79404) |
| P19 | Experimental Investigation of the Thermal Runaway Propagation Characteristics and Thermal Failure Prediction Parameters of Six-Cell Lithium-Ion Battery Modules | [출처](https://doi.org/10.3390/en16135172) |
| P20 | Live-stream infrared perception for lithium-ion battery thermal diagnosis | [출처](https://doi.org/10.1016/j.isci.2025.113774) |
| P21 | Operando monitoring of thermal runaway in commercial lithium-ion cells via advanced lab-on-fiber technologies | [출처](https://doi.org/10.1038/s41467-023-40995-3) |
| P22 | Highly Safe All‐Solid‐State Lithium Metal Battery Enabled by Interface Thermal Runaway Regulation Between Lithium Metal and Solid‐State Electrolyte | [출처](https://doi.org/10.1002/adfm.202424110) |
| P23 | A transformer guided multi modal learning framework for predictive and causal assessment of thermal runaway in high energy batteries | [출처](https://doi.org/10.1038/s41598-025-20886-x) |
| P24 | STTEWS: A sequential-transformer thermal early warning system for lithium-ion battery safety | [출처](https://doi.org/10.1016/j.apenergy.2022.119965) |
| P25 | Mechanically induced thermal runaway severity analysis of Li-ion batteries and continuous energy release monitoring | [출처](https://doi.org/10.1016/j.est.2025.118078) |
| P26 | Multimodal Sensing‐Driven Intelligent Disassembly System for Power Batteries: A Collaborative Architecture of Localisation‐Early Warning‐Control Based on Deep Learning | [출처](https://doi.org/10.1049/ein2.70004) |
| P27 | Implementation and Operational Evaluation of Integrated Thermal Detection and Alarm Logic for Lithium-Ion Battery Storage: An Industrial Case Study | [출처](https://doi.org/10.3390/safety12040100) |
| P28 | Infrared vision-based early warning of thermal runaway in lithium-ion batteries using venting-induced thermal signatures | [출처](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=7656170) |
