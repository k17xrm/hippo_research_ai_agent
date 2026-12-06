# Planner baseline evaluation

This package evaluates the existing `PlannerAgent`; it does not change its prompt, model settings, or planning logic. The runtime client exposes a call record; evaluation reads it without changing generation settings.

The [battery thermal-runaway development pilot](data/battery_pilot_v1/README.md) provides frozen stage inputs and provisional review labels. Use `python -m evaluation.battery_search --help` to run the fixed-corpus Search comparison. See the [Planner–Search pilot report](results/battery_planner_search_pilot_2026-11-25/report.md) for the protocol and results.

## Baseline inspected

| Item | Current implementation |
|---|---|
| Flow | This baseline runner invokes `PlannerAgent.run` in isolation. The application's default `ResearchOrchestrator.run` also invokes Search. |
| Input | A stripped research-topic string, sent as the user chat message. |
| System prompt | `prompts/planner.md`; its SHA-256 is saved for every run. |
| Output | `ResearchPlan`: `original_query`, `research_goal`, and 3–6 uniquely identified tasks with `id`, `title`, and `objective`. |
| Live model call | Ollama `AsyncClient.chat`, JSON schema format, `temperature=0`, `think=False`. |
| Runtime settings | Read from `Settings` and the exact submitted request for each call. Unspecified server defaults are not inferred. |

The client captures the submitted request and SDK response before parsing. New version-2 records preserve raw response content, JSON schema/messages, options, thinking/stream settings, host, timeout, and available Ollama token/timing counters, including on malformed output. Missing measurements remain `null`. Legacy version-1 records remain readable and are never rewritten or backfilled.

## Metric rules

### Domain Recall

One generated task may map to multiple gold domains. A domain is covered only when a task substantively investigates the domain purpose, rather than sharing a word.

```text
Domain Recall = confirmed matched required domains / total required domains
```

The supplied 20 cases are all `provisional`. The evaluator offers lexical match suggestions, but numeric recall stays null until a case is marked `approved` and a reviewer records one verdict for every required domain. This prevents unverified LLM-authored labels from being reported as accuracy.

### Task Validity

Review each task as pass/fail on: topical relevance, concrete research question, literature-searchability, queryable keywords/scope, and expected output/completion condition. The task score is `passed criteria / 5`; the completed run score exists only when every task is fully reviewed. An incomplete run keeps its observed task mean in `partial_score`, with `score=null`. Partial scores are excluded from completed aggregates and CSV completed-score columns. Deterministic screening covers structural question/search/scope signals only. Semantic relevance and completion conditions are deliberately `not_assessed` pending human review.

### Redundancy Rate

Tasks are duplicates only if their investigation purpose and expected result are the same; related or complementary tasks are distinct.

```text
Redundancy Rate = reviewer-confirmed duplicate pairs / reviewer-assessed pairs
```

Jaccard ≥ 0.70 creates a review candidate, never a duplicate verdict. Incomplete pair review keeps a separate `partial_rate` and `rate=null`. `not_assessed` or unrelated verdicts cannot complete a pair/domain review. Aggregates additionally require `status=confirmed`.

### Dependency and Output Validity

The current schema has no dependency field, so dependency validity is reported as `not_evaluable`; dependencies are never inferred. Output validity revalidates saved plans against `ResearchPlan`, detecting missing/type-invalid fields, blank fields, invalid task count, and duplicate IDs. Raw format compliance is evaluated separately before any Qwen response normalization: strict ResearchPlan types and exactly the requested top-level/task fields. A legacy record without raw data is unknown. Dependency-reference errors remain unevaluable without a dependency schema.

### Efficiency

Every run stores wall-clock latency, success, task count, model/provider/host/timeout/temperature, prompt hash, and the runner retry count (currently `0`: the evaluator performs no retry). Input/output tokens use `prompt_eval_count`/`eval_count`. `load_duration`, `prompt_eval_duration`, `eval_duration`, and `total_duration` are preserved in the SDK response as nanoseconds and copied to named millisecond fields. Counters unavailable from the server remain null. Client latency includes the full planner request; output generation duration excludes model loading and input processing. p50/p95 use linear interpolation. Repeat reports additionally show exact-plan consistency; it is an observed reproducibility signal, not semantic equivalence.

## Dataset and review files

`data/planner_gold_v1.json` has 20 provisional cases: 5 simple, 10 medium, and 5 complex, including the battery thermal-runaway topic. A domain expert must review before changing `gold_status` to `approved`, adding reviewer identity and timestamp.

Reviewer overlays never overwrite model output:

```jsonl
{"case_id":"medium-01","run_id":"<run UUID>","domain_id":"thermal_imaging","verdict":"matched","task_ids":["task-1"],"evidence":"Task covers infrared temperature-field features.","reviewer":"reviewer-id"}
```

Save domain, pair, and task verdicts at `evaluation/results/reviews/domain_reviews.jsonl`, `evaluation/results/reviews/pair_reviews.jsonl`, and `evaluation/results/reviews/task_reviews.jsonl`.

```jsonl
{"case_id":"medium-01","run_id":"<run UUID>","task_id":"task-1","related_to_topic":"pass","research_question_defined":"pass","searchable":"pass","keywords_or_scope_definable":"pass","expected_output_and_done_condition":"fail","evidence":"No completion criterion is stated.","reviewer":"reviewer-id"}
```

## Run and report

One-case live smoke test:

```bash
python -m evaluation run --limit 1 --repeats 1 --runs evaluation/results/smoke.jsonl
python -m evaluation report --runs evaluation/results/smoke.jsonl --output-dir evaluation/results/smoke
```

Full baseline (20 cases × 3 independent runs):

```bash
python -m evaluation run --repeats 3 --runs evaluation/results/baseline_runs.jsonl
python -m evaluation report --runs evaluation/results/baseline_runs.jsonl --output-dir evaluation/results/baseline
```

The runner appends JSONL, so failures are retained and saved records can be re-evaluated offline. Reports refuse to overwrite existing report files: choose a fresh output directory. For a mixed fixed subset, pass `--case-ids simple-01 simple-02 medium-01 medium-04 complex-01` instead of `--limit`; repetitions run in round-robin order. Success means a validated plan was returned, not confirmed research quality. Raw format compliance is reported both per all attempts (including missing responses) and per evaluable received response; old records without raw data have no all-attempt raw-compliance rate. Reports provide JSON, CSV, and Markdown, keeping failed calls separate from successful runs and confirmed metrics separate from provisional/unreviewed cases.

## Optional LLM-as-a-Judge

Use a separate judge model when possible. Record judge model ID, prompt hash, raw response, evidence, and confidence. A judge result is a review suggestion rather than ground truth, especially if the same Qwen model generated the plan. Human corrections remain the authoritative overlay.

After the baseline, use low confirmed recall to prioritize prompt/decomposition changes, invalid output for schema/client fixes, weak task validity for task contract changes, and repeated duplicates for decomposition instructions. Do not act on dependency conclusions until the production schema contains dependency data.

## Planner coverage and query handoff

The first-gate proposal additionally requires macro coverage and executable-task rate of at least 0.90 each. Executability checks the actual validated `OllamaSearchQueryGenerator` output against each task's literature question. This differs from the five-criterion Task Validity score above.

```sh
python -m evaluation.planner_handoff queries RUNS.jsonl QUERIES.jsonl
python -m evaluation.planner_handoff report RUNS.jsonl QUERIES.jsonl REVIEWS.json SCORES.json
```

The review JSON is a list of `PlanReview` objects defined in `evaluation/planner_handoff.py`. Each records all required domains and generated tasks, evidence, and an actual supporting query when alignment passes. IDs, plan hashes, completeness, and supporting query membership are checked before scoring. Failed query generation contributes zero executable tasks. Scores stay provisional, with `confirmed_pass=null`; threshold attainment is reported separately. Existing human-review metrics and gold statuses retain their original interpretation.


## Search Recall·Precision joint development gate

The fixed 28-paper, four-axis `battery_precision_v2` development corpus retains its inputs, provisional labels and SHA-256 manifest. The criteria are macro Recall@10 ≥0.80 and macro Precision@10 ≥0.70. Final task ranking uses measured-input evidence, Qwen3 8B thinking-mode utility scores, source-supported comparison references and MMR. The normal orchestrator also applies this ranker; merged CLI/TUI results preserve task selections through RRF.

The [joint improvement report](results/search_joint_gate_2026-12-01/report.md) records **Recall@10 0.8125 and Precision@10 0.725**, against baseline 0.6955357142857143 and 0.70. This is `provisional_pass` on a repeatedly used development corpus, not an independent or human-approved result. Axis scores differ: sensor recall remains 0.50 and fusion precision is limited to 0.20 by the two relevant papers available in that axis.

The run used 56 real local ranking calls. Deterministic input/comparison-rule revisions replayed only exact matching requests from those real responses. Cached per-paper relevance judgments were preserved; no new external search or full end-to-end evaluation is claimed. All intermediate failed variants, response provenance, final `score_v8.json`, source hashes and 213 passing functional tests are retained in the result directory.


## Analysis source reconciliation development gate

The [2026-12-02 report](results/analysis_source_facts_2026-12-02/report.md) records macro source accuracy **0.9444444444**, 16/17 complete mandatory fields and 0/2 fabricated unreported fields, against the unchanged 0.90 gate and three fixed PDFs. This is a provisional development result, reviewed by Codex with human approval pending. A deterministic source extraction/reconciliation stage follows the unchanged Qwen3:8b extraction and review calls. The normal entry path used 17 exact cached responses and one fresh local review response, then replayed all 18 exact requests without misses. It is not a fresh end-to-end or held-out evaluation. Baseline adjudication errors are separately corrected to 11/17, macro 0.6555555556; the original 13/17, 0.7666666667 report is preserved. P04 circuit-component roles remain incorrect. All 241 tests passed.


## Critic development pilot

The [Critic report](results/critic_first_gate_v3_2026-12-02/report.md) describes the fixed eight-case evaluation. Final provisional detection precision, detection recall, and action accuracy are each 1.0 after a documented deterministic cross-study category correction to one archived model response. One accepted claim has an invalid verbatim evidence quote warning. Gold labels await human review; this is repeated development data, not held-out performance.
