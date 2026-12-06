# Research Hippo v0.1.0

Research Hippo는 연구 질문을 조사 과제로 나누고 논문을 찾는 Python 기반 연구 도구입니다. Planner 다음에 Search가 자동 실행됩니다. TUI는 검색 뒤 공개 PDF를 확보한 우선 후보의 원문을 분석하고, 같은 PDF를 사용해 Critic 검토를 실행합니다.

> 연구 주제를 입력하면 Orchestrator가 Planner의 계획 생성 후 Search를 자동 실행합니다. 논문 메타데이터·초록 후보까지 수집하며, 원문 분석과 근거 검토는 후속 단계입니다.

## 아키텍처와 현재 범위

```text
User → Rich CLI / Textual TUI → ResearchOrchestrator
                                  ↓
                         PlannerAgent → ResearchPlan 검증
                                  ↓
                         영어 검색어 생성 → SearchAgent
                                  ↓
                         arXiv / Semantic Scholar
                                  ↓
                         중복 제거 → ResearchState → UI
```

현재 구현:

- 입력 언어와 연구 분야에 맞춰 3~6개 조사 과제를 만드는 Planner Agent
- Pydantic v2 기반 스키마, 중복 ID 및 공백 검증
- 세션별 ResearchState와 UI 독립적인 AgentEvent
- Ollama Structured Outputs 연동
- API 없이 동작하는 입력 대응형 Mock Demo Mode
- Rich CLI와 비동기 Worker 기반 Textual TUI
- 재사용 가능한 분홍색 하마 AgentCard
- 네트워크가 필요 없는 pytest 테스트

기본 LIVE 실행에서 Planner → 영어 검색어 생성 → 학술 검색 → 출처를 보존한 중복 제거 → 상태·화면 출력이 자동으로 이어집니다. [Analysis 실행 방법](docs/analysis_agent.md#구현-사용법)에서 독립 실행과 Search 결과에 PDF를 연결하는 방법을 확인할 수 있습니다.

검색 기능의 설계·제한·테스트는 [Search Agent 구현 문서](docs/search_agent.md)에 정리했습니다.

## 폴더 구조

```text
agents/       BaseAgent, PlannerAgent, SearchAgent
config/       환경변수 설정
core/         Orchestrator, State, Event
llm/          Ollama/Mock LLM Client
prompts/      코드와 분리된 Planner Prompt
schemas/      Pydantic 전달 모델
ui/           Rich CLI 및 Textual TUI
tests/        단위·통합 테스트
main.py       argparse 실행 진입점
```

## 설치

Python 3.11 이상이 필요합니다.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[dev]'
```

## 환경변수

로컬 Ollama를 사용할 때 `.env`로 모델과 서버 주소를 설정합니다.

```bash
cp .env.example .env
```

```dotenv
LLM_PROVIDER=ollama
LLM_MODEL=qwen3:8b
LLM_TIMEOUT=120
OLLAMA_HOST=http://127.0.0.1:11434
```

## 실행

기본 모드는 TUI입니다. Ollama 앱을 켜고 실행한 뒤 RESEARCH TOPIC에 주제를 입력하면 계획 생성, 논문 검색, 공개 PDF 확보 및 원문 분석이 순서대로 실행됩니다.

```bash
python main.py
python main.py --tui
python main.py --cli
```

API 키와 네트워크 없이 발표용 Demo Mode를 실행할 수 있습니다.

```bash
python main.py --tui --mock
python main.py --cli --mock
```

`--cli`와 `--tui`는 동시에 사용할 수 없으며 argparse가 오류를 출력합니다. LIVE 모드에서 Ollama 서버 또는 모델에 연결하지 못하면 오류를 안내합니다.


일반 CLI 실행도 계획 생성과 논문 검색을 자동으로 수행합니다. 로컬 Ollama 서버와 인터넷 연결이 필요합니다.

```bash
python main.py --cli --output output/search/session-001.json
python main.py --tui
```

`--output`은 `--cli`와 `--analyze`에서 새 JSON 파일을 만듭니다. `--mock`은 외부 API를 호출하지 않는 Planner 데모입니다.

로컬 PDF 분석에는 Ollama와 Poppler의 `pdftotext`가 필요합니다.

```bash
python main.py --analyze paper.pdf --output output/analysis.json
```

## 테스트

일반 테스트는 실제 Ollama 서버를 호출하지 않습니다.

```bash
pytest -q
```

CLI를 빠르게 확인하려면 다음처럼 입력을 전달할 수 있습니다.

```bash
printf 'Vision Transformer의 최근 연구 동향\n' | python main.py --cli --mock
```

## 향후 개발 계획

1. 검색 품질 평가와 후보 관련성 필터 보완
2. 검색 이력의 DB 영속화와 재개
3. Analysis 원문 대조 평가 확대 및 PDF 확보율 개선
4. Critic이 제안한 조치를 실행하는 제한된 재검색·재분석 루프 추가
5. 영속 저장소, 재개 가능한 세션, 평가와 관측성 도입

새 Agent는 BaseAgent의 비동기 실행 및 동일한 AgentEvent 계약을 사용하고 Orchestrator에 단계적으로 연결할 수 있습니다.


## Critic 주장 검토

`python -m tools.critic_cli --case CASE.json --pdf P01=paper.pdf --output critic.json`으로 주장 ID·논문 ID가 포함된 사례를 원문 PDF와 대조할 수 있습니다. 결과에는 주장별 오류 유형·조치·근거, 원문 해시, 인용 위치 경고가 기록됩니다. 고정 개발 평가와 1차 기준은 [Critic 보고서](evaluation/results/critic_first_gate_v3_2026-12-02/report.md)에 정리했습니다. 현재 개발 점수는 탐지 Precision·Recall·조치 정확률 각각 100%이며, 사람이 검토하지 않은 반복 개발 사례 8건의 잠정 결과입니다.

### TUI 원문 분석

직접 관련 후보를 우선해 최대 8편에서 공개 PDF를 찾아보고, 확보한 PDF는 최대 3편 분석합니다. 직접 관련 판정이 없는 후보는 미검토 후보에서 보완하며 기존 Search 판정은 보존합니다. 공개 PDF의 제목을 후보와 대조합니다. 확보 실패와 분석 근거 미확인은 각각 표시합니다.

검색 결과에 연결할 PDF가 있다면 `python main.py --tui --paper-pdf 'DOI=paper.pdf'`로 지정할 수 있습니다. 기존 `--cli --paper-pdf` 및 `--analyze`도 사용할 수 있습니다.

Analysis에 성공한 논문의 주장은 같은 PDF와 함께 Critic으로 전달됩니다. TUI와 PDF를 연결한 CLI는 주장별 후속 조치 제안을 표시합니다. CLI 세션 JSON은 판정과 실패 기록을 보관합니다. 조치 자동 실행과 최종 종합은 후속 단계입니다.
