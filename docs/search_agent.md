# Search Agent 구현

## 기획서에서 가져온 범위

두 기획서의 Search 역할인 검색어 생성 → 논문 검색 → 후보 수집 → 중복 제거를 구현했다.
2차 기획서의 고정 4개 배터리 분야는 예시로 취급하고, 현재 Planner가 생성하는 3~6개 과제에 동적으로 대응한다.
이번 범위는 메타데이터·초록 후보 수집이다. Analysis, Critic, Synthesis, 매일 신규 논문 감지, SQLite/Vector Store는 후속 단계다.

참고 원문:

- `/Users/jiwoo/Downloads/연구_지원_에이전트_시스템_개발기획서_202221066_김지우.pdf`의 전체 시스템 흐름: Search는 검색어 생성·검색·수집·중복 제거를 담당하며 Shared State를 공유한다.
- `/Users/jiwoo/Downloads/2차기획서_202221066김지우 (3).pdf`의 Workflow와 Feedback Loop: 조사 과제로 분해한 뒤 검색을 실행하고, 나중에 Critic이 추가 검색을 요청한다.

## 동작 순서

```text
사용자 연구 질문
  → 기존 PlannerAgent: ResearchPlan, 과제 3~6개
  → OllamaSearchQueryGenerator: 전체 질문·연구 목표·모든 과제를 함께 전달
  → SearchQueryPlan: 과제마다 영어 키워드 검색어 1~2개
  → SearchAgent: 과제별 두 출처 검색
      ├ Semantic Scholar: relevance search, 선택적 API key
      └ arXiv: 명시적인 all:"keyword" AND 구문, relevance 정렬
  → 과제별 중복 제거
  → Orchestrator에서 과제 간 중복 제거
  → ResearchState: 후보 논문·검색 계획·출처·질의·오류·검색어 생성 호출 원본
  → CLI/TUI 표시, CLI --output으로 새 JSON 저장
```

## 기존 코드에서 보완한 점

1. 기존 검색은 과제 제목과 목적을 문장 그대로 이어 붙였고, 원래 연구 주제가 빠질 수 있었다.
   새로운 라이브 흐름은 기존 로컬 Ollama의 qwen3:8b를 한 번 호출해 모든 과제의 짧은 영어 검색어를 만든다.
   한국어 입력을 영어 학술 용어로 바꾸고 원래 주제를 유지하도록 프롬프트에 명시했다.
   실제 검색 품질을 보장하는 의미 검증은 아직 아니며, 생성된 질의는 결과 JSON에서 확인할 수 있다.
2. 생성된 과제 ID 집합이 Planner의 ID 집합과 정확히 같은지 검사한다.
   누락·추가·중복 ID, 빈 질의, 한글 질의, 중복 질의, 과도하게 긴 질의를 거절한다.
3. 기존 `num_gpu=-1`, `temperature=0`, `num_ctx=4096`, `think=False` 설정을 유지했다.
   Planner 프롬프트·Planner 생성 로직·평가 코드·기존 평가 원본은 변경하지 않았다.
4. 출처 내부에서는 직렬 요청으로 간격을 적용한다. arXiv는 최소 3초, Semantic Scholar는 최소 1초다.
   HTTP 429와 일시적 서버/네트워크 오류는 최대 1회 재시도한다. Retry-After를 존중하며 30초보다 긴 대기를 요청받으면 조기 재시도하지 않고 오류를 남긴다.
   HTTP 400/401/403 등 영구 오류는 재시도하지 않는다. 네트워크 요청 제한은 회당 20초다.
5. DOI URL·대소문자 차이를 정규화한다. DOI·출처 ID·버전을 제거한 arXiv ID로 먼저 합치고,
   그 뒤 정규화된 제목으로 합친다. 서로 다른 DOI가 알려진 동명 논문은 제목만으로 합치지 않는다.
   중복을 합쳐도 각 출처 ID·URL·검색어와 어떤 과제에서 발견했는지 유지한다.
6. 논문별 초록·저자·연도·DOI·arXiv ID·인용 수는 출처가 제공한 값만 저장한다.
   없는 값은 null/빈 목록으로 두며 LLM이 논문 정보를 작성하지 않는다.
   인용 수와 연도 순서는 탐색용 표시 순서이며 관련성·과학적 품질 점수가 아니다.
7. 정상 0건, 일부 요청 실패, 모든 요청 실패를 구분한다.
   한 출처의 실패는 다른 출처의 결과를 지우지 않는다. 모든 과제가 실패하면 전체 상태가 ERROR가 되고 CLI 종료 코드는 1이다.
   각 source/query의 결과 수·오류·경과 시간·완료 시각을 SearchAttempt에 남긴다.
8. 과제 동시성은 최대 2개다. 출처별 rate limiter는 같은 SearchAgent의 과제들 사이에서 공유된다.
   여러 별도 프로그램을 동시에 실행할 때의 전역 요청 제한까지 조정하는 기능은 없다.

## 파일별 역할

| 파일 | 역할 |
|---|---|
| `schemas/search.py` | 과제별 영어 검색어의 스키마와 구조 검증 |
| `prompts/search.md` | 도메인에 고정되지 않는 검색어 생성 규칙 |
| `llm/search.py` | 로컬 Ollama 한 번 호출, 실제 요청·응답 기록 |
| `agents/search.py` | 소스 검색 조합, 부분 실패 처리, 출처를 보존하는 중복 제거 |
| `tools/base.py` | 직렬 요청, 간격, 제한된 재시도 |
| `tools/arxiv.py`, `tools/semantic_scholar.py` | 출처별 요청과 메타데이터 파싱 |
| `core/state.py`, `core/orchestrator.py` | Planner 이후 호출, 검색 이력·통합 후보 관리 |
| `main.py`, `ui/cli.py`, `ui/tui/*` | 기본 통합 실행, 후보·오류 표시, CLI JSON 저장 |

## 실행

기존 가상환경과 로컬 Ollama 서버 및 qwen3:8b를 사용한다.

```bash
source .venv-mac/bin/activate
python main.py --cli --output output/search/session-001.json
```

명령 후 연구 주제를 입력한다. 같은 출력 파일은 덮어쓰지 않으며 새 이름을 사용해야 한다.
`--output`은 CLI 전용이다. 검색어 생성이 실패한 세션도 가능한 상태와 호출 원본을 저장한다.

```bash
python main.py
```

일반 실행에서는 RESEARCH TOPIC에 주제를 입력하면 Orchestrator가 Planner → Search를 자동 실행한다.
CLI/TUI는 Search Agent를 직접 구성하지 않고 Orchestrator에 실행을 맡긴다.
`--search`는 더 이상 필요하지 않으며, 이전 실행 명령과의 호환을 위해서만 인자로 허용한다.
`--mock`은 외부 API를 호출하지 않는 기존 오프라인 Planner 데모다.

필요하면 환경에 `SEMANTIC_SCHOLAR_API_KEY`를 설정할 수 있다. 키는 요청 헤더에만 사용하며
논문 결과나 저장되는 검색어 생성 기록에 넣지 않는다. 공개 API는 키 없이도 시도하지만 공용 제한으로 실패할 수 있다.

## 다음 Agent와 연결할 계약

- `ResearchState.papers`: 전체에서 중복 제거한 후보와 출처. Analysis 입력으로 전달할 수 있다.
- `ResearchState.search_results`: 과제별 질의·논문·상태·요청 이력.
- `SearchAgent.run(task, queries=[...])`: 나중에 Critic이 특정 과제의 추가 검색어를 명시해 재호출할 수 있다.
- 현재는 메모리 상태와 명시적인 JSON 내보내기이며 DB 영속성·자동 재개·피드백 반복은 구현하지 않았다.

## 검증

일반 pytest는 실제 LLM·논문 API를 호출하지 않는다.

```bash
python -m pytest -q -p no:cacheprovider
```

검증 내용: 질의와 원래 질문 전달, 과제 ID 누락·추가 검증, 검색 스키마, DOI 없는 중복과 arXiv 버전,
출처 보존, DOI 충돌, API 0건과 실패 구분, 부분 실패, 전체 실패 이력,
HTTP 응답 파싱, arXiv 오류 피드, Retry-After/요청 간격, 영구 오류 재시도 방지,
과제 동시성 2개, 과제 간 중복 제거, CLI 저장·덮어쓰기 방지, TUI 검색 완료·다시 입력.

기본 통합 흐름 변경 후 자동 테스트 76개가 통과했다. 실제 외부 API 호출은 별도 승인한 예시의 첫 과제만 검증했다. 로컬 검색어 생성은 약 10.65초, arXiv는 후보 4건을 반환했고 Semantic Scholar는 HTTP 429로 부분 실패했다.

실행 상세: [Search 실제 검증 보고서](../output/search/live_2026-11-17_231134/report.md), [실제 검색 결과 JSON](../output/search/live_2026-11-17_231134/result.json).

## API 근거

- arXiv 검색 구문과 Atom 응답: https://info.arxiv.org/help/api/user-manual.html
- arXiv 최소 3초·단일 연결 지침: https://info.arxiv.org/help/api/tou.html
- Semantic Scholar 검색·제한·키: https://webflow.semanticscholar.org/product/api/tutorial

## 2026-11-18 기본 실행 흐름 변경

사용자 요청: 연구 주제를 입력하면 Orchestrator → Planner → Search가 한 흐름으로 이어져야 한다.

- LIVE 모드의 Search는 기본 실행이다. 별도 실행 옵션이 필요하지 않다.
- Search 구성과 호출 순서는 Orchestrator가 담당한다. 테스트용 Search 의존성 주입은 유지한다.
- Planner의 계획 생성·검증이 성공한 뒤에만 Search를 실행한다.
- 오프라인 데모는 내부적으로 검색을 끈다. Planner 평가 코드는 계속 PlannerAgent를 직접 호출한다.
- 기본 실행 명령·CLI·TUI의 연결, Planner 실패 시 검색 중단, 오프라인 데모를 포함해 76개 테스트가 통과했다.
- 이번 변경 검증에서 실제 외부 검색을 반복 실행하지 않았으며, 기존 평가·실제 검색 원본은 보존했다.


## 과제별 근거 재정렬

기본 실행은 검색·초록 보강·관련성 검토 뒤 `OllamaEvidenceRanker`를 호출한다. 관련성 라벨과 검색 제공처의 정상 응답 여부는 별개로 유지한다.

- 필수 영상·융합 입력은 초록에서 확인하며, 실험을 관찰하기만 한 카메라는 공동 입력으로 인정하지 않는다. 조건에 맞는 후보가 10편 이하면 해당 후보를 우선한다.
- 비영상 센서 과제에서는 실제 측정 스트림 또는 진단법의 근거를 먼저 확인한다. 영상 기반 온도 예측, 주변 온도 시뮬레이션, 외부 압력 패키지 표현만으로는 센서 입력을 인정하지 않는다. 원래 후보와 라벨은 보존하고 선택 순서만 조정한다.
- 후보가 많으면 Qwen3 8B의 추론 모드로 한 편씩 과제의 조사 목적에 대한 근거 유용성을 평가한다. 전체 연구 주제의 모든 입력을 각 논문에 요구하지 않으며 대안 조건을 구분한다.
- 비교를 요구하는 조사 목적에서는 초록에 명시된 비교·기준 신호·같은 문장 내 시뮬레이션/실험 검증을 참고 문헌 선택 근거로 우선한다. 모델 점수는 보존하고 `selection_anchor`에 원문 근거를 기록한다.
- 유용성과 제목 중복을 함께 고려한 MMR로 상위 10편을 선택한다. lambda=0.8, 비교·데이터 역할 보너스=0.08이다. 정답표와 핵심 논문 ID는 입력하지 않는다.
- `SearchResult.ranking_method`, `ranking_calls`, `ranking_errors`에 선택 방식·실제 요청/응답·오류를 저장한다. 잘못된 ID·형식·타임아웃이나 후보 내용 변경은 기존 순위로 복구한다.
- 통합 후보 목록은 과제별 상위 결과를 RRF(k=60)로 합친다. 축별 Recall@10·Precision@10 평가는 통합 목록이 아닌 각 과제의 결과를 사용한다.
- 후보별 추가 로컬 모델 호출 때문에 지연이 늘어난다. 모델과 제한 시간은 `Settings`를 사용한다. 개발 실행 환경의 `LLM_TIMEOUT`은 600초이며, 코드의 기본 제한 시간은 60초다.

평가 기준과 실제 요청 원본은 `evaluation/results/search_joint_gate_2026-12-01/`에 보존한다. 고정 28편에 대한 개발 평가와 새 논문을 검색하는 외부 API 전체 평가는 구분해야 한다.
