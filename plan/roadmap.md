# Pharmacy order desk roadmap

Start here for implementation order and progress. Work from the first unchecked task unless the user sets a different priority. Check off each item after verification and record the supporting test or result alongside it.

Consult the [architecture reference](architecture.md) for schemas, retrieval rules and tool contracts. Use the [migration notes](phase-1-migration.md) and [embedding notes](phase-2-embeddings.md) for reproducible data and index builds.

## Completed foundation

- [x] Load the prepared sales, catalogue and conversation data and publish conversation embeddings.
- [x] Implement dense search, BM25, RRF and SQL-assisted medicine lookup.
- [x] Provide a [cached benchmark](../evaluation/README.md) and a [synthetic retrieval demo](../retrieval/demo.py).

## 1. Implement SQL analytics

- [ ] Add allowlisted read-only reports for recorded sales and other reliable structured fields. Label scaled amounts, units, date bounds and returns.
- [ ] Verify known totals, joins, ties and unresolved product codes with synthetic fixtures. Reject unsupported measures and filters.

## 2. Integrate Gemini, tool calling and query handling

- [ ] Define simple Pydantic schemas for tool arguments and answers. Dispatch only `run_sql_analytics`, `hybrid_search_conversations` and `analyze_conversations` through Python.
- [ ] Add manual function calling with bounded retries, request quotas and safe errors. Verify invalid arguments and tool failures with synthetic questions. Keep private text out of logs and unapproved model calls.
- [ ] Extract verbatim medicine spans, validate offsets and resolve locally. Preserve ambiguous names and fall back to the deterministic resolver.
- [ ] Route recorded facts to SQL and text questions to retrieval or analysis. Clarify ambiguous measures. Fetch reply links and nearby messages within scope.
- [ ] Test unresolved products, multilingual phrases, context boundaries and redaction. Keep annotations out of search text.

## 3. Build RAG analysis

- [ ] Classify retrieved candidates against the question, validate message citations and aggregate deduplicated requests in code. Report unknowns and candidate coverage with rankings.
- [ ] Allow exhaustive review only when the user explicitly requests examination of every conversation. Verify completion against the eligible set and flag incomplete scans.
- [ ] Test repeated follow-ups, unsupported claims, zero hits and candidate-only rankings. Bound model calls and token usage.

## 4. Evaluate with Ragas and targeted checks

- [x] Prepare the [30 synthetic cases](../evaluation/golden_dataset.jsonl) and run [offline Ragas checks](../evaluation/README.md#synthetic-ragas-suite). Copilot CLI reviewed the labels. The BM25 baseline covers 20 retrieval questions.
- [ ] Replay the same questions through the assistant on the synthetic fixture. Check tool selection, numeric answers, coverage, abstentions and cited evidence. Use a bounded Ragas faithfulness review on actual responses.
- [ ] Spot-check model labels with a human reviewer and keep any real-data assessment separate from synthetic results.
- [ ] Compare baseline retrieval with the proposed flow for missed evidence, retrieval accuracy, answer quality, latency and token consumption. Record limitations and review errors.

## 5. Serve the assistant through FastAPI

- [ ] Add a FastAPI `POST /ask` endpoint with typed answers, citations, scope and safe errors. Verify privacy and quota handling through synthetic end-to-end tests.

## 6. Polish the README and create a usable web demo

- [ ] Polish the README and create a usable web demo with a question form, coverage labels and clickable citations. Verify sales, exploratory, ranking, explicit full-review and unsupported questions.
