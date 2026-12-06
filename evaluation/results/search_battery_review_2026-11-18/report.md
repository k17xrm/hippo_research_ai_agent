# 배터리 주제 Search 평가 — 2026-11-18

현재 결과는 모델 설계에 필요한 선행연구를 충분히 확보한 상태로 보기 어렵다.
3편 모두 배터리와 관련은 있지만, 열화상·센서 융합으로 열폭주를 조기 예측한다는
전체 목표에 직접 대응하는 설계 근거는 이번에 확인하지 못했다. 평가 방법에 참고할
논문 1편과 배경 자료 2편으로 해석하는 것이 적절하다.

## 대상과 한계

사용자의 VS Code TUI에서 **09:23:24에 완료된 실제 배터리 검색**을 확인했다.
과거 의료 영상 ViT 평가나 개발용 smoke 결과를 이번 결과로 사용하지 않았다.
연구 목표는 화면에 표시된 “배터리 열폭주 조기 예측 모델 설계”이며 검색어에서
열화상·센서·다중 입력 융합·평가·전처리의 5개 조사 축을 확인했다.
입력의 보이는 뒷부분에는 셀 97개, 셀당 최소 1,100개 데이터라는 조건이 있다.
긴 원래 입력의 앞부분과 Planner 전체 과제 목적은 확보하지 못했다.

이는 화면 기록과 출판사 자료를 대조한 **한 실행의 사후 진단**이다. 원래 세션의
전체 JSON·원본 모델 응답·HTTP 응답은 디스크에서 찾지 못했다. `observations.json`은
화면에서 읽은 값의 전사이며 원본 세션을 재구성한 파일이 아니다.
앱의 자동 관련성 라벨을 독립 정답으로 쓰지 않았다. 검토는 이 답변을 작성한 AI가
수행했으며, 연구자 독립 판정이나 정식 검색 벤치마크가 아니다.

## 측정 결과

| 항목 | 결과 | 해석 |
|---|---:|---|
| 고유 후보 | 3편 | 모두 Semantic Scholar 검색 경로 |
| 후보를 확보한 과제 | 1/5, 20% | task4에만 3편, 나머지 0편. 관련성/recall 지표는 아님 |
| 전체 API 정상 응답 | 11/20, 55% | 정상 0건 포함 |
| 후보가 있었던 정상 응답 | 1/20, 5% | API 가용성과 구분 |
| 앱 라벨 | 직접 1 / 배경 1 / 미검토 1 | 잠정 자동 판정 |
| 앱 관련성 판정 완료 | 2/3, 66.7% | 형식상 완료 비율이며 정확도가 아님 |
| 전체 설계 목표에 부합한다고 확인한 후보 | 0/3 | 부분 참고 자료는 있음. 실제 관련 논문이 없다는 뜻은 아님 |
| Recall / nDCG / 일반화된 정확도 | 산출 불가 | 독립 정답 집합·다중 주제 평가 없음 |
| 응답 시간 / 토큰 / 모델 로딩 시간 | 확인 불가 | 이번 실행의 원본 호출 기록이 저장되지 않음 |

| 소스 | 정상 응답 | 정상 0건 | 실패 | 확보 후보 |
|---|---:|---:|---:|---:|
| Semantic Scholar | 1/10, 10% | 0 | 9건, 모두 429 | 3편 |
| arXiv | 10/10, 100% | 10 | 0 | 0편 |

정상 응답 100%가 검색 품질 100%를 뜻하지 않는 사례다. 화면의 `COMPLETED`도
작업 종료를 뜻한다. 현재 오케스트레이터는 모든 과제 검색이 실패한 경우만 전체
실패로 표시하므로, 부분 실패·결과 부족 상태에서도 완료가 표시될 수 있다.

## 논문별 판정

1. **Explainable and Optuna-Optimized Machine Learning for Battery Thermal Runaway Prediction Under Class Imbalance Conditions**
   — 전체 목표에는 부분 참고, task4 평가 방법에는 유용.
   구조화된 특성으로 열폭주 원인을 분류하고 불균형 처리와 모델 성능을 비교한다.
   열화상·센서 융합이나 사건 전 특정 시간만큼 미리 예측하는 과제를 입증한 것은
   아니므로 앱의 “직접 관련”을 전체 설계 적합성으로 확대하면 안 된다.
   출판사 초록 및 방법·결과·결론 일부를 확인했다.
   [원문: Thermo](https://www.mdpi.com/2673-7264/5/3/23).
2. **Comprehensive Digital Twin for Lithium-Ion Battery Cell Behavior Modeling**
   — 배경 자료.
   출판사 제공 초록은 열 물리 모델·등가회로·축소 모델을 결합한 디지털 트윈과
   보호 동작을 다룬다. 요청한 입력 융합이나 조기경보 평가의 직접 근거는 확인하지
   못했다. 학회 초록이므로 상세 연구 논문과도 구분해야 한다.
   [출판사 제공 Crossref 초록](https://api.crossref.org/works/10.1149/MA2025-01271514mtgabs),
   [저자 소속 기관 기록](https://www.vut.cz/en/people/marek-sedlarik-203338/publikacni-vysledky).
3. **Physics-Informed Digital Twin Model for Lithium-Ion Batteries**
   — 배경 자료.
   출판사 제공 초록은 리튬 도금·SEI 성장과 충전 조건에 따른 열화를 모사하는
   단일 입자 모델을 설명한다. 요청한 영상 융합 예측기나 조기경보 평가가 확인되지는
   않는다. 학회 초록이다. 앱의 원래 “미검토”는 그대로 보존하고 이 외부 판정을
   별도로 기록했다.
   [출판사 제공 Crossref 초록](https://api.crossref.org/works/10.1149/MA2025-023480mtgabs).

## Semantic Scholar 결과만 보이는 이유

현재 직접 연결된 검색 어댑터는 **Semantic Scholar와 arXiv 두 개**다
(`agents/search.py:127`). CVF·IEEE Xplore·Google Scholar 직접 검색은 구현되지 않았다.
이번에는 arXiv 10회가 모두 0건이어서 Semantic Scholar의 유일한 정상 응답에서
얻은 3편만 화면에 남았다. 병합 과정에서 arXiv 결과를 버렸다는 근거는 없다.

검색 경로와 게재처는 다르다. 이번 검색 경로는 Semantic Scholar지만 실제 게재처는
Thermo 1편과 ECS Meeting Abstracts 2편이다. CVPR는 학술대회이며 CVF에서 공개
논문을 제공하고 최종 proceedings는 IEEE Xplore에도 있다.
[CVF 공식 안내](https://openaccess.thecvf.com/).
따라서 서로 다른 서비스 수와 서로 다른 고유 논문 수를 구분해 평가해야 한다.

## 원인 진단과 다음 개선 후보

- **확인한 구현:** `tools/arxiv.py:25–28`은 검색어의 모든 토큰을 `AND`로 연결한다.
  이번 검색어는 9–14개 토큰이고 `state prediction`, `multi-modal data` 등의 공통
  문구를 여러 과제에 반복한다. 주제 보존을 위해 모든 핵심 문구를 추가한 처리와
  결합해 조건이 과도하게 좁아질 수 있다. arXiv 전부 0건의 유력한 원인이지만,
  검색어 완화 대조 실행은 하지 않았으므로 인과관계를 확정하지 않는다.
  [arXiv 검색 연산자 공식 문서](https://info.arxiv.org/help/api/user-manual.html).
- **확인한 API 문제:** Semantic Scholar 요청 90%가 429다. API 키 사용 여부·출처별
  요청 속도·서버의 제한 정책을 확인할 필요가 있다. 이번 화면만으로 키가 없었다고
  단정할 수 없다. API가 실패한 과제를 정상 0건과 구분해서 다뤄야 한다.
- **계획과 검색어:** 영상·센서·융합·평가·전처리라는 조사 축은 목표와 맞지만 실제
  후보는 평가 과제에만 몰렸다. 검색어에는 셀 단위 분할·셀 수가 적을 때의 일반화·
  조기경보 시간 같은 설계 조건이 드러나지 않는다. 전체 Planner 원본이 없으므로
  Planner 자체에서 이를 누락했다고 확정하지는 않는다.
- **추천 우선순위:** arXiv 검색식을 핵심 조건+동의어 묶음으로 바꾸고 0건일 때
  단계적으로 완화하는 방안, 429 처리, 검색 소스 추가 순으로 검토하는 것이 좋다.
  소스만 추가해도 동일하게 지나치게 좁은 검색식을 쓰면 후보 부족이 남을 수 있다.
- **소스 확장 후보:** 배터리 공학 논문에는 IEEE Xplore 직접 검색, 폭넓은 메타데이터
  보완에는 OpenAlex/Crossref, 영상 방법론에는 CVF를 검토할 수 있다. 이들은 아직
  연결되지 않았다. [IEEE 공식 API](https://developer.ieee.org/),
  [OpenAlex 공식 문서](https://docs.openalex.org/), [Crossref 공식 API](https://www.crossref.org/documentation/retrieve-metadata/rest-api/).
  Google Scholar는 공식 도움말에서 대량 접근을 제공하지 않는다고 명시하므로
  단순 자동 크롤러 추가 대상으로 가정하지 않는다.
  [Google Scholar 공식 도움말](https://scholar.google.com/intl/us/scholar/help.html).

이번 작업은 평가 자료만 새 폴더에 작성했다. 앱 코드와 기존 결과를 수정하거나
원래 검색을 다시 실행하지 않았다. 출판사 제공 초록 원본은 `crossref_*.json`,
논문별 판정은 `paper_reviews.json`, 계산된 지표는 `report.json`에 저장했다.
