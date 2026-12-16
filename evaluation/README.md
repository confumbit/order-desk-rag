# Retrieval benchmark

## Synthetic Ragas suite

The [fixture](fixture.json) contains 15 invented chats and seven signed sales lines. The [30 cases](golden_dataset.jsonl) are model-reviewed. GitHub Copilot CLI drafted them from the fixture. After corrections to missing evidence, scope and question wording, a fresh Copilot CLI session using GPT-6 Luna reviewed them against the same fixture. No human validation or independence from model bias is claimed.

| IDs | Purpose |
| --- | --- |
| Q01–06 | Sales arithmetic, returns and distinct bills |
| Q07–12 | Medicine names, strengths and ambiguity |
| Q13–18 | Qualitative evidence, negation and unanswered inquiries |
| Q19–22 | Counts among retrieved candidates |
| Q23 | Explicit review of every chat, deduplication and ties |
| Q24–27 | Hinglish and romanized Telugu |
| Q28–30 | Unsupported supplier, channel and inventory questions |

Use a separate Python 3.11 environment from the repository root. These commands need no API credentials or database. The first install downloads dependencies.

~~~powershell
python -m venv data/local/ragas-env
$python = ".\data\local\ragas-env\Scripts\python.exe"
& $python -m pip install -r evaluation/requirements.txt
& $python -m unittest evaluation.test_ragas_eval evaluation.test_benchmark
& $python -m evaluation.ragas_eval --bm25
~~~

On synthetic-v1 the project's BM25 retriever scored **0.442 ID precision and 0.850 ID recall** over 20 search and candidate questions. It returns up to three positive-scoring conversations. Precision divides by the number returned, recall by the number labeled relevant. Empty results score zero. Both means weight questions equally. This small fixture tests behavior and cannot establish production accuracy. Ragas 0.4.4 is pinned because the ID metric imports are deprecated. Recheck the metrics before upgrading.

### Assistant replay

Once the assistant is available, index only fixture conversations and use the fixture sales rows for SQL. Pass only `user_input` to the assistant. Never supply the reference, route or expected IDs. Run the following on logged synthetic turns, one JSON object per line.

~~~powershell
& $python -m evaluation.ragas_eval --predictions data/local/predictions.jsonl
~~~

Example turn format (illustrative only)

~~~json
{"id":"Q08","tool":"hybrid_search_conversations","mode":"search","response":"Staff said it was ready for pickup.","retrieved_context_ids":["C02"]}
~~~

Use unique conversation IDs from the actual retrieval trace. For SQL include a numeric `value` and empty IDs. For unsupported requests use tool `none`. For exhaustive mode supply validated `completed_ids` for all reviewed conversations, including negatives. Positive evidence IDs alone do not establish coverage. The report lists missing questions and a denominator per metric. Check the answer text against `reference` separately, especially for refusals, counts and scope. A correct tool choice cannot establish answer correctness.

The command runs offline. For a budgeted synthesis check, pass a configured Ragas `Faithfulness` scorer to `await evaluate(turns, judge=scorer)` in [ragas_eval.py](ragas_eval.py). Include `retrieved_contexts` with the exact full synthetic dialogues shown to the generator, in ID order, each joined with a newline. The scorer checks support in those passages. It skips turns with no evidence. Only the adapter has been tested with a mock judge. No live answer scores are available yet.

## August proxy benchmark

Run from the repository root with an authorized published Aiven snapshot. Follow the [live retrieval setup](../docs/operations.md#live-retrieval) to install the dependencies and configure the local `.env` and `ca.pem`. Private ingestion and ERP files are excluded and are unnecessary for this benchmark.

~~~powershell
python -m pip install -r retrieval/requirements.txt -r retrieval/live-requirements.txt
python -m unittest evaluation.test_benchmark
python -m evaluation.run
~~~

The runner replays cached vectors from `data/local/query-embedding-2/` by default. The cache is private and excluded from the shared checkout. Without it, the runner stops before ranking. The optional `--embed-queries` flag permits sending fixed synthetic probes for missing vectors after approval, within the persistent request cap. Results are saved to `data/local/benchmark.json`.

`SearchIndex.load(db)` verifies stored chunk hashes and message coverage against the database and expects one published build. Where multiple builds exist, select the intended version explicitly with `SearchIndex.load(db, version=published_version)` in Python.

## Primary text results

The primary denominator is 26 positive text queries out of 48. The 22 zero-positive queries are excluded. Earlier overall scores included 12 SKU probes, giving 38 scored queries. SKU annotations now serve as a separate diagnostic because SQL lookup uses the same tags.

| Method | Recall@5 | @10 | @20 | @50 | Precision@5 |
|---|---:|---:|---:|---:|---:|
| Dense | .165 | .251 | .370 | .575 | .346 |
| BM25 | .326 | .445 | .569 | .739 | .462 |
| Hybrid | .303 | .382 | .577 | .750 | .492 |
| Dense + SQL | .229 | .347 | .513 | .684 | .523 |
| Hybrid + SQL | .351 | .460 | .672 | .805 | .615 |

Scores are macro averages over positive queries. Hybrid + SQL improved recall for strength probes. Medicine and operational scores were unchanged.

| Group | Scored / total | Hybrid recall@5 / @20 | Hybrid + SQL recall@5 / @20 |
|---|---:|---:|---:|
| Medicine | 8 / 12 | .571 / .825 | .571 / .825 |
| Strength | 8 / 18 | .199 / .553 | .356 / .863 |
| Operational | 10 / 18 | .172 / .397 | .172 / .397 |

At both @5 and @20, Hybrid + SQL won 5, tied 21 and lost 0 against Hybrid. Combined ranking took 4.71 seconds, excluding embedding and loading.

## SKU diagnostic and limitations

All 12 SKU probes scored. Hybrid recall@5 was .207 and Hybrid + SQL was .392. This comparison is circular because the labels and SQL lookup share resolved SKU annotations.

Text labels use fixed patterns and speaker direction. They miss paraphrases and can include incidental mentions. Lexical overlap favors BM25, and zero-positive exclusions can hide coverage gaps. Independent human review is needed before drawing conclusions about retrieval quality. Rankings support examples, not population counts.
