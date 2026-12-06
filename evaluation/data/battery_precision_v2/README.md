# Battery Precision development corpus v2

28 papers, four fixed investigation axes. Includes the original 13 records and 15 additional papers identified through public bibliographic sources and publisher/author pages. Inputs mix indexed author abstracts and explicitly marked reviewed summaries. Gold relevance labels are assistant-provisional and were fixed before model execution. The data are a development set, with relevant papers deliberately added to permit the existing 70% Precision@10 threshold to be evaluated.

Relevant counts by axis are 8, 18, 2, 17. The macro Precision@10 ceiling is 75%. Core counts are 7, 10, 2, 8. Existing 13-paper input records and their core/relevant memberships are retained. Labels and notes are in search_gold.json and are never supplied to the agent. SHA256.json records the frozen input and label hashes.

Run evaluation.battery_search with --data-dir evaluation/data/battery_precision_v2. See evaluation/results/search_precision_v2_2026-12-01/report.md for the replay protocol, candidate-depth ablation and fresh-model smoke checks. No independent human approval or external-benchmark validity is asserted.
