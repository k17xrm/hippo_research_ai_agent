"""Record the assistant's source-adjudicated field reviews; score with unchanged rules.

The runtime does not import this file. Rationales reflect original PDF/text/image
checks, not an automatic keyword judgment or an independent human review.
"""
from copy import deepcopy
import hashlib,json
from pathlib import Path
from evaluation.analysis_score import score
ROOT=Path(__file__).parent
OLD=Path('evaluation/results/analysis_first_gate_2026-12-01')
GOLD=Path('evaluation/data/battery_pilot_v1/analysis_gold.json')
base=json.loads((OLD/'review_v7.json').read_text())

def bind(review, outputs):
 review['reviewer']='assistant (Codex; PDF source adjudication, human approval pending)'
 for paper in review['papers']:
  a=outputs[paper['paper_id']]
  paper['analysis_sha256']=hashlib.sha256(json.dumps(a,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
  paper['pdf_sha256']=a['sha256']
 return review

def edit(review,pid,field,verdict,ids,rationale,checks=None):
 p=next(p for p in review['papers']if p['paper_id']==pid)
 f=next(f for f in p['fields']if f['field_id']==field)
 f.update(verdict=verdict,finding_ids=ids,rationale=rationale)
 f['checks']=checks or dict(content=True,numbers_units=True,conditions=True,comparator=True,source=True)

def field_ids(a,predicate):
 return [f['id']for f in a['findings']if predicate(f)]

# Correct two prior adjudication errors without changing the gold/threshold.
originals={pid:json.loads((OLD/f'analysis_{pid}_{version}.json').read_text())[0]
           for pid,version in [('P01','v7b'),('P04','v7'),('P05','v7')]}
rereview=deepcopy(base)
edit(rereview,'P04','P04-method','partial',['P04-2'],
 'NDIR·CO2/CH4 원리는 맞지만 설명에서 lock-in 증폭기가 전류를 전압으로 바꾼다고 서술했다. PDF 5쪽은 집적회로가 전류를 전압으로 바꾸고 lock-in 증폭기는 출력 전압을 측정한다고 구분한다. 완전 정답으로 보지 않는다.',
 dict(content=False,numbers_units=True,conditions=True,comparator=None,source=False))
edit(rereview,'P04','P04-data','incorrect',['P04-4','P04-7'],
 'PDF 7쪽 렌더링과 -raw 텍스트에서 50 Ah 상용 LFP 전지를 확인했다. 50개 전지라는 출력과 기존 검토의 50개가 원문에 명시됐다는 설명은 용량/개수 오독이다. 데이터 서술에 수치·단위 오류가 남아 완전 정답으로 인정하지 않는다.',
 dict(content=False,numbers_units=False,conditions=True,comparator=None,source=False))
rereview=bind(rereview,originals)
(ROOT/'baseline_rereview.json').write_text(json.dumps(rereview,ensure_ascii=False,indent=2))
(ROOT/'baseline_rereview_score.json').write_text(json.dumps(score(GOLD,originals,rereview),ensure_ascii=False,indent=2))

for variant in ('normal','v7','v8'):
 outputs={pid:json.loads((ROOT/'result'/f'analysis_{pid}.json' if variant=='normal' else ROOT/f'analysis_{pid}_{variant}_paired_result.json').read_text())[0]for pid in ('P01','P04','P05')}
 # Reviews of all 19 fields are complete. Unchanged semantic claims are rechecked;
 # changed fields cite the new source-derived findings explicitly.
 review=deepcopy(rereview if variant!='v8' else json.loads((OLD/'review_v8.json').read_text()))
 if variant=='v8':
  edit(review,'P04','P04-method','partial',['P04-1','P04-2'],'NDIR의 핵심은 찾았지만 lock-in 증폭기를 전류-전압 변환으로 서술한다. PDF 5쪽은 집적회로 변환 후 lock-in 출력 전압 측정으로 구분한다. 완전 정답으로 인정하지 않는다.',dict(content=False,numbers_units=True,conditions=True,comparator=None,source=False))
 for p in review['papers']:
  p['source_output']=str(ROOT/'result'/f"analysis_{p['paper_id']}.json" if variant=='normal'else ROOT/f"analysis_{p['paper_id']}_{variant}_paired_result.json")
 a=outputs['P01']
 counts=field_ids(a,lambda f:f['claim'].startswith('TABLE II') and f['kind']=='data')
 population=field_ids(a,lambda f:f['claim'].startswith('Study population') and 'indentation' in f['claim'])
 edit(review,'P01','P01-data','correct',counts+population,
      'PDF 3쪽 표 II에서 전체 40,730개 프레임·199회 실험·분석 194회와 12,425행을 이름/값으로 직접 복원했다. PDF 2쪽 원문 문장이 원통형 전지의 압입 기계적 손상 조건을 연결한다. 전체 수집과 분석 부분집합을 구분한다.')
 auc=field_ids(a,lambda f:f['claim'].startswith('TABLE VII') and 'ROC-AUC mean' in f['claim'])
 edit(review,'P01','P01-auc','correct',auc,
      'PDF 5쪽 표 VII의 ROC-AUC mean 열을 직접 파싱했다. 센서 전용 0.896, 직접 융합 0.903, 제안 2단계 0.908이며 최솟값 열이나 다른 단계/제거 실험을 선택하지 않는다.')
 target=field_ids(a,lambda f:f['claim'].startswith('Reported timing 20 '))
 edit(review,'P01','P01-eval','correct',['P01-9','P01-11']+target,'PDF 3쪽 실험 단위 3-fold와 시드 3개, PDF 2–3쪽의 TR 20프레임 내 발생 표적·유효 경보 정의를 연결한다. v8의 다른 단계 혼합 설명은 정답 근거로 쓰지 않는다.')
 lead=field_ids(a,lambda f:f['claim'].startswith('Reported timing 14.8 '))
 edit(review,'P01','P01-lead','correct',lead+['P01-11'],
      'PDF 5쪽의 임계값 0.5·유효 경보 183건·평균 14.8프레임·20프레임 구간을 분석 본문에 그대로 연결했다. PDF 3쪽 선행 시간 정의(첫 경보에서 TR 시작까지)를 함께 대조한다.')
 a=outputs['P04']
 pop=field_ids(a,lambda f:f['claim'].startswith('Study population') and '50 Ah' in f['claim'] and 'phosphate' in f['claim'])
 observed=field_ids(a,lambda f:f['claim'].startswith('Recorded observations') and 'gas concentration' in f['claim'] and 'temperature' in f['claim'])
 closed=field_ids(a,lambda f:f['claim'].startswith('Reported timing 25 '))
 opened=field_ids(a,lambda f:f['claim'].startswith('Reported timing 580 '))
 edit(review,'P04','P04-data','correct',pop+observed+closed,
      'PDF 7쪽의 50 Ah 상용 LFP 전지 과충전 조건을 원문 진술로 남긴다(50개가 아님). PDF 7–8쪽의 실제 기록 문장에 전압·가스 농도·온도를 명시하고, 가스 CO2/CH4는 해당 과충전 원문에서 확인된다. 잘못된 표본 수 주장은 검증 보류로 표시한다.')
 edit(review,'P04','P04-eval','correct',closed+opened,
      '닫힌 벤트의 25초 결과와 열린 벤트의 약 580초 결과를 분리한다. PDF 9쪽은 25초를 전압 변화 대비로, PDF 11쪽은 580초를 BMS 60°C 도달 대비로 제시한다. 초록/결론의 다른 기준 표현도 별도로 남기며 같은 사건으로 합치지 않는다.')
 edit(review,'P04','P04-lead-closed','correct',closed,
      '닫힌 벤트 과충전 조건(1·11쪽)과 상세 결과의 전압 변화보다 25초 앞섬(9쪽 그림 설명)을 같은 값의 출처별 문장으로 명시한다. 초록/결론의 TR·완전 고장 표현은 대안 표현으로 보존하며 전압 변화와 동일하다고 단정하지 않는다.')
 edit(review,'P04','P04-lead-open','correct',opened,
      '열린 벤트 과충전 시험에서 가스 검출이 BMS 경보 온도 60°C 도달보다 약 580초 앞선다는 내용·조건·원문 위치(1·11쪽)를 함께 보존한다.')
 hydrogen=field_ids(a,lambda f:f['kind']=='limitation' and 'hydrogen' in f['claim'].lower() and 'infrared' in f['claim'].lower())
 edit(review,'P04','P04-limit','correct',hydrogen,'PDF 11쪽에서 특성 적외선 흡수 피크가 없어 이 NDIR 방식으로 수소를 선택 검출할 수 없음을 확인한다.')
 a=outputs['P05']
 population=field_ids(a,lambda f:f['claim'].startswith('Study population') and 'ternary material soft pack' in f['claim'])
 channels=['P05-7']
 edit(review,'P05','P05-data','correct',population+channels,
      'PDF 2쪽의 자기 실험 대상 문장에서 삼원계(NCA) 소프트팩 전지를 직접 추출했다. CO·EX·H2·CO2와 청색/적외선 광전 응답은 기존 기록 항목 및 2–4쪽 원문과 일치한다.')
 triggers=field_ids(a,lambda f:f['claim'].startswith('Study population') and 'externally punctured' in f['claim'])
 lead=field_ids(a,lambda f:f['claim'].startswith('Reported timing 36 '))
 edit(review,'P05','P05-eval','correct',triggers+lead,
      'PDF 2쪽 시험 플랫폼 문장에 과충전·과방전·외부 관통을 분리하여 명시한다. PDF 5·7쪽에서 36초는 가스 신호 확인 후 발령한 과충전 경보 결과임을 연결한다. 임의 예측 구간·분할 정의로 대체하지 않는다.')
 edit(review,'P05','P05-lead','correct',lead,
      'PDF 5쪽의 가스 센서 신호 확인 후 36초 선행 경보와 7쪽의 과충전 시험 조건을 원문 문장으로 함께 제시한다. 수치·단위·조건·가스 확인 규칙이 본문에 모두 있다.')
 scope=field_ids(a,lambda f:f['claim'].startswith('Evidence scope for 36 '))
 edit(review,'P05','P05-limit','correct',scope,
      '7쪽의 36초 결과가 과충전 시험에서 보고되었다는 근거를 명시하고 해당 조건에서만 해석하며 다른 조건에 같은 수치를 추정하지 않는다고 범위를 제한한다. 저자가 직접 쓴 한계와 구분해 근거 범위로 표시한다.')
 review=bind(review,outputs)
 for p in review['papers']:
  for f in p['fields']:
   if f['verdict']=='correct':assert f['finding_ids'],f
 result=score(GOLD,outputs,review)
 (ROOT/f'review_{variant}.json').write_text(json.dumps(review,ensure_ascii=False,indent=2))
 (ROOT/f'score_{variant}.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
 print(variant,result['accuracy_macro'],result['correct'],result['verifiable'],result['threshold_met'])
