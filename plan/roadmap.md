# Pharmacy order desk roadmap and milestones

Use this file for progress and the [architecture](architecture.md) for decisions. Check off work only after verification. The [migration](phase-1-migration.md) and [embedding](phase-2-embeddings.md) notes document the completed data build.

## Verified baseline

- [x] Publish August data and embeddings to Aiven. Verify hybrid search, spelling-tolerant medicine matching, constrained SELECTs and restricted `rag_retrieval` and `rag_analytics` logins.
- [x] Connect Gemini behind [POST /ask](../docs/operations.md#local-question-api) with two tools, at most two calls, scoped citations, safe errors and request budgets.
- [x] Run the [synthetic-v3 baseline](../evaluation/README.md#synthetic-v3-results), including nine eligible Ragas faithfulness cases in 97 of 150 local attempts across replay and judging. Preserve the original 30 cases and prior benchmark caches for comparison.
- [x] Annotate 743 August conversations for private evaluation and independently double-review a sample. These model-reviewed chat labels cannot certify individual request outcomes. Human validation remains outstanding.

- [x] Compare manual query expansion on 743 August chats. With full-depth hybrid + medicine matching, mean Recall@100 rose from 74.0% to 79.2% across 18 questions with positive labels. Recall@200 fell from 86.7% to 86.2%. Retrieval only. Private breakdown in `data/local/ground743/suite_results.md`.

- [x] Add spelling-tolerant medicine retrieval and replay the August benchmark. Hybrid + SQL Recall@5 stayed at 83.3% on 14 ranked questions with positive evidence. Recall@50 on 12 controlled typo probes rose from 53.0% to 98.8%. See the [evaluation notes](../evaluation/README.md#medicine-spelling-benchmark).

## Phase 1. Extract and validate request outcomes

**Published in Aiven.** The [request outcome fields](architecture.md#request-outcomes) are available through the Phase 2 SQL tool. Private decisions and audit files are in `data/local/outcomes/`.

- [x] Specify the outcome vocabulary, request anchors, evidence and final-state counting rules.
- [x] Verify the static August source against the reviewed Aiven snapshot. Confirm 743 ordered episodes and 3,717 mention records including their source messages and product mappings.
- [x] **Annotate once.** Use fresh Copilot CLI sessions with tools disabled on reviewed August text and local tag numbers. Include untagged episodes. Keep outputs in ignored private storage. No reusable Gemini extractor.
- [x] **Blind audit.** Independently annotate a seeded sample of 100 chats without the first decisions. Compare request attribution, final states, quantity, units and offers. Report unalignable rows, support and disagreements. Agreement between model sessions does not establish human accuracy.
- [x] **Reconcile.** Recheck disagreements, missing items, duplicate requests, evidence, sender roles and invalid outputs. Separate unsupported requests from successful annotations. Report unverified and rare outcomes explicitly.
- [x] **Publish.** Verify every row against the same snapshot. Reject incomplete or invalid updates. Test rollback and idempotent replay in Aiven. Enable analytical metrics separately after checking reliability and known totals. Keep prior human review limitations visible.

**Original seven-state baseline (superseded).** Read back all 3,717 rows after commit. The dry run rolled back successfully and replay updated zero rows. There are 2,544 request anchors (1,784 unknown, 692 unanswered, 33 fulfilled, 32 out of stock, 2 delayed, 1 partially fulfilled, 0 cancelled), 5 follow-ups and 1,168 other mentions. Requested quantities are present on 1,531 anchors and 5 have a recorded substitute offer.

**Audit limits.** After deterministic sender and format checks, the two Copilot passes agreed on state or role for 353/365 aligned mentions and on state, quantity, unit and offer or role for 320/365. Two of 100 chats had unaligned lists. Only 3 shortage positives overlapped and no fulfillment positives overlapped. These are model agreement figures before adjudication. Rechecked 179 flagged chats and corrected invoice-only fulfillment claims. There were no usable in-episode reply links. The first pass flagged 63 chats for a separate gap review. Do not treat an unknown as a failure or use this sample as proof of class precision.

### Revised August outcomes published

- [x] Add `available`, `ready` and `billed`. Revisit all 63 flagged chats using Copilot CLI and local checks. Recover 242 customer mentions in 59 flagged chats and 31 in 14 other chats. Four flagged chats yielded no additional reliable product. One new mention had a unique exact catalog match. Preserve the other 272 without a SKU.
- [x] Verify the 3,990 rows against the staged values after commit, including 2,819 request anchors, 5 follow-ups and 1,166 other mentions. The rollback test restored the baseline and replay made zero changes. Results are private in `data/local/outcomes/v2validated.json`. The prior blind audit covers only the old taxonomy.

| Final observed state | Requests |
| --- | ---: |
| Billed | 1,261 |
| Unanswered | 773 |
| Unknown | 603 |
| Out of stock | 57 |
| Ready | 54 |
| Available | 34 |
| Fulfilled | 32 |
| Delayed | 3 |
| Partially fulfilled | 1 |
| Cancelled | 1 |

- [x] Correct the residual identifying text flagged privately in `data/local/outcomes/privacy_review_v2.json`. Publish one corrected display message and one replacement passage embedding in Aiven. Verify rollback, no-op replay and read-only reconstruction of all 743 passages. Reuse the other 742 vectors and update the local approved build reference.
- [ ] Independently audit the revised classes, unresolved names and ranking quality before relying on purchasing rankings. The drop from 70.1% to 21.4% unknown measures coverage only.

## Phase 2. Simplify the two tools and Gemini routing

- [x] Expose approved request fields through read-only `execute_sql`. Verify Aiven role grants, date and episode scope, unknowns, unresolved names, follow-ups, distinct chats, ties and joins against the published build. Read back all 2,819 request anchors by final outcome.
- [x] Route structured metrics directly to SQL and use `retrieve_conversations` for qualitative questions and cited examples. Verify Gemini SQL-only and SQL-then-retrieval routes on synthetic data. The combined route returned a citation within two tool attempts.
- [x] Remove the old scan mode, classification batches and temporary findings from runtime, prompts and operations guidance. Preserve approved build, date, privacy and quota checks. Keep the historical benchmark results for comparison.

## Phase 3. Evaluate the revised assistant

**Completed on 18 December 2026.** The synthetic and live evaluations are complete for the demo. The final live baseline is `live-13-routing-v2`. Phase 4 is the final phase. Independent human validation of the August data remains open.

- [x] Specify the [Phase 3 implementation handoff](phase-3-evaluation.md) for the revised assistant, including the 30 buyer questions, fixture changes and scoring contract.
- [x] Preserve synthetic-v3, build synthetic-v4 and revise all [30 synthetic cases](../evaluation/golden_dataset.jsonl) and their scorers. Verify the fixture and expected answers independently before replay.
- [x] Verify SQL totals, ties, routing, retrieval, citations and incomplete-build handling in offline tests. Run the BM25 baseline on all ten ranked cases.
- [x] Record partial live replay findings and compare matched sales controls. The [v4 results](../evaluation/README.md#synthetic-v4-results-so-far) cover 19 checkpoints and one eligible faithfulness judgment. The persistent cap reached 150/150.
- [x] Complete the [30-case synthetic replay](../evaluation/README.md#completed-synthetic-v4-replay) and score both eligible answers with Ragas faithfulness. Verify routing, evidence coverage, provider cost and the separate August extraction audit status. Record quality gaps from the replay.

- [x] Prepare the [compact review set](../evaluation/compact/README.md) and verify its synthetic totals and evidence references locally. Buyer review and model replay are pending.
- [x] Prepare a separate private August key for ten buyer-approved questions across five routes. Verify four numerical references and 13 message citations against local records. Human validation remains pending.
- [x] Run the ten approved questions on the live August snapshot. All four labeled chats ranked first with hybrid retrieval. The normal path selected the expected tool flow on four of ten questions and produced one cited chat answer. Ragas scored four guided answers. The normal cited answer's judgment timed out. See the private August results for per-question failures.
- [x] Benchmark five broad buyer questions on the live August snapshot with existing labels and a reviewed top-ten pool. Hybrid found relevant examples for all five questions by rank ten. Dense led on Precision@5 and known Recall@50. Per-question comparisons and label limitations are in the private August retrieval report.
- [x] Re-label all 743 August conversations against the five approved questions using tool-disabled Copilot CLI. Verify all 3,715 judgment slots and compare BM25, dense, hybrid, multi-query dense and multi-query hybrid on the same build. Use the five-question run as the active comparison. Multi-query hybrid led at Precision@5 and multi-query dense led at Recall@50. Spot-check errors and sensitivity results are documented in the private run reports.
- [x] Complete the separate 15-question August retrieval evaluation, with 743 conversations reviewed against all 15 questions. Cache 60 Gemini expansions and 75 embeddings. Score the ten retrieval-only questions before the full suite, and compare fixed SQL filters with unrestricted retrieval on the five mixed cases. Private results document the weighting tradeoffs, SQL candidate coverage and model-reviewed label caveats.

- [x] Replay cached multi-query hybrid rankings for all 15 August questions with Gemini 3.1 Flash-Lite reranking up to 30 candidates. Verify baseline parity, candidate membership and unchanged Recall@50. Precision@5 rose from 30.7% to 46.7% with validated retries, or 38.7% with simulated fallback on four incomplete lists. Two singletons bypassed inference. Private results include timing, model-reviewed label limitations and per-question ranks. Production retrieval is unchanged.

- [x] Compare four expansion strategies on the same 15 August questions. Cache 75 new probes and vectors. Verify earlier rankings and rerank the two Recall@50 leaders with shared Flash-Lite relevance scores and separate top-50 candidate sets. The original multilingual strategy reached 15/15 Hit@5 and 67.2% Recall@5, with Precision@5 falling from 46.7% in the earlier top-30 run to 44.0%. Scoring and depth changed together. See the private four-strategy report for per-question results and limitations.

- [x] Extend Flash-Lite reranking to C and D on all 15 questions. Reuse overlapping scores and score 196 additional pairs in five batches. Verify A/B parity and unchanged candidate membership. C and D both reached 46.7% Precision@5, 68.9% Recall@5 and 15/15 Hit@5. C led nDCG@5 at 0.851. Batch effects and the lack of a held-out set limit interpretation.

- [x] Freeze [Strategy C](../README.md#august-buyer-questions) for the local question API and synthetic replay. Generate four English search variants during routing, batch embeddings, fuse five hybrid rankings and rerank up to 50 scoped conversations with Gemini 3.1 Flash-Lite. On 15 August questions, reranking improved Precision@5 from 33.3% to 46.7%, Recall@5 from 48.7% to 68.9% and nDCG@5 from 0.640 to 0.851. Hit@5 reached 15/15. Verify all 15 saved orders through the dispatcher against read-only Aiven with cached probes, vectors, scores and fixed mixed scopes. All 100 distinct offline tests passed across the application and Ragas environments.
- [x] Archive retired retrieval experiments and isolate the Strategy C demo source in a private 16-file ZIP. Verify API startup and input validation without the evaluation tree, private datasets or credentials. Recheck all 15 retrieval cache records and 100 offline tests. Keep the Ragas fixtures, historical baselines and quota state separate from the demo.
- [x] Prepare the private 13-question August live key alongside the original ten. Reuse Q08 and Q11 from the retrieval suite and add a top-three net revenue ranking. Verify the new source references and both SQL checks against saved August records. The two reused questions belong to the tuning set.
- [x] Replace B03 and B04 in the 13-case live key with retrieval-only questions about urgency and discount requests (Q03 and Q07). Verify the seven relevant conversations and their source messages. Preserve the other 11 cases and the original ten-case baseline.
- [x] Audit the five routes, SQL guidance, expansion, scoring and synthesis prompts. Pass SQL-selected chats to both search channels within the same request and keep IDs out of model results. Verify six read-only August SQL controls and the 233-chat no-reply selection against all 50 cached candidates. Switch the private live runner to 13 cases and Strategy C, check its wiring with mocked turns, pass 106 offline tests and refresh the demo ZIP. These checks used no new Gemini calls.
- [x] Let Flash-Lite choose the evidence depth while scoring up to 50 candidates. Report coverage and truncation. Verify depths of 1, 12 and 50, explicit caps, fallback and the refreshed demo ZIP with mocked model outputs. All 107 distinct offline tests passed. The original fixed-cutoff benchmarks remain unchanged.
- [x] Designate the private 13-question August key as the [active live RAGAS suite](../evaluation/README.md#active-live-ragas-evaluation). Verify the references, adaptive depth criteria for six chat cases and the runner's actual-depth metrics using offline checks.
- [x] Run 13 live cases with adaptive Strategy C. Seven followed the intended workflow. Codex review found five passes, one partial and seven failures. Six cited answers averaged 22.2% RAGAS faithfulness with the original judge inputs and 77.8% with SQL and full tool context. The assistant used 61,223 tokens with median 2.72 seconds excluding quota waits. See the private live-13-adaptive-v1 report.
- [x] Separate planning from SQL generation, supply resolved product candidates, apply the no-reply selection, validate structured citations and enrich judge context. Keep Strategy C fixed. Verify 113 offline tests and the demo ZIP. The full 13-case replay produced 12 correct routes and seven full passes. After six targeted live rechecks, 13 routes matched and nine answers passed with four partials. Rescored baseline faithfulness was 94.4% across six cited answers, compared with 95.6% across nine on replay and 100% across nine after rechecks. See the private live-13-adaptive-v2 comparison. Duplicate citation formatting was tested offline after scoring.
- [x] Replay all 13 August cases with Gemini 3.5 Flash-Lite for generation and the existing Gemini 3.1 Flash-Lite reranker. The 3.8 and 3.6 Flash judge trials encountered provider errors or timeouts. Gemini 3.5 Flash-Lite scored all eight cited answers at 100% faithfulness. Review found 12 correct routes, ten full passes, two partials and one failed route on the unanswered request count. Median app latency rose to 11.66 seconds excluding quota waits. The run reserved 64 of 100 attempts including judge trials.
- [x] Split routing, reranking and judging (Gemini 3.1 Flash-Lite) from SQL and answer writing (3.5 Flash-Lite). Count each embedding input toward local limits. Test descriptive responses on B02, B05 and B13 and recheck synthesis against saved evidence. B02 returned 773. B05 needed date guidance and still added unnecessary detail. B13 now displays the verified sample size. Both Gemma 4 probes returned 503. Verified 116 offline tests and refreshed the demo archive.
- [x] Run all 13 August questions with descriptive answers and rescore both runs with Gemini 3.1 Flash-Lite. Correct routes held at 12 of 13. Full passes declined from ten to seven. Faithfulness on the eight shared cited cases declined from 97.5% to 87.5%. The new configuration restored the unanswered count and regressed on the ambiguous missed inquiry and monetary rounding. Median app time decreased from 11.66 to 9.14 seconds excluding quota waits. The private comparison preserves every answer and score.
- [x] Remove unfiltered chat totals from model inputs, public response scope and limitations. Preserve example counts and SQL-verified totals. Verified 53 tool and endpoint tests and 32 evaluation tests offline.
- [x] Send the full reviewed dialogue from selected conversations to answer synthesis. Remove per-chat and aggregate dialogue caps and the associated warning. Verified 54 tool and endpoint tests offline.
- [x] Verify more detailed chat examples on two August questions and pass 55 tool and endpoint tests. Include the requested product, proposed alternative, reaction and relevant missing details. An offer from an unnamed company and a listing without a response were identified in the live check.
- [x] Refresh the private 13-question single-turn key for descriptive responses. Verify all 24 reference citations, six numeric controls, unchanged question wording and retrieval labels, and a fresh checkpoint location. Review detailed answers separately from RAGAS faithfulness.
- [x] Rerun the revised 13-case single-turn August key. All cases completed, four after HTTP 503 retries. Twelve routes matched. Review found seven passes, five partials and one failure. RAGAS faithfulness averaged 89.2% on ten cited answers and 99.1% on nine shared cases. The ambiguous missed-inquiry question repeated a routing instruction. Two monetary answers still truncated amounts. See the private live-13-descriptive-v2 comparison.
- [x] Round projected INR values after SQL aggregation in Python (decimal half-up) and filter copied instructions from buyer replies. Verified 123 offline tests across both environments and all 13 August cases in live-13-rounding-v1. Replayed three no-tool responses after narrowing the filter. Both rounding errors were corrected and the missed-inquiry question now clarified. An ambiguous ranking instead defaulted to ten products. Routes stayed at 12/13. Model review found eight passes, four partials and one failure. RAGAS faithfulness rose from 89.2% to 93.2% on ten cited answers but fell from 99.1% to 92.4% on the nine shared cases. The judge lacked evidence for chat-to-request cardinality and the assistant added unrelated definitions to a mixed answer.
- [x] Share business definitions between synthesis and RAGAS, select SQL definitions by validated relations and explain them only when relevant. Verified 125 offline tests and all 13 August cases in live-13-definitions-v1. Rescored the preserved rounding baseline. On nine common cited cases, faithfulness was 92.42% originally and after rescoring, then 93.43% on fresh answers. Request counting improved while the judge disputed wording about signed sales and the CAPS unit. Routing remained 12/13 with eight passes, four partials and one failure. Ranking clarification recovered but ambiguous inquiries regressed. Retrieval precision and recall fell to 86.19% and 68.35% with Strategy C unchanged.
- [x] Give the router the allowlisted schema, reporting bounds and supported derivations. The first live run matched 11/13 routes. Require a clarification field before choosing tools and stop on an unresolved decision. Verified 128 offline tests and all 13 August cases again in live-13-routing-v2. Both ambiguous questions clarified. WhatsApp attribution was correctly declined but classified as clarification. Route agreement held at 12/13. Answer review found eight passes, five partials and no failures. Faithfulness on the same nine cited answers rose from 93.43% to 98.77%, with judge variability on signed sales and reply status. Precision was 88.41% and recall 76.69%. App usage rose from 84,901 to 93,021 tokens over 39 calls. Both runs and the original baseline remain separate.

## Phase 4. Launch the web demo

Use the [Phase 4 implementation handoff](phase-4-web-demo.md) for the recruiter experience, six saved walkthroughs, conversational memory, free-tier deployment and verification steps.

- [x] Verify the local recruiter demo with six synthetic walkthroughs, keyboard-operable evidence, architecture paths and historical evaluation panels. Check phone and desktop screenshots and confirm that walkthroughs make no live queries. Add a synthetic screenshot and setup instructions to the README.
- [x] Verify the public response boundary with SQL, search, combined, clarification, unsupported, empty, truncated, invalid-reference and unavailable responses. Check turn-local citations, plain-text rendering and approved SQL display fields.
- [x] Verify three-turn React memory, eviction, independent example runs, reload and New Chat while a response is pending. Verify bounded history, effective question routing, changed dates and products, ambiguity and unrelated questions with synthetic model outputs.
- [x] Verify chat-to-sales and ranking follow-ups, direct reopening of the second displayed example and rejection of stale, forged, cross-session or out-of-scope references. Keep the original model rounds and two-tool limit.
- [x] Verify invitation access, origin checks, private response caching headers, shared quota reservation behavior with doubles, timeout release, daily reset and safe error states. Stage and smoke-test a local-only Vercel bundle with live disabled. The bundle excludes secrets, private directories, test data and evaluation artifacts.
- [x] Generalize clarification guidance across routes. Five local Gemini probes routed two rankings to SQL, negotiation to search, an unavailable policy to unsupported and an unspecified comparison to clarification. The sample shortage query passed parser validation and included joint leaders. SQL execution and final answer quality were outside this check. Passed 74 tool tests and 33 evaluation tests with three optional skips.
- [x] Carry resolved wording in the three-turn history and display the original buyer text. In a local Gemini router replay, two successive choices retained the original shortage filter through “latter” and an unrelated revenue question used its exact wording. Verified eviction and standalone questions on desktop and phone with mocked responses. Passed 75 tool tests, 33 evaluation tests (three optional skips) and eight browser tests. These checks cover routing and history, with final live answer accuracy still unmeasured.
- [x] Verify the two-pane chat view on desktop and phone. The transcript keeps earlier turns visible and live citations show the full reviewed conversation within the answer's date scope, with the cited message highlighted. Passed 75 tool tests and eight browser tests.
- [x] Verify direct access on loopback without entering an invite code. Confirmed a fresh local session and passed 76 tool tests.
- [x] Run all six walkthrough questions on the reviewed August snapshot. Prepare a private review copy with redacted excerpts and verified references. Cross-check the top three sales totals against both ranking runs and verify the public GitHub URL.
- [x] Package the six publication-approved walkthroughs and inspect the release bundle.
- [x] Publish the static portfolio on a new Vercel Hobby project. Verify the public page, approved client assets and disabled live access. The initial FastAPI deployment returned HTTP 500. [Public demo](https://order-desk-rag.vercel.app/)
- [ ] Deploy the web interface and API to a compatible host with live Aiven access, server-side secrets, TLS, access restrictions and request limits. Verify hosting timeouts against the request budget.
- [ ] Smoke-test the deployed URL with sales, chat search, combined analytics and safe refusals. Check that unauthorized visitors cannot retrieve private records. Add the verified demo link to the README.

**Local verification.** Clean lockfile install, lint, type checking, production build and six browser tests passed. Python checks passed for tools (73), retrieval (29) and evaluation (33 passed, three RAGAS skips in the project environment). The separate RAGAS environment passed its 11 tests. No new live model calls or evaluation runs were needed. Hosted processing approval, release content, target account checks and deployment smoke tests remain open.

**Milestone** — Authorized users can ask standalone and follow-up questions in the hosted demo without local files or a developer machine.

## Deferred evaluation work

- [ ] Check urgency reasons, negotiation breadth, unit reporting and unsupported frequency claims on fresh cases. Compare adaptive depth with five examples on separate held-out cases.
