# Planner temperature comparison — provisional review

Date: 2026-11-17 (Asia/Seoul)

## Evidence and limits

- User identifies the left TUI result as temperature 0 and the right as 0.3.
- Current saved client options: temperature 0.3, num_ctx 4096, num_gpu -1; think=False. Current .env model: qwen3:8b.
- User subsequently confirmed both inputs were identical and supplied the input below. The screenshot still does not expose the left task 1 or both research goals. The current file does not prove the configuration of an already running Python process.
- Confirmed input: 배터리 열폭주 조기예측 모델을 만들려고 해. 데이터셋으로는 열화상 이미지와 센서 데이터가 있어. 그리고 총 배터리셀 97개로 하나 당 정상 구간부터 열폭주까지의 1초당 열화상 이미지와 센서 데이터 정보를 가지고 있어.
- Visible lifecycle timestamps imply approximately 33 s on the left and 27 s on the right. These are single observations including possible loading/caching differences, not comparable generation-throughput measurements.
- Saved evaluation JSONL contains four older unsuccessful qwen3.6:27b runs, not these two successful TUI results. TUI currently displays the plan without persisting it.

## Provisional content assessment

- Left: visible thermal-image and sensor tasks explicitly target pre-event signals; the final task includes real-time warning. Prefer slightly on visible temporal relevance only; do not declare a temperature winner.
- Right: separates input representation from architecture and names CNN + LSTM as an example. These add detail but do not establish suitability. The thermal-image task mentions the runaway time rather than clearly restricting predictive inputs to the preceding period.
- The input does not enumerate sensor channels. Right mentions frequency; left mentions voltage/current/temperature. Such channels should be conditional examples or clarification questions, not assertions of available data. This limitation applies to both outputs.
- Both visible plans are broad development steps. Neither visible portion specifies prediction horizon, event definition, independent evaluation units, modality synchronization, or concrete literature-review deliverables. Hidden content remains unassessed.
- Input representation and architecture may be complementary, so do not classify their separation as duplication without reviewing investigation goals.

## Input-specific diagnostic checklist after clarification

These are proposed review criteria for future cases, not a pre-registered score for the already displayed outputs.

1. Define the early-prediction target, warning horizon, and runaway-event label; mark missing requirements for clarification.
2. Preserve cell identity for independent validation/test separation; avoid placing adjacent frames from the same cell across splits when evaluating generalization to new cells.
3. Use causal time windows available up to the prediction time; keep future samples and training-fitted preprocessing out of evaluation inputs/fitting.
4. Investigate timestamp alignment, missing frames, sensor channels, and modality fusion for the stated one-sample-per-second data; do not assume synchronization merely from matching nominal rates.
5. Compare single-modality baselines with fusion methods rather than committing to a particular architecture without evidence.
6. Include event-level early-warning success, lead time, missed events and false alarms with explicitly defined denominators; investigate normal-only deployment data because each stated cell sequence reaches runaway.

Visible-content judgment remains a slight preference for temperature 0 on temporal relevance. Equal input is now confirmed, but one generation per condition and incomplete visible output do not establish a general temperature effect.

## Existing evaluation support and gaps

- evaluation/metrics.py already provides output validation, reviewed domain recall, five-criterion task validity, and reviewed pair redundancy.
- Gold cases are provisional; lexical suggestions are not confirmed semantic scores.
- evaluation/runner.py hardcodes temperature=0 in successful and failed run records, even when llm/client.py is changed to 0.3. Fix before using this runner for temperature comparisons; do not rewrite old records.
- num_ctx, num_gpu, seed and model digest are not in PlannerRun. Raw model response and Ollama token/timing counters are discarded by the current client interface.
- The schema has no dependency fields; dependency validity cannot currently be measured.

## Proposed evaluation protocol (not yet adopted or run)

- Draft primary criteria: schema success; expert-defined required-domain coverage; per-task relevance/question/searchability/scope/deliverable validity; semantic duplicate-pair rate; unsupported assumptions; request latency.
- Review this displayed example diagnostically; define coverage items before evaluating fresh cases. These displayed outputs are development examples, not a held-out final test.
- For a small pilot, use the same five fixed questions and three paired seeds per temperature (30 generations total). Keep model digest, prompt/schema, context, output budget, think mode, sampling options and concurrency fixed; interleave order and separate warm-up/model-loading effects.
- Blind labels and allow ties for pairwise human judgments. Average repeats within each question first; report variability and failures. Do not treat all repeats as independent questions.
- A second LLM may suggest reviews, but human confirmation is needed; swap output order to check position bias.

No production code or experiment settings were changed, and no new model generations were requested in this review.

## Follow-up: subjectivity and evaluation validity

- User challenged whether human-scored coverage and task validity are too subjective. These metrics require semantic judgments; a numerical formula does not remove subjectivity. The visible preference for temperature 0 is a qualitative diagnostic, not measured superiority.
- Proposed layered evaluation: deterministic schema/constraint tests and latency; controlled downstream Search utility with fixed corpus/search settings and a pre-reviewed relevant-paper set; blinded independent human review as supplementary interpretation.
- Suggested downstream measures: deduplicated relevant-paper recall at a fixed total retrieval budget, precision at that budget, and coverage of pre-labeled research aspects. These measure the Planner+Search pipeline under those conditions, not Planner quality in isolation. Relevance-set construction and corpus coverage remain limitations.
- Human judgments should use anchored criteria, independent reviewers, disagreement tracking, and agreement reporting; agreement is evidence of consistency, not proof of correctness. LLM judges remain fallible auxiliary reviewers.
- Structured input-fact preservation tests would require extending the current output contract. Merely matching a keyword or adding a required field is insufficient evidence of a scientifically useful plan.
- References: IFEval https://arxiv.org/abs/2311.07911 ; CheckList https://aclanthology.org/2020.acl-main.442/ ; LLM-as-a-Judge https://arxiv.org/abs/2306.05685 . These motivate evaluation methods; they do not supply a validated Research Hippo benchmark.

## Follow-up: current baseline and repair order

- On subsequent read, client.py now requests temperature 0, num_ctx 4096, num_gpu -1, think=False, with .env model qwen3:8b. This is a new observation, not a correction of the earlier 0.3 snapshot.
- Confirmed that reporting.py aggregates non-null task-validity and redundancy numbers without filtering for status=confirmed; partial reviews can therefore enter summaries labeled confirmed. CSV columns have the same labeling problem.
- Recommend repairing configuration provenance and confirmed-only aggregation first, preserving historical raw records. Then run a small fixed baseline on existing questions for operational and structural metrics; defer semantic accuracy claims until reference criteria are reviewed. Search-utility evaluation follows Search integration.
- This follow-up only inspected code and updated this review note; no production code or live model runs were changed.
