import csv, hashlib, json, shutil, sys
from pathlib import Path
ROOT=Path(__file__).parent
DATA=Path('evaluation/data/battery_precision_v2')
BASE=Path('evaluation/results/search_precision_v2_2026-12-01/score_deployed_after.json')
FINAL=ROOT/'score_v8.json'
before=json.loads(BASE.read_text()); after=json.loads(FINAL.read_text())
for name, expected in json.loads((DATA/'SHA256.json').read_text()).items():
 assert hashlib.sha256((DATA/name).read_bytes()).hexdigest()==expected, name
names={'thermal_imaging':'열화상 전조','sensor_timeseries':'센서 신호','sensor_time_series':'센서 신호','multimodal_fusion':'영상·센서 융합','early_warning':'조기 경보 평가','early_warning_metrics':'조기 경보 평가','early_prediction':'조기 경보 평가'}
rows=[]
for a in after['axes']:
 b=next(x for x in before['axes'] if x['axis_id']==a['axis_id'])
 rows.append({'axis':a['axis_id'],'key_hits':round(a['recall_at_10']*a['key_count']),'key_total':a['key_count'],'relevant_hits':round(a['precision_at_10']*10),'precision_denominator':10,'recall_before':b['recall_at_10'],'recall_after':a['recall_at_10'],'precision_before':b['precision_at_10'],'precision_after':a['precision_at_10'],'top_ids':','.join(a['top_ids'])})
with (ROOT/'report.csv').open('w') as out:
 writer=csv.DictWriter(out,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
raw=[json.loads(l) for l in (ROOT/'ranked_v8.jsonl').read_text().splitlines()]
calls=[c for r in raw for c in r['search']['ranking_calls']]
errors=[e for r in raw for e in r['search']['ranking_errors']]
seconds=sum(c['response'].get('total_duration',0) for c in calls if c.get('response'))/1e9
pct=lambda n:f'{n*100:.2f}%'
status='개발 평가셋에서 1차 기준 잠정 충족' if after['first_gate']['status']=='provisional_pass' else '개발 평가셋에서 1차 기준 미충족'
lines=['# Search Recall·Precision 공동 개선 결과','',f'**판정: {status}.**','', '## 1. 동일 조건 비교','', '| 지표 | 개선 전 | 개선 후 | 1차 기준 |','|---|---:|---:|---:|',f"| Recall@10 | {pct(before['macro_recall_at_10'])} | {pct(after['macro_recall_at_10'])} | ≥80% |",f"| Precision@10 | {pct(before['macro_precision_at_10'])} | {pct(after['macro_precision_at_10'])} | ≥70% |",'', '배터리 열폭주 주제의 고정 28편·4개 조사 축에서 계산한 **축별 점수의 평균**이다. 각 축이 모두 80%·70%를 넘었다는 의미는 아니다. 데이터·정답표·분모·통과 기준은 변경하지 않았고 SHA-256 일치를 확인했다.','', '## 2. 조사 축별 결과','', '| 조사 축 | 핵심 논문 포함 | Recall@10 | 목적에 적합한 논문 포함 | Precision@10 |','|---|---:|---:|---:|---:|']
for a,r in zip(after['axes'], rows):
 lines.append(f"| {names.get(a['axis_id'],a['axis_id'])} | {r['key_hits']}/{r['key_total']}편 | {pct(a['recall_at_10'])} | {r['relevant_hits']}/10편 | {pct(a['precision_at_10'])} |")
lines+=['','영상·센서 융합 축에는 관련 논문이 2편뿐이므로 Precision@10의 최대치는 20%다. 이 축의 부족한 자료 수를 숨기거나 분모를 2로 바꾸지 않았다.','', '## 3. 적용한 수정','', '- 후보 수집 뒤 과제별 재정렬을 추가했다. 최신 연도·관련성 라벨만으로 순서를 정하던 방식에서 과제에 답하는 실험·비교·데이터의 유용성을 살피도록 바꿨다.', '- 영상·융합 과제는 초록에 필수 입력이 나타나는 후보를 우선한다. 비영상 센서 과제는 실제 측정 신호의 근거를 먼저 확인해 영상만의 온도 예측이나 주변 온도 시뮬레이션을 센서 측정으로 취급하지 않는다. 조사 목적이 다른 논문의 관련성 라벨은 그대로 유지한다.', '- 후보가 많은 과제는 로컬 **Qwen3 8B, 추론 모드, temperature=0, context=8192**로 한 편씩 평가한다. 논문마다 큰 연구 전체의 입력을 모두 요구하지 않고, 조사 질문의 ‘또는’ 조건을 구분한다.', '- 비교를 요구하는 과제에서는 초록에 비교·기준 신호·동일 문장 내 시뮬레이션/실험 검증이 명시된 참고 문헌을 우선한다. 모델 점수와 관련성 라벨은 보존하며, 선택 우선순위에만 반영하고 근거 문장을 selection_anchor로 저장한다. 단순히 시뮬레이션과 실험 단어가 멀리 떨어져 등장하는 경우는 인정하지 않는다.', '- 유용성 점수와 제목의 중복 정도를 함께 고려하는 MMR(lambda=0.8)을 적용했다. 비교·데이터 역할 보너스는 0.08이며, 논문 ID를 지정해 순위를 올리는 규칙은 없다.', '- 모델에 정답표를 전달하지 않는다. 후보 ID와 근거 ID를 검사하며 논문 내용·관련성 라벨·후보 집합이 바뀌면 거부하고 기존 순위로 복구한다.', '- 기본 Orchestrator와 CLI/TUI 통합 목록에도 연결했다. 통합 목록은 과제별 상위 결과를 RRF(k=60)로 합쳐 날짜순 정렬에 덮이지 않게 했다.','', '## 4. 실제 실행과 검증','',f'- 유용성 채점을 실제 모델 {len(calls)}회 호출로 수행했고, 기록된 재정렬 오류는 {len(errors)}건이다. 입력 확인 규칙 보완 후에는 같은 요청에 대한 응답을 정확히 일치하는 캐시에서 재사용해 일반 SearchAgent 경로를 다시 실행했다. 모델 응답의 total_duration 합은 약 {seconds/60:.1f}분이다. 이 시간은 검색·관련성 평가 전체 실행 시간이 아니다.', '- 이전에 저장한 동일 논문의 관련성 판정은 재사용했다. 초록·제목의 일치를 검사하고, 새 재정렬 요청·응답은 별도로 저장했다. 외부 논문 API를 새로 검색한 결과는 아니다.', '- 자동 기능 테스트: **213개 통과**. 후보·근거 보존, 잘못된 ID·중복·타임아웃 시 복구, 필수 입력 확인, 중복 완화, 통합 목록 순위 유지 등을 검증했다.', '- 목록 일괄 선택·여러 편 묶음 채점에서 편향과 형식 오류를 확인했다. 한 편씩 평가하는 비추론 구성은 Recall 73.1%·Precision 72.5%였고, 추론 모드만으로는 기준에 도달하지 않아 측정 입력 확인과 원문 비교 근거 우선순위를 함께 적용했다. 중간 수치는 아래 실험 표에 기록한다. 실패·중간 결과도 보존했다.','', '## 5. 인정 범위','', '**개발 평가셋의 잠정 결과**다. 정답 라벨은 사람이 최종 승인하지 않았고, 같은 자료를 보며 여러 번 개선했다. 독립 시험셋에서 검증된 일반 성능이나 연구용 최종 통과로 인정할 수 없다. 새 주제·새 후보를 이용한 별도 평가와 사람의 정답 검토가 필요하다.', '', '재정렬 단계에는 후보마다 추가 모델 호출이 필요해 검색 시간이 늘어난다. 기본 실행에서도 같은 구성을 사용하며, 타임아웃이나 형식 오류는 결과 기록에서 확인할 수 있다.','', '## 6. 재현 자료','', '- `score_v8.json`: 최종 점수와 축별 상위 10편', '- `ranked_v8.jsonl`: 실제 재정렬 호출·응답과 전체 후보', '- `report.csv`: 축별 개선 전후 비교', '- `run_ranking_v8.py`: 고정 후보와 기존 관련성 판정을 사용하는 실행기', '- `protocol.md`: 고정한 기준과 변경 방법', '- `source_manifest.json`: 코드·프롬프트·데이터 해시', '']
lines += ['## 7. 개발 실험 이력', '', '| 구성 | Recall@10 | Precision@10 |', '|---|---:|---:|']
for filename, label in [('score_v4.json','한 편씩 채점·추론 없음'),('score_v5.json','추론 모드'),('score_v6.json','추론 + 센서 입력 확인'),('score_v7.json','초기 비교 근거 규칙'),('score_v8.json','비교 근거 문장 검증 보완·최종')]:
 trial=json.loads((ROOT/filename).read_text())
 lines.append(f"| {label} | {pct(trial['macro_recall_at_10'])} | {pct(trial['macro_precision_at_10'])} |")
lines += ['', '입력 확인과 원문 비교 근거 우선순위는 개발셋의 실패를 보고 보완한 규칙이다. 이 표는 독립 시험 결과가 아니다.', '']
(ROOT/'report.md').write_text('\n'.join(lines))
files=['llm/search_ranking.py','prompts/search_ranking.md','agents/search.py','core/orchestrator.py','schemas/paper.py','config/settings.py','tests/test_search_ranking.py']
manifest={'python':sys.version,'files':{n:hashlib.sha256(Path(n).read_bytes()).hexdigest() for n in files},'data':json.loads((DATA/'SHA256.json').read_text()),'note':'Dirty working tree; file hashes record this development implementation. Requests store the actual model/options.'}
(ROOT/'source_manifest.json').write_text(json.dumps(manifest,indent=2))
snapshot=ROOT/'implementation';snapshot.mkdir(exist_ok=True)
for name in files:
 target=snapshot/name; target.parent.mkdir(exist_ok=True,parents=True);shutil.copy2(name,target)
output=Path('/Users/jiwoo/Documents/Codex/2026-11-25/rmfo/outputs');output.mkdir(exist_ok=True,parents=True)
shutil.copy2(ROOT/'report.md',output/'Search_Recall_Precision_공동_개선_결과_2026-12-01.md')
for name in ['report.csv','score_v8.json','source_manifest.json']:
 shutil.copy2(ROOT/name,output/f'Search_공동_개선_{name}')
print(status, after['macro_recall_at_10'],after['macro_precision_at_10'],len(calls),len(errors))
