# Pharmacy Intelligence RAG Assistant

[![Open the live demo](https://img.shields.io/badge/Open_live_demo-00796B?style=for-the-badge&logo=vercel&logoColor=white)](https://order-desk-rag.vercel.app/)  **[Explore six saved examples](https://order-desk-rag.vercel.app/#examples)** · [Evaluation](#assistant-evaluation) · [Architecture](#architecture)

**August net sales for Rejunet Tab 10 S were seven tablets. One customer asked for 50 on WhatsApp.** This assistant pairs **constrained Text-to-SQL** over sales records with **hybrid RAG** over multilingual conversations so pharmacy buyers can investigate demand that sales reports miss.

**LLM reranking raised Recall@5 from 48.7% to 68.9%** on 15 buyer questions. All 15 returned at least one relevant conversation in the top five.

The August 2026 dataset covers **28,462 sales and return lines** and **4,688 messages across 743 conversations** in English, Hinglish and Tenglish.

## One question, two sources

> How well did Rejunet tablets sell, and did customers have to wait for them?

| Source | What the buyer learns |
|---|---|
| Point-of-sale records | August net sales were **7 tablets (₹67.19)** for Rejunet Tab 10 S and **6 tablets (₹54.00)** for Rejunet OD. The two variants stay separate. |
| WhatsApp conversation | Staff initially said Rejunet was unavailable. A customer requested **50 tablets** and staff suggested collection the next day. The chat never confirmed pickup. |

The buyer can flag Rejunet for a replenishment review. The records don’t link the request to a sale, so subtracting seven from 50 would overstate what we know about unmet demand.

[Inspect the SQL results and cited messages](https://order-desk-rag.vercel.app/#worked-example) in the first saved example. Saved examples work even when live AI access is limited.

## Retrieval benchmark

| Same queries and candidates | Precision@5 | Recall@5 | Hit@5 | MRR@10 | nDCG@5 |
|---|---:|---:|---:|---:|---:|
| BM25 + dense retrieval with rank fusion | 33.3% | 48.7% | 86.7% | 0.796 | 0.640 |
| **After Gemini reranked the top 50** | **46.7%** | **68.9%** | **100%** | **0.922** | **0.851** |

**Why English query expansion?** I kept the original question in its own language and added four conversational English variants. Expanding into Hinglish and Tenglish too found more evidence at depth 50 (80.5% vs. 77.7% recall), but English expansion ranked relevant chats higher in the first five results (0.851 vs. 0.815 nDCG@5 after reranking).

The [four-strategy comparison](evaluation/README.md#august-buyer-questions) used ten search questions and five with fixed SQL filters. These model-reviewed labels informed strategy selection. Independent human validation is pending.

## Assistant evaluation

The final local run tested 13 single-turn questions across SQL, conversation search, combined lookup, clarification and unsupported requests.

| Measure | Result | What was checked |
|---|---:|---|
| Routing accuracy | **12/13** | Expected workflow selected |
| Answer quality | **8 complete, 5 partial** | Model review against reference answers and evidence |
| RAGAS faithfulness | **98.77%** | Mean claim support across 9 cited answers |
| Adaptive retrieval | **88.41% precision, 76.69% recall** | Actual evidence selected for 6 questions |
| Median latency | **4.12 s** | Local application time excluding quota waits |

**A supported answer can still be incomplete.** The assistant cited best-price and percentage-discount requests but missed other negotiation patterns. All six conversation questions overlapped retrieval tuning, so the [evaluation](evaluation/README.md#active-live-ragas-evaluation) measures regression performance on familiar questions.

## Architecture

The [React and TypeScript client](web/src/client.ts) sends up to three recent exchanges to [FastAPI](api.py). One [Gemini call](tools/gemini.py) resolves follow-ups, chooses a workflow and generates search variants when needed. The server allows at most two sequential tool calls.

```mermaid
flowchart TD
    Q[Question + recent turns] --> R[Resolve references and route]
    R -->|No lookup| C[Clarify or explain a data gap]
    R -->|Structured or mixed| S[Validate and run read-only SQL]
    R -->|Search| X[Original query + four English variants]
    S -->|Mixed| F[Apply chat filter or product terms]
    F --> X
    X --> B[BM25 keyword search]
    X --> D[pgvector cosine search]
    B --> M[Reciprocal rank fusion]
    D --> M
    M --> P[Prioritize medicine matches]
    P --> K[Flash-Lite reranking and adaptive selection]
    R -->|Cited follow-up| O[Verify and reopen example]
    O --> E[Gather dialogue and any SQL evidence]
    K --> E
    S -->|SQL only| A[Generate answer]
    E --> A
    A --> V[Check references and display citations]
```

- **[Count requests once](tools/sql.py).** A chat can contain several products and repeated follow-ups. Each distinct product request has an original mention. SQL counts those originals, keeping unanswered requests separate from conversations with no staff reply.
- **[Hybrid retrieval](retrieval/search.py).** BM25 matches terms such as product strengths. Exact cosine search in pgvector finds semantically similar messages. Reciprocal rank fusion (RRF) combines both rankings per query, then merges the five conversation lists. SQL filters apply to both searches before ranking.
- **[Adaptive retrieval](tools/conversations.py).** Gemini Flash-Lite scores up to 50 chats and chooses the evidence depth in one call. An invalid ranking response falls back to the first five available chats in hybrid order.

## Deployment and safeguards

The [Vercel demo](https://order-desk-rag.vercel.app/) runs against PostgreSQL on Aiven. A [SQL parser](tools/sql.py) checks tables, columns and operations against an allowlist before execution in a read-only transaction with a five-second statement timeout.

[Conversational memory](web_entry.py) uses expiring, session-bound references to reopen evidence. The server checks access, dates and the approved data version. [Passage hashes](retrieval/snapshot.py) verify reviewed text, and the web API redacts sensitive fields and hides internal message IDs.

The public demo relies on provider limits and handles temporary failures with model fallback. [Backend tests](tools/test_web_demo.py) cover forged references, scope changes and quota failures. [Browser tests](web/tests/demo.spec.ts) exercise the interface with mocked API responses.

[Run the local UI](docs/operations.md#local-preview) · [Python demo and offline tests](docs/operations.md#offline-demo-and-tests) · [Live API setup](docs/operations.md#local-question-api) · [Deployment guide](docs/operations.md#release-to-vercel-hobby)
