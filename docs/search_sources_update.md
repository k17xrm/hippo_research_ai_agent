# Search 검색식·소스·요청 제한 변경

## 실행과 검색 소스

기존과 같이 Ollama를 켠 뒤 `python main.py`로 실행한다. 실행 중인 앱은 종료하고
다시 실행해야 변경된 코드가 적용된다. Planner → Search 흐름과 Ollama 설정은 같다.

기본 검색 소스는 Semantic Scholar, arXiv, OpenAlex, Crossref 네 곳이다.
`IEEE_XPLORE_API_KEY` 환경 변수가 설정되어 있으면 IEEE Xplore 직접 검색이 추가된다.
기존 `.env`는 수정하지 않았다. 필요한 키는 실행 전에 환경 변수나 `.env`에 사용자가
설정할 수 있다. Semantic Scholar와 OpenAlex의 키는 선택 사항이다.

| 환경 변수 | 용도 |
|---|---|
| `SEMANTIC_SCHOLAR_API_KEY` | Semantic Scholar 요청 인증 |
| `OPENALEX_API_KEY` | OpenAlex 요청 인증 |
| `IEEE_XPLORE_API_KEY` | IEEE Xplore 활성화 및 요청 인증 |

키는 결과·검색 시도 기록에 넣지 않는다. IEEE가 키 없이 검색되는 것처럼 표시하지
않는다. CVF 및 Google Scholar 직접 크롤러는 이번 변경에 포함하지 않았다.
CVPR/IEEE 등 게재처 정보가 응답에 있으면 검색 경로와 구분해 CLI/TUI에 표시한다.
색인별 수록 범위는 겹칠 수 있으며 소스 수가 고유 논문 수를 의미하지 않는다.

## 검색식과 0건 처리

arXiv에 긴 검색어의 모든 단어를 필수로 요구하던 방식을 바꿨다.

- 검증된 검색어 계획의 주제 키워드는 필수 조건으로 유지한다.
- 예측/forecasting, multimodal/multi-modal 등 표현 차이는 OR로 묶는다.
- 과제의 부가 키워드는 그중 하나 이상 일치하면 후보를 가져온다.
- 정상 0건일 때만 주제 키워드로 한 번 더 조회한다. 주제 키워드와 명시된 기간은
  유지하고 부가 키워드 조건만 제거한다. 과제 내 동일한 재검색은 중복 실행하지 않는다.
- API 실패에는 0건 재검색을 적용하지 않는다. 후보의 최종 관련성은 기존 검토기가
  원래 연구 질문과 과제로 판정한다. 판정 기준을 재검색에 맞춰 완화하지 않는다.
- 신뢰할 주제 키워드가 없는 직접 호출은 조건을 임의로 추정해서 제거하지 않는다.

세션의 검색 시도에는 원래 검색어(`original_query`), 실행 검색어(`query`), 소스별
검색식(`provider_query`), 단계(`primary`/`topic_fallback`)가 기록된다.

## 429와 통계

기존의 최대 한 번 재시도와 `Retry-After` 준수를 유지한다. 429 재시도가 소진되거나
서버가 30초 초과 대기를 요구하면 해당 소스를 최소 60초 또는 서버가 지정한 시간만큼
쉰다. 같은 검색 세션에서 다른 과제가 대기 중이더라도 그 소스에 새 요청을 보내지 않는다.
Semantic Scholar 키가 없을 때 요청 간격은 3초로 둔다.

쉬는 동안 요청하지 않은 시도는 `skipped=true`로 남기며 API 정상 응답률의 분모나
실패 횟수에 넣지 않는다. UI에 ‘대기 중 생략’으로 따로 표시한다. API 통계의 요청은
기존과 같이 재시도를 포함하는 논리적 검색 호출 기준이며, 개별 HTTP 재시도 횟수와 다르다.

외부 서비스의 요청 제한·연결 장애가 사라진다는 보장은 없다. 후보 0건이나 처리 완료가
관련 연구 없음 또는 검색 품질 검증 완료를 의미하지 않는다.

## 메타데이터 보존

Crossref는 학술지 논문·학회 논문·게시 논문 유형을 API에서 먼저 제한해 책이나 부속
파일만 상위 결과를 차지하는 일을 줄인다. JATS/HTML 초록은 텍스트로 읽는다.
OpenAlex 초록은 제공된 단어 위치에서 복원한다. IEEE의 월/연도 정보만 있는 날짜에는
임의의 일을 넣지 않는다. DOI와 arXiv ID로 기존 중복 제거를 적용하고 검색 경로를
모두 보존한다. 초록이 없으면 기존 정책대로 관련성 미검토로 남을 수 있다.

## 검증

관련 회귀 테스트와 실제 API 확인 기록은
`evaluation/results/search_provider_update_2026-11-18/`에 저장한다.
원래 사용자 입력이나 셀 데이터는 실제 확인에 사용하지 않았다. 공개 일반 검색어
`battery thermal runaway prediction`으로만 확인했다. 첫 실패 기록도 보존했다.

외부 API의 성공·실패는 코드 테스트와 분리해 보고하며, 이 확인만으로 논문 관련성이나
검색 누락률이 개선됐다고 결론 내리지 않는다. 기존 Planner·설정·평가 기록은 보존한다.

## 공식 문서

- [arXiv 검색 문법](https://info.arxiv.org/help/api/user-manual.html)
- [Crossref 검색·반복 필터의 OR 의미](https://github.com/CrossRef/rest-api-doc)
- [OpenAlex API](https://help.openalex.org/api/), [초록과 논문 필드](https://help.openalex.org/data/works/attributes/)
- [IEEE 요청 구조](https://developer.ieee.org/docs/read/Searching_the_IEEE_Xplore_Metadata_API), [연도 필터](https://developer.ieee.org/docs/read/metadata_api_details/Filtering_Parameters)
