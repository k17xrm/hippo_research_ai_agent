# Search Agent 전체 5과제 평가 결과

- 평가 주제: **Vision Transformer의 의료 영상 분류 적용 연구 동향**
- 실행 완료: 2026-11-18T01:31:57.278648+09:00
- 기존 Planner 계획과 검색어 10개를 고정한 단일 실제 검색이다. Planner/검색어 생성 LLM은 다시 호출하지 않았다.
- 출처당·질의당 5건, 과제 동시성 2개, 기존 요청 간격·재시도·정렬 그대로 실행했다. 실행 코드와 원본 기록은 보존했다.

## 결론

**Planner는 합리적인 조사 초안이다. Search는 일부 과제에서 유용한 논문을 확보했지만, 안정성과 관련성 필터·정렬이 부족해 계획을 충분히 이행했다고 보기 어렵다.**
- 계획은 현황·데이터·비교·최적화·임상 적용으로 적절하게 분해됐다. 다만 분류의 경계, 비교 기준, 날짜 범위, 조사 완료 조건이 구체적이지 않다.
- 후보 23건 중 직접 적합 9건, 배경 10건, 과제 부적합 4건으로 판정했다. 이 숫자는 초록을 읽은 assistant의 정성 판정이며 전문가 정답 기반 정확도가 아니다.
- 첫 과제는 이번 실행에서 모든 요청이 실패했다. 과제 2~5는 후보를 확보했지만 각각 일부 요청이 실패했다.
- 데이터셋 과제의 직접 유용한 자료는 7·9·10위에 있었다. 현재 전역 상위 5건에는 해당 과제에 직접 적합한 결과가 없었다(보조 진단).
- 임상 적용 과제의 직접 후보 1건은 CoMViT의 경량화·해석성 측면이다. 실제 임상 실증·윤리·의료인 협업을 충분히 수집했다는 뜻은 아니다.

## 실행 성능

| 항목 | 결과 |
|---|---:|
| 검색 구간 경과 시간(LLM 제외) | 249.96초 |
| 정상 응답한 출처·질의 조합 | 8/20 (40.0%) |
| 완전 성공 / 부분 성공 / 전부 실패 과제 | 0 / 4 / 1 |
| 후보가 있는 과제 | 4/5 |
| 수집 / 과제 내 중복 제거 후 / 전체 고유 후보 | 23 / 23 / 23 |
| 직접 적합 / 배경 / 부적합 | 9 / 10 / 4 |
| 직접 적합 비율(반환 후보 기준) | 39.1% |
| 배경 포함 비율(반환 후보 기준) | 82.6% |
| 직접 후보 1건 이상 제공 / 상위 5건 안에 제공 | 4/5 / 3/5 |
| 재시도 포함 실제 HTTP 시도 | 35 |

정상 응답에는 0건 응답도 포함된다. 실패한 요청은 부적합 논문으로 세지 않는다. 과제별 후보가 없으면 관련성 비율은 미평가지만, 사용자에게 직접 근거를 제공했는지의 coverage/hit에서는 제공하지 못한 것으로 센다. 반환 논문이 있어도 연구 과제를 완료했다고 뜻하지 않는다.

## 출처별 가용성

| 출처 | 정상/요청 | 정상 0건 | 반환 후보 수 | 평균 논리 요청 시간(ms) | 오류 |
|---|---:|---:|---:|---:|---|
| arxiv | 7/10 | 3 | 18 | 49510.2 | {'arxiv network request failed: TimeoutError': 3} |
| semantic_scholar | 1/10 | 0 | 5 | 3510.4 | {'semantic_scholar HTTP 429': 9} |

논리 요청 시간은 source/query 한 조합의 대기·rate limiting·재시도를 포함한다. 여러 요청이 겹치므로 이 시간을 단순 합산해 전체 시간을 계산하지 않는다. Semantic Scholar는 API 키 없이 실행했다. HTTP 429와 arXiv timeout은 이번 시점의 외부 서비스 가용성 문제를 포함하므로 계획의 질과 구분해야 한다.

## 과제별 적합성

| 과제 | 상태 | 후보 | 직접 / 배경 / 부적합 | 직접 비율 | 상위 5건 직접 후보 | 판정 |
|---|---|---:|---:|---:|---|---|
| task1: Vision Transformer의 의료 영상 분류 적용 현황 분석 | failed | 0 | 0 / 0 / 0 | 미평가 | 없음 | 전부 요청 실패. 이번 실행의 논문 적합성은 판단할 후보가 없음. |
| task2: 의료 영상 데이터셋의 특성과 제한성 조사 | partial | 10 | 3 / 6 / 1 | 30.0% | 없음 | 데이터 특성에 직접 유용한 문헌 3건을 찾았지만 모두 5위 밖. segmentation 방법 논문이 섞임. |
| task3: Vision Transformer의 성능 비교 분석 | partial | 3 | 2 / 0 / 1 | 66.7% | 있음 | ViT-CNN 비교 2건은 적합. ResNet+양자 회로 논문은 ViT 비교 근거가 없음. |
| task4: 의료 영상 분류에서의 Vision Transformer 최적화 전략 조사 | partial | 5 | 3 / 1 / 1 | 60.0% | 있음 | ViT 최적화 3건은 적합. 일반 활성함수는 배경이며 GNN 연구는 과제에서 벗어남. |
| task5: 의료 영상 분류의 임상적 적용 가능성 평가 | partial | 5 | 1 / 3 / 1 | 20.0% | 있음 | 해석성·기술적 적용 가능성 근거 1건. 임상 실증·윤리·의료인 협업 근거는 부족. |

## Planner와 검색어에 대한 판단

Planner의 5개 과제는 큰 방향에서 주제를 잘 나눈 초기 계획이다. 모든 과제 ID가 검색 계획에 대응한다. 그러나 다음의 의미·제약 보존은 미흡하다.

- **task1**: Subject aligned, but near-paraphrase queries and no executable date filter for the five-year scope.
- **task2**: Dataset/bias/noise concepts preserved; both queries omit ViT and one omits classification, increasing drift risk.
- **task3**: Comparison intent preserved; queries overfocus on the example baselines ResNet/EfficientNet and remain verbose.
- **task4**: Optimization/preprocessing intent mostly preserved; healthcare is broader than classification in query 2.
- **task5**: Clinical/ethical intent preserved; imaging/diagnosis keywords do not enforce the classification task boundary.

비교 대상·공통 데이터/분할·지표와 논문별 추출 항목·조사 완료 조건이 명시되면 조사 결과를 판정하기 쉽다. task1의 최근 5년 조건은 실제 API 날짜 필터로 전달되지 않는다. 이번 task1은 0건이므로 시간 범위 준수율을 계산하지 않았다.

## 올바르게 가져온 예와 부족한 예

- **모델 비교:** [RE-ViT](https://arxiv.org/abs/2504.10916), [배율 변화 조건의 CNN·ViT·token mixer 비교](https://arxiv.org/abs/2302.11488)는 과제 3에 직접 적합하다.
- **최적화:** [ViT의 federated PEFT 조사](https://arxiv.org/abs/2407.11573), [의료 분류의 gates/gradient routing](https://arxiv.org/abs/2407.04400)은 과제 4에 직접 적합하다.
- **데이터:** [Project Imaging-X](https://arxiv.org/abs/2603.27460)는 의료 데이터셋의 규모·분포·주석·한계를 정리하지만 해당 과제에서 7위로 밀렸다.
- **임상 적용:** [CoMViT](https://arxiv.org/abs/2510.27442)는 자원 제약과 해석성 측면의 직접 근거다. Grad-CAM이나 소형 모델 성능이 실제 임상 유효성·윤리·협업 검증을 대신하지 않는다.
- **과제 이탈:** [혈액 세포의 양자 신경망](https://arxiv.org/abs/2605.23324)은 ResNet·양자 회로 비교이며 ViT 비교 과제의 직접 근거가 아니다.

## 정렬 문제: 보조 진단

현재 구현은 관련성 점수 대신 인용 수와 연도로 표시 순서를 정한다. 이번 실행에서는 인용 수가 제공된 Semantic Scholar의 데이터셋 과제 후보 5건이 전역 상위를 차지했다. 이 5건에는 직접 적합 판정이 없었다. 이는 사후에 관찰한 보조 진단이며 별도 모델 비교 실험 결과가 아니다.

| 전역 순위 | 논문 | 판정 | 인용 수 |
|---:|---|---|---:|
| 1 | Revisiting model scaling with a U-net benchmark for 3D medical image segmentation | 배경 | 21 |
| 2 | Med-VLM: Enhancing Medical Image Segmentation Accuracy Through Vision-Language Model | 부적합 | 5 |
| 3 | Unsupervised SAM-guided mixture-of-multimodal-experts fusion network for medical image diagnosis | 배경 | 3 |
| 4 | SAMSA: Segment Anything Model Enhanced with Spectral Angles for Hyperspectral Interactive Medical Image Segmentation | 배경 | 2 |
| 5 | MMS: Morphology-Mixup Stylized Data Generation for Single Domain Generalization in Medical Image Segmentation | 배경 | 1 |

## 모든 후보의 판정 근거

### task1: Vision Transformer의 의료 영상 분류 적용 현황 분석

수집 후보 없음. 이전 실행의 논문으로 빈칸을 메우지 않았다.


### task2: 의료 영상 데이터셋의 특성과 제한성 조사

- **1. [Revisiting model scaling with a U-net benchmark for 3D medical image segmentation](https://www.semanticscholar.org/paper/e08efc489f1913233becacfe48fe47252b03098c) — 배경**: 42개 데이터셋 특성과 모델 구조의 관계를 분석하지만, 중심 과제가 3D U-Net segmentation이어서 의료 영상 분류에는 배경 근거다.
- **2. [Med-VLM: Enhancing Medical Image Segmentation Accuracy Through Vision-Language Model](https://www.semanticscholar.org/paper/e09d853116bfeaaac4fd57a2d577e69e75f9cffd) — 부적합**: 텍스트 사전지식과 적응 기법을 이용한 segmentation 방법이 핵심이다. 데이터셋 편향·노이즈·크기의 분류 영향이라는 과제 근거는 초록에 없다.
- **3. [Unsupervised SAM-guided mixture-of-multimodal-experts fusion network for medical image diagnosis](https://www.semanticscholar.org/paper/75692ced47deb6b1a9a7e80c0b2e2c46f911efad) — 배경**: 암 진단에서 픽셀 라벨 비용과 모달리티 융합 제약을 다뤄 데이터 제약의 배경으로 유용하다. 중심은 특정 네트워크 설계이며 데이터셋 특성의 체계적 분석은 아니다.
- **4. [SAMSA: Segment Anything Model Enhanced with Spectral Angles for Hyperspectral Interactive Medical Image Segmentation](https://www.semanticscholar.org/paper/e13c0051f99df34ee7950fbca8a0da7d9a74e9f4) — 배경**: HSI 데이터 부족과 장비·스펙트럼 차이를 다뤄 모달리티 제약의 배경이 된다. 실험 과제는 interactive segmentation이다.
- **5. [MMS: Morphology-Mixup Stylized Data Generation for Single Domain Generalization in Medical Image Segmentation](https://www.semanticscholar.org/paper/808115decc5aac1f2e1bbea4db697c496a58fdf1) — 배경**: 의료 데이터셋 사이의 domain shift를 다루지만 segmentation용 증강 기법이므로 분류·ViT 타당성에는 간접 근거다.
- **6. [Embracing Intra-Class Heterogeneity for Semi-Supervised Medical Image Segmentation: From Diversity to Precision](http://arxiv.org/abs/2607.02051v1) — 배경**: 의료 영상의 적은 라벨과 클래스 내부 이질성을 다룬다. 이를 푸는 대상은 segmentation이며 분류에 대한 직접 분석은 아니다.
- **7. [Project Imaging-X: A Survey of 1000+ Open-Access Medical Imaging Datasets for Foundation Model Development](http://arxiv.org/abs/2603.27460v2) — 직접**: 의료 영상 데이터셋의 모달리티·과제·주석·한계·분포 불균형과 규모를 체계적으로 정리해 데이터 특성·제한 조사에 직접 적합하다. ViT만을 다룬 자료는 아니다.
- **8. [Test-time generative augmentation for medical image segmentation](http://arxiv.org/abs/2406.17608v2) — 배경**: 가림·경계 모호성·장비 차이 등 영상 불확실성의 배경은 있으나, 중심 방법과 평가는 segmentation용 test-time augmentation이다.
- **9. [Few Shot Learning for Medical Imaging: A Comparative Analysis of Methodologies and Formal Mathematical Framework](http://arxiv.org/abs/2305.04401v2) — 직접**: 의료 영상의 데이터 부족과 적은 표본 학습을 분류를 포함해 설명·비교하여 데이터 크기 제한 조사에 직접 유용하다. ViT 특이 효과는 별도 확인해야 한다.
- **10. [Embracing the Disharmony in Medical Imaging: A Simple and Effective Framework for Domain Adaptation](http://arxiv.org/abs/2103.12857v3) — 직접**: 기관·장비·인구 집단에 따른 의료 데이터 차이가 MRI 질환 분류에 미치는 문제를 직접 다뤄 데이터 편향·이질성 조사에 적합하다. ViT 논문 자체는 아니다.

### task3: Vision Transformer의 성능 비교 분석

- **1. [Enhancing Blood Cells Classification using Hybrid Quantum Neural Networks](http://arxiv.org/abs/2605.23324v3) — 부적합**: ResNet과 양자 회로의 비교가 중심이며, 초록에는 ViT를 포함한 비교가 없다. 의료 분류 논문이지만 이 과제의 ViT 대 다른 모델 비교 근거로는 부적합하다.
- **2. [Embedding Radiomics into Vision Transformers for Multimodal Medical Image Classification](http://arxiv.org/abs/2504.10916v2) — 직접**: 의료 영상 분류용 RE-ViT를 ResNet·VGG 및 hybrid 모델과 비교하고 여러 데이터셋과 분류 지표를 제시해 모델 비교 과제에 직접 적합하다.
- **3. [Magnification Invariant Medical Image Analysis: A Comparison of Convolutional Networks, Vision Transformers, and Token Mixers](http://arxiv.org/abs/2302.11488v1) — 직접**: 병리 영상 분류에서 CNN·ViT·Swin·token mixer를 배율 변화 조건으로 비교해 모델 성능·강건성 비교에 직접 적합하다.

### task4: 의료 영상 분류에서의 Vision Transformer 최적화 전략 조사

- **1. [Systematic Evaluation of Vision Transformers for Automated Cervical Cancer Classification: Optimization, Statistical Validation, and Clinical Interpretability](http://arxiv.org/abs/2605.17236v1) — 직접**: 의료 세포 분류용 ViT-Tiny의 증강·클래스 가중치·하이퍼파라미터 최적화를 다뤄 학습 전략 조사에 직접 적합하다.
- **2. [Probing the Efficacy of Federated Parameter-Efficient Fine-Tuning of Vision Transformers for Medical Image Classification](http://arxiv.org/abs/2407.11573v1) — 직접**: 의료 영상 분류에 ViT를 적응시키는 federated PEFT·prompt tuning·LoRA와 효율-성능 절충을 다뤄 최적화 전략에 직접 적합하다.
- **3. [Hard-Attention Gates with Gradient Routing for Endoscopic Image Computing](http://arxiv.org/abs/2407.04400v1) — 직접**: 내시경 폴립 크기의 이진·다중 분류에서 ViT/CNN에 gates와 gradient routing을 적용한다. 의료 영상 분류용 구조·학습 개선의 직접 근거다.
- **4. [Activation Function Optimization Scheme for Image Classification](http://arxiv.org/abs/2409.04915v1) — 배경**: 일반 영상 분류용 활성함수 최적화이며 Compact Convolutional Transformer와 의료 데이터셋도 언급한다. 초록만으로 특정 Transformer-의료 데이터 조합의 결과는 확정하지 못해 배경으로 분류한다.
- **5. [Connecting the Dots: Graph Neural Network Powered Ensemble and Classification of Medical Images](http://arxiv.org/abs/2311.07321v1) — 부적합**: 의료 영상 분류지만 중심 모델은 GNN ensemble이며, ViT 구조·전처리·학습 개선의 직접 근거가 초록에 없다.

### task5: 의료 영상 분류의 임상적 적용 가능성 평가

- **1. [MedFormer: Hierarchical Medical Vision Transformer with Content-Aware Dual Sparse Selection Attention](http://arxiv.org/abs/2507.02488v2) — 배경**: 의료 ViT의 효율과 기술 벤치마크를 제시하고 임상 잠재력을 말하지만, 실제 임상 검증·윤리·의료인 협업의 근거는 초록에서 확인되지 않는다.
- **2. [CoMViT: An Efficient Vision Backbone for Supervised Classification in Medical Imaging](http://arxiv.org/abs/2510.27442v1) — 직접**: 의료 분류용 경량 ViT의 자원 제약과 Grad-CAM 해석성 근거를 제시한다. 사전 기준의 해석성·기술적 적용 가능성 부분에 직접 유용하지만 임상 유효성·윤리·협업이 검증됐다는 뜻은 아니다.
- **3. [Vision Foundation Models in Medical Image Analysis: Advances and Challenges](http://arxiv.org/abs/2502.14584v2) — 배경**: 의료 Transformer foundation model의 적응·압축·분산 학습 제약을 정리해 배경으로 유용하나 중심 과제는 segmentation이다.
- **4. [The Era of Foundation Models in Medical Imaging is Approaching : A Scoping Review of the Clinical Value of Large-Scale Generative AI Applications in Radiology](http://arxiv.org/abs/2409.12973v1) — 배경**: 임상의가 평가한 생성형 AI의 radiology workflow 가치를 정리한다. 임상 적용 평가의 배경이지만 중심은 LLM/보고서 생성이며 ViT 분류에 대한 직접 근거는 아니다.
- **5. [A Data-scalable Transformer for Medical Image Segmentation: Architecture, Model Efficiency, and Benchmark](http://arxiv.org/abs/2203.00131v5) — 부적합**: 3D segmentation용 Transformer 구조와 공개 데이터셋 벤치마크가 중심이다. 의료 분류의 임상 검증·윤리·협업을 다룬다는 근거가 부족하다.

## 다음 개선 우선순위

1. 원래 주제·과제 목적에 대조하는 관련성 필터와 재정렬. `matched_task_ids`를 의미 검증 완료 표시로 해석하지 않기.
2. 핵심 주제·classification 범위·기간을 보존하는 짧고 보완적인 검색어. 3개의 두 번째 질의가 정상 0건이어서 검색식의 과도한 제약 가능성도 후속 진단 대상으로 남김.
3. 임상 과제에서 실제 임상 검증·external validation·workflow·human-AI 협업·윤리 질의를 구체화하기.
4. API 키/제한/네트워크 timeout 등 소스 가용성을 별도 관리하기. 이번 실패를 숨기거나 선택적으로 재실행해 수치를 올리지 않음.

## 한계와 보존

- 단일 주제·단일 실행이며, 질문 5개를 각각 평가한 실험은 아니다. 하나의 주제를 구성한 5개 과제를 평가했다.
- 관련성은 assistant의 초록 기반 정성 평가다. 독립적인 사람 검토, 논문 본문 검증, 정답 논문 집합과 비교한 recall은 수행하지 않았다.
- 기존 첫 과제의 4건(출처·질의당 2건)과 이번 전체 검색(출처·질의당 5건)을 합산하지 않았다.
- 기존 Planner/검색어 생성 시간을 이번 검색 시간에 더하지 않았다. 모델을 다시 생성하지 않았으므로 이번 실행의 LLM 토큰·생성 시간은 새 측정값이 없다.
- 실행 코드·프롬프트·모델 설정·이전 평가 및 검색 원본은 변경하지 않았다.

파일: `manifest.json`(고정 조건), `session.json`(전체 결과), `http_responses.jsonl`(원본 응답), `paper_reviews.jsonl`(판정), `report.json`(집계).
