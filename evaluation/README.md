# Retrieval benchmark

## Active live RAGAS evaluation

Use the **13 August buyer questions** in the private `data/local/ground743/live-13.json` for the live RAGAS flow. The companion `live-13.md` contains the review criteria. The private runner `data/local/ground743/benchmark_approved.py` defaults to this key. Keep references outside model prompts and indexes. Use the synthetic and compact suites for separate offline regression checks.

The current single-turn key is `live-13-descriptive-v2`. The runner uses the suite name for fresh checkpoints. Apply the key's review rules separately from RAGAS faithfulness. Check monetary rounding, product and variant details, cited sequences and missing information. Keep search pool sizes internal. For a SQL-selected group, check the verified condition count and actual sample size against the trace. Preserve older grades under their original criteria.

Check all five workflows. Three questions use SQL alone, three use conversation retrieval alone, three combine both, two require clarification and two ask for unsupported metrics. Evaluate the six conversation cases at the actual returned depth, recording the recommended k, fallback and evidence truncation. Fixed-cutoff retrieval benchmarks remain separate. All six overlap retrieval tuning.

The second live run compares both sets of saved answers using the same RAGAS faithfulness inputs. Include executed SQL with returned rows, column definitions, currency, units, dates and the reviewed evidence visible to the assistant. Exclude rejected queries and reference answers. Evaluate only cited responses and report the denominator. Compare shared cases separately because the eligible set changes with routing. Review route, factual correctness and completeness independently.

The assistant and judge share interpretation rules from `tools/sql.py`. Validated SQL relations determine which definitions accompany a result. Both receive the same rules for interpreting dialogue. These rules explain units and event meanings. Only the observed records can establish a particular amount or event. When definitions change, rescore saved answers in a new location using the updated context and compare them with fresh answers on the same cited cases. Keep the original scores for comparison. A new judge pass can also vary in how it splits and evaluates claims.

## August buyer questions

The assistant uses **Strategy C**. The router generates an English paraphrase, a plausible customer message, informal WhatsApp shorthand and an alternative expression. The original question stays in the search, including when it mixes languages. Each query combines exact cosine search and BM25. Reciprocal rank fusion (RRF, constant 60) combines the five rankings equally.

Flash-Lite scores up to 50 candidates and chooses how many to include in the answer context in the same call. Narrow questions may need a single chat. Broader ones can draw on more conversations to cover distinct themes. The API reports how many chats supplied evidence. Answers can include totals for conditions counted directly by SQL. The benchmark below measured fixed cutoffs before adaptive selection was introduced.

| Strategy | Precision@5 | Recall@5 | Recall@50 | Hit@5 | MRR@10 | nDCG@5 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A · English, Hinglish and Tenglish, before reranking | 30.7% | 45.3% | **80.5%** | 86.7% | 0.710 | 0.573 |
| C · Conversational English, before reranking | 33.3% | 48.7% | 77.7% | 86.7% | 0.796 | 0.640 |
| A · Top 50 reranked | 44.0% | 67.2% | **80.5%** | 100% | 0.922 | 0.815 |
| B · English and Tenglish, top 50 reranked | 44.0% | 67.2% | 78.3% | 100% | 0.889 | 0.803 |
| **C · Conversational English, top 50 reranked** | **46.7%** | **68.9%** | 77.7% | 100% | **0.922** | **0.851** |
| D · Three English variants and one adaptive variant, top 50 reranked | 46.7% | 68.9% | 77.5% | 100% | 0.917 | 0.847 |

We chose C for the relevance and ordering of the first five examples. A retrieved more relevant evidence at depth 50. D selected Hinglish for every adaptive variant. The small difference between C and D needs validation on fresh questions.

These are macro averages for ten retrieval questions and five questions with fixed SQL candidate filters. Copilot reviewed all 743 chats per question with targeted evidence checks. Full independent human review is pending. Precision@5 divides by five even when fewer than five relevant chats exist. Hit@5 measures whether any relevant chat appeared. The same questions informed strategy selection.

The comparison reused cached variants, embeddings and overlapping relevance scores. Additional candidates were scored in batches. The application generates variants during routing and scores one question at a time, so results may differ. The benchmark isolates retrieval and leaves generated SQL, answer quality and end-to-end latency unmeasured.

## Synthetic Ragas suite

The [30 synthetic-v4 questions](golden_dataset.jsonl) use [22 invented chats and seven signed sales lines](fixture.json). The fixture contains 18 request-items across 16 chats. Four requests have unresolved products. The v4 references were checked against the fixture by Codex. Human review remains pending.

| IDs | Buyer task | Expected route |
| --- | --- | --- |
| Q01–05, Q11–15, Q21–24 | Sales, request counts, final states, offers, rankings and joins | SQL |
| Q06–10 | Compare staff replies, substitutions and delivery objections | Cited retrieval |
| Q16–20 | Find examples supporting sales and request metrics | SQL followed by cited retrieval |
| Q25–28 | Historical counts, channel attribution, reasons and current inventory | Unsupported with zero calls |
| Q29–30 | Ambiguous missed inquiries and sales rankings | Clarify with zero calls |

The [archived v3 questions](baselines/synthetic-v3/golden_dataset.jsonl) and [v3 fixture](baselines/synthetic-v3/fixture.json) match the working files at the start of Phase 3 byte for byte. That fixture already included Phase 2 outcome fields. See the historical results below for the configuration of the original v3 run.

Run the offline scorer in the separate Ragas environment from the repository root.

~~~powershell
python -m venv data/local/ragas-env
$python = ".\data\local\ragas-env\Scripts\python.exe"
& $python -m pip install -r evaluation/requirements.txt
& $python -m unittest evaluation.test_ragas_eval evaluation.test_benchmark
& $python -m evaluation.ragas_eval --bm25
~~~

### Assistant replay

Replay uses the production routing loop, parser and retrieval code with an isolated SQLite fixture and in-memory cosine ranking. SQLite dialect gaps are tracked separately from assistant failures. Questions and synthetic evidence are the model inputs. The scorer holds the references and expected routes.

Run replay in the application environment and judge and score in the Ragas environment. Install the application dependencies in the Ragas environment before running the judge. Replay and judging use Gemini and the shared persistent quota. Scoring reads checkpoints offline.

~~~powershell
.\.venv\Scripts\python.exe -m evaluation.replay
& $python -m pip install -r tools/requirements.txt
& $python -m evaluation.judge
& $python -m evaluation.ragas_eval --saved
~~~

The v4 checkpoints live under ignored \`data/local/phase3/synthetic-v4/\`. Replay and judging reuse completed entries for the same fingerprint. Use \`--predictions path.jsonl\` to score an exported run offline.

### Review rubric

Review each completed answer against the buyer's question, the reference and the actual tool outputs. Check each number, unit, denominator and product/state assignment. Check that paid, billed, offered, ready and received retain their individual meanings. Assess whether the answer stays within the requested dates and whether every claim is supported by its cited message or SQL. An unsupported question should explain the specific missing fact. A clarification should ask for the missing decision without guessing. Record case ID, verdict and a short reason. Keep this semantic assessment alongside the deterministic checks and label its reviewer.

### Synthetic-v4 results so far

The offline BM25 baseline covered all 10 ranked questions at depth three. Mean ID precision was 36.7% and recall was 85.0%. Q16 had zero hits and Q08 found one of two relevant chats.

Gemini produced 19 checkpoints, including 18 completed responses and one quota interruption. Eleven cases had yet to start when the persistent counter reached 150/150.

| Intended route | Checkpoints / planned | Exact tool route | Final wording checks | Additional result |
| --- | ---: | ---: | ---: | --- |
| SQL | 7/14 | 6/7 | 4/7 | 5/7 SQL results matched |
| Retrieval | 3/5 | 1/3 | 1/3 | 1/3 had sufficient citations |
| SQL then retrieval | 4/5 | 0/4 | 0/4 | 0/4 had sufficient citations |
| Unsupported | 3/4 | 0/3 | 0/3 | One quota interruption |
| Clarification | 2/2 | 0/2 | 0/2 | Neither requested clarification |

Codex reviewed the checkpoint responses against the synthetic facts. Q01, Q04, Q10, Q15, Q22 and Q23 gave the requested facts. Q22 also retrieved examples the buyer had not requested. The wording checks missed its Telugu units even though the quantities and units were correct. Q06 and Q08 routed qualitative questions to SQL. Q11 and Q19 applied a date field to a rollup that lacks that field. Q17 and Q21 generated queries that passed the production parser and hit SQLite's `FETCH WITH TIES` limitation. Q25 gave a historical count using final outcomes and cited a separate resolved delay. Q29 inferred a definition of missed inquiries instead of asking. These are evaluation findings. The August extraction remains a separate audit.

Across the seven attempted questions intended for retrieval, mean precision was 5.7% and recall was 14.3%, including six cases that never retrieved evidence. Q10 cited the fee objection and acceptance and scored 1.0 on Ragas faithfulness, the only eligible cited answer. The result describes one answer.

The 19 current traces reported 33 provider calls and 43,196 generation tokens. Median latency was 1.83 seconds excluding quota waits. Total quota wait time was 100.96 seconds. The earlier Q29 timeout consumed two more calls and reported 1,178 tokens. Judging used two calls and 2,733 tokens. Four embedding batches and one failed network reservation account for the remaining attempts. These costs exclude one-time extraction.

On the two matched sales controls Q01 and Q04, both versions gave the requested results with two calls per question. V3 used 3,517 generation tokens and took 9.58 seconds in total. V4 used 4,876 tokens and took 4.55 seconds. The revised cases and partial coverage limit comparison across the full suites.

### Completed synthetic-v4 replay

The resumed run reused the checkpoints and embeddings. All 30 cases produced a completed response. The tool route matched on 15/30 and the final wording checks passed on 10/30. Every case stayed within two tool attempts.

| Intended route | Exact tool route | Final wording checks | Additional result |
| --- | ---: | ---: | --- |
| SQL | 13/14 | 7/14 | 7/14 SQL results matched |
| Retrieval | 1/5 | 1/5 | 1/5 had sufficient citations |
| SQL then retrieval | 1/5 | 1/5 | 1/5 had sufficient citations |
| Unsupported | 0/4 | 1/4 | All four attempted tools |
| Clarification | 0/2 | 0/2 | Neither requested clarification |

Mean retrieval precision was 6.0% and recall was 20.0% across the ten cases intended for retrieval. Eight cases had zero relevant hits. Q10 and Q20 were the two eligible answers, and both scored 1.0 for faithfulness against the tool evidence.

Codex reviewed the resumed answers against the fixture. Q20 correctly summed three signed sales lines to 50 and cited the requested message. The SQL scorer flagged the raw rows because it expects an aggregate. Q05 gave the correct four net packs and incorrectly claimed there were no returns. Q13 counted an extra unresolved mention as a request. Q27 generalized a delivery-fee cancellation example to the entire fixture. Q28 declined an exact order quantity after unnecessary lookups. The two SQLite ranking limitations from the initial run still apply.

Across the 30 final traces, Gemini reported 53 calls and 69,599 generation tokens. Median latency was 2.10 seconds excluding 186.35 seconds of total quota waits. The two earlier interrupted traces used four more calls and reported 3,922 tokens. Embedding used four calls and judging used four calls and 5,800 tokens. These figures exclude extraction. Across the five sales controls, v3 and v4 each used ten provider calls. V3 reported 8,615 tokens and 16.16 seconds of latency. V4 reported 12,341 tokens and 16.68 seconds. The remaining August extraction audit is tracked separately.

### Synthetic-v3 results

On 16 December 2026, all 30 synthetic-v3 questions ran through the assistant with Gemini 3.1 Flash-Lite and the synthetic database adapter. The same model judged Ragas faithfulness, so the assessment can share the assistant's biases. The questions and evidence changed since v1. Scores across versions are not directly comparable.

| Workflow | Result | Check |
| --- | ---: | --- |
| Sales | 5/5 | Four numeric results and one exact ranking |
| Chat search | 4/5 | Cited answers. Q09 looked for insulin sales after retrieving the unanswered inquiry. |
| Counts among retrieved chats | 3/5 | Correct scoped counts. Q11 attempted blocked message-text access. Q15 missed one chat and skipped aggregation. |
| Sales plus chat | 2/5 | Correct number and citations. Q16 and Q17 stopped before tool execution. Q20's SQL was rejected. |
| Full review | 0/5 | Q21 covered all chats but SQL was rejected. Q22–25 validated only 7, 7, 3 and 2 of 18 chats respectively. The assistant withheld totals and rankings. |
| Decline or clarify | 1/5 | Q27 declined supplier selection. Q26, Q28 and Q29 attempted rejected queries. Q30 assumed revenue without asking. |

The expected tool sequence matched on 17/30 questions and the expected mode on 22/30. All stayed within two executed calls. Mean ID precision was 20.0% and recall was 76.7% across 15 ranked questions, including three with no retrieval. On the 12 that ran retrieval, mean recall was 95.8%. The assistant retrieved five chats per search. The separate offline BM25 baseline uses three.

Only **9/20** chat questions produced cited answers. All nine had verified quotes and cited relevant conversations. **Ragas faithfulness averaged 84.1% over those nine answers** against actual tool payloads. The other 11 contributed zero citation recall and were excluded from faithfulness. This measures support for claims, not overall correctness.

The run reserved 97 of 150 local attempts, including 72 assistant requests, 18 judge requests, four embedding batches and three reservations from interrupted attempts. The completed assistant and judge traces reported 78,179 and 21,831 tokens respectively. Median assistant latency was 5.22 seconds excluding local throttling and precomputed embeddings. Local throttling added 6.41 seconds per question on average. No provider rate-limit response was observed.

### Original synthetic-v1 results

The following question IDs refer to the original Copilot-reviewed suite. The initial run used Gemini 3.1 Flash-Lite for the assistant and Ragas 0.4.4 Faithfulness with the same model as judge. The judge decomposed the answer into claims and checked them against the exact tool payloads supplied to the answer generator. Shared model bias is possible. Faithfulness measures support in those payloads, which can themselves contain incorrect SQL results.

| Check | Baseline | Interpretation |
| --- | ---: | --- |
| Expected tool sequence | 27/30 | Three sequences differed from the reference. All stayed within two calls. |
| Expected mode | 27/30 | Search and classification share a tool, so this check is separate. |
| Ragas ID precision / recall at 5 | 28.0% / 98.75% | 20 search and candidate questions. All retrieved at least one relevant chat. |
| Sales SQL numeric match | 5/6 | Q04 returned the wrong daily revenue. |
| Candidate SQL count match | 2/4 | Missing SQL counts score as failures. The same two matched within the reviewed subset. |
| Chat answers with citations | 15/21 | Six returned no verified answer. All 15 had verbatim quotes in cited source messages. |
| Citation recall | 70.2% | Mean fraction of relevant conversation IDs cited, including zeros for missing answers. |
| Ragas faithfulness | 91.0% | Mean over the 15 cited chat answers only. Six abstentions had no claims to judge. |
| Unsupported requests | 3/3 | No calls for supplier discounts, channel attribution or current stock. |
| Exhaustive ranking | 1/1 | All 15 chats validated. Correct product attribution on four requests and all three counts, including the tie. |

Q19 retrieved three of four relevant conversations. A case-sensitive group filter then returned zero despite three validated findings. Q22 failed to aggregate. Q08, Q10, Q15, Q17, Q22 and Q27 lacked cited answers. These failures make automated purchase decisions premature. Separately, an independent model read the four multilingual questions against the fixture and agreed with the reference conversations. The assistant cited the correct chat on three of four. No human-reviewed score is claimed.

The exhaustive case ranked Dolo 650 first with two requests and Telma 20 and Telma 40 tied at one each. A single small fixture cannot establish completeness on the August corpus. Offline tests separately cover partial review, targeted follow-up, parallel calls and a blocked third call.

Median assistant latency was 4.06 seconds excluding quota waits and precomputed embeddings. Mean local throttling added 11.61 seconds per question. Provider-reported generation tokens totaled 83,319 for the assistant and 36,789 for the judge. The baseline used 68 generation, 30 judge and three batch embedding requests. Four targeted checks after prompt changes used 13 additional reservations including failures, for 114 of 150 total. The original scores remain unchanged. The revenue check returned 108 and the Telma availability check cited evidence. The shortage count still conflicted with SQL and the split-delivery answer still skipped SQL. Recheck these failures before deployment.

## Medicine spelling benchmark

The December 17 retrieval replay compared the previous normalized resolver with one-edit brand matching on the same 743 August conversations. Only question text went to the embedding model. The replay used the full question directly without Gemini routing, phrase extraction, classification or answer generation.

| Hybrid + SQL | Previous | Revised |
| --- | ---: | ---: |
| Recall@5 on 14 model-reviewed ranked questions | 83.3% | 83.3% |
| Recall@50 on 26 positive regex probes | 80.5% | 80.5% |
| Recall@50 on 12 correctly spelled SKU probes | 100% | 100% |
| Recall@50 on the same probes with one inserted letter | 53.0% | 98.8% |

The model-reviewed set uses the application depth of five and excludes one ranked question with no labeled positives. Explicit full reviews bypass ranking and are evaluated separately. The original regex and SKU probes use a depth of 50. The SKU diagnostic shares annotations with SQL lookup. Its controlled spelling errors cannot establish accuracy on naturally occurring typos. Private per-query results are in `data/local/ground743/retrieval_results.md`.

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

At both @5 and @20, Hybrid + SQL won 5, tied 21 and lost 0 against Hybrid. The Phase 3 replay reproduced these scores at depth 50 in 3.03 seconds of ranking time, excluding cached embeddings and loading.

## SKU diagnostic and limitations

All 12 SKU probes scored. Hybrid recall@5 was .207 and Hybrid + SQL was .392. This comparison is circular because the labels and SQL lookup share resolved SKU annotations.

Text labels use fixed patterns and speaker direction. They miss paraphrases and can include incidental mentions. Lexical overlap favors BM25, and zero-positive exclusions can hide coverage gaps. Independent human review is needed before drawing conclusions about retrieval quality. Rankings support examples, not population counts.
