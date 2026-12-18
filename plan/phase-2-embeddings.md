# Phase 2 embedding plan

Historical data-build phase. The [current four-phase roadmap](roadmap.md) tracks the application milestones.

Status — August production indexing is published in Aiven with 743 chunk rows, 724 unique vectors and 4,688 source message links. The build used 31 production batches. Read-only retrieval and proxy benchmark tests are implemented. See the [benchmark notes](../evaluation/README.md) for limitations and the [roadmap](roadmap.md) for independent review and remaining application work.

The synthetic Gemini pilot used three calls for two documents and one query. The relevant document scored 0.7561 versus 0.6131 cosine similarity. A cached replay made zero calls. This tests connectivity and ranking on one example. The user subsequently authorized Gemini production indexing of the reviewed August snapshot.

## Chunking and privacy checks

Keep the supplied episode boundaries. Render the reviewed text in source order with customer and store roles. Replace each synthetic delivery point ID with its mapped neighborhood and city for search, retaining the original reference only in restricted metadata. Compute the content hash after this transformation.

Try the whole episode first. If it exceeds the model budget, take the longest prefix of complete messages that fits. Repeat the last message at the next boundary only when the next new message also fits. For example, if three messages fit per chunk, a seven-message episode produces groups 1–3, 3–5 and 5–7. Count each source message once when merging results. Report episodes split, total chunks, overlap and any oversized messages before inference.

Use the reviewed local text for both indexing and citations. The Aiven message table uses generic display aliases for names. The local retrieval overlay uses the [Name] placeholder. Name screening is Hyderabad-specific and requires review before use elsewhere. Keep original files unchanged. Stop if a source digest changes, a repeated identity field or phone pattern remains, or a mapped neighborhood is lost. Spot-check free-form names and address fragments in the rendered pilot before expanding. Pattern checks alone cannot establish anonymity.

## Decision

Run the approved fixed synthetic Gemini pilot in ingestion/gemini_pilot.py. Keep [multilingual-e5-base](https://huggingface.co/intfloat/multilingual-e5-base) as a local fallback for private corpus and query embeddings. Its 768 dimensions fit the current pgvector column. Benchmark English, Hinglish and Tenglish before choosing a production model.

The raw files and Aiven messages are restricted, and the 104 local edits feed both the reviewed retrieval text and the Aiven display copy. Medical context can remain sensitive even without names. [Google's unpaid-service terms](https://aistudio.google.com/docs/terms#unpaid-services) exclude sensitive, confidential and personal information. Only the authorized reviewed August passage text may go to the production embedding endpoint. Keep raw conversations, identifiers, evidence bindings, unreviewed queries and citations out of requests.

## Build and verification

1. Verify the Aiven snapshot with the loader and run the local redaction checks. Require 743 episodes, 4,688 messages, the approved source hash and mapping version 5. Use the reviewed map from redaction.py with the original message keys in passages.py. Never pass raw Aiven content through as fallback. Exclude IDs, timestamps, labels and medicine annotations from model input. Retain mapped neighborhoods and keep delivery identifiers out of model input.
2. For Gemini Embedding 2, use one independent embedding request object per distinct passage in batchEmbedContents with 768 dimensions. Prefix the speaker-labelled text with `title: Pharmacy conversation | text: `. Use the matching query format `task: search result | query: `. The production splitter uses a conservative 7,000 UTF-8 byte guard including the prefix. This is a size proxy, not a tokenizer measurement. The longest reviewed input is 3,510 bytes. No episode needs splitting.
3. The supplied free-tier screenshot shows limits of 100 RPM, 30,000 TPM and 1,000 RPD. Space batches by at least 21 seconds, with at most 24 independent passages per call. The 743 episodes yield 724 unique inputs and 31 production calls from an empty cache. Stop on any HTTP error, including 429. A persistent attempt ledger prevents unlimited retries. Other clients share project limits. Do not infer exact token usage from bytes or the 28-day peak display.
4. Resume remaining batches from verified cache entries. Use a build ID covering source, redactions, model and chunking. Stage rows and validate ordered evidence, hashes and full message coverage before committing to conversation_chunks. Roll back on mismatch. A replay should add no rows or model calls. Serve only the verified build.
5. Build BM25 from identical passages. Compare BM25, exact pgvector cosine and RRF on at least 30 reviewed queries. Record recall at 5, missed evidence, citation correctness and latency per language. Include number-heavy examples, reported delays and cancellations, and products with no SKU. Never infer counts from ranked examples.
6. The approved synthetic pilot accepts only fixed fixtures. It caches validated vectors by model, dimensions and text hash, resumes from cache and caps attempts at five including retries. Attempts are spaced by at least 15 seconds. It stops on HTTP errors without automatic retries. Read GAI_API_KEY locally. The synthetic pilot has its own independent cache and limit. Production authorization is scoped to the reviewed August input. Keep model-specific indexes separate and never use a cloud fallback automatically.
