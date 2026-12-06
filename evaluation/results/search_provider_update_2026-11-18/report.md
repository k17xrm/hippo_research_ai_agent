# Search 수정 검증 결과

Search의 검색식·0건 대응·429 처리·소스 확장과 관련 표시만 수정했다.
Planner, Ollama 설정, 기존 평가·출력 파일은 바꾸지 않았다.

## 코드 검증

- 전체 테스트 **125개 통과**, 실패 0개(마지막 실행 0.78초).
- arXiv의 주제·기간 보존, 동의어 OR, 부가 조건 완화, 0건일 때만 한 번 재검색,
  중복 재검색 방지, API 실패 시 재검색 금지를 확인했다.
- 429의 Retry-After 및 대기 상태를 확인했다. 동시에 대기 중인 검색도 해당 소스에
  요청하지 않는다. 생략은 API 실패율에 합산하지 않는다.
- 새 어댑터의 응답·빈 값·날짜 정밀도·초록 복원·오류 응답 처리·키 비노출 및
  소스 간 DOI 중복 제거를 확인했다.

## 실제 API 확인

공개 일반 검색어 `battery thermal runaway prediction`만 사용했다. 원래 사용자 입력이나
97개 셀 데이터는 전송하지 않았다. Planner/LLM은 다시 실행하지 않았다.

| 소스 / 단계 | 결과 | 해석 |
|---|---|---|
| Semantic Scholar | HTTP 429 | 외부 요청 제한. 성공 검증으로 보고하지 않음 |
| OpenAlex | HTTP 429 | 외부 요청 제한. 성공 검증으로 보고하지 않음 |
| arXiv | 연결 오류(URLError) | 정상 0건이 아니므로 재검색하지 않음 |
| Crossref 최초 | 정상 응답, 파싱 후보 0편 | 상위 2건이 edited-book/component여서 보존한 원본을 확인하고 유형 필터 추가 |
| Crossref 유형 필터 적용 후 | 정상 응답, 논문 후보 2편 | 새 어댑터의 실제 검색·파싱 확인 |
| IEEE Xplore | 실제 요청 안 함 | 키가 있을 때 활성화. 오프라인 요청·응답 검증만 완료 |

관련성·검색 누락률이 개선됐다고 단정할 수 있는 평가가 아니다. API 장애/제한이 있는
경로는 오프라인 동작 검증과 실제 API 성공을 구분한다. 실제 응답·오류·시간은 각
`*_smoke.json`과 `*_response_*.txt`, 보완 후 Crossref 결과는
`crossref_type_filter_check/`에 보존했다. 최초 실패 파일을 덮어쓰지 않았다.

## 적용

실행 중인 앱을 종료하고 다음 명령으로 다시 실행한다.

```bash
source .venv-mac/bin/activate
python main.py
```

기본 소스: Semantic Scholar + arXiv + OpenAlex + Crossref.
IEEE를 사용하려면 `IEEE_XPLORE_API_KEY`를 실행 환경이나 `.env`에 설정한다.
기존 `.env`는 수정하지 않았다. CVF/Google Scholar 직접 크롤러는 추가하지 않았다.
상세 동작과 공식 API 문서는 `docs/search_sources_update.md`에 정리했다.
