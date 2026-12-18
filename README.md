# Pharmacy order desk assistant

Which medicines do customers ask for but struggle to buy? A pharmacy buyer can use this project to compare recorded sales with evidence from WhatsApp conversations in English, Hinglish and Tenglish. A sale shows what moved. A conversation can reveal a request the pharmacy couldn't fill.

The August snapshot covers **28,462 sales and return lines, 743 conversations and 4,688 messages**. On 15 buyer questions, Gemini reranking raised **Recall@5 from 48.7% to 68.9%** with the same conversational English queries. All 15 questions had at least one relevant chat in the first five results. [See the retrieval benchmark and limitations](#retrieval-benchmark).

## What works

- Repeatable ingestion and validation of POS lines, products, conversations and medicine mentions in PostgreSQL.
- Strategy C searches the original question and four English variants with dense vectors and BM25. Gemini 3.1 Flash-Lite reranks up to 50 reviewed conversations before the assistant selects examples.
- Source-linked citations, authorization and date filtering, and offline synthetic tests.
- Two Python tools run constrained SQL over recorded sales and published request outcomes and retrieve cited WhatsApp examples. The [local API](docs/operations.md#local-question-api) uses Gemini to select tools and answer from their results.

## Portfolio demo

The public portfolio demo includes six reviewed walkthroughs from the August 2026 snapshot. [Open the hosted demo](https://order-desk-rag.vercel.app/)

The local web demo includes six synthetic walkthroughs, clickable citations, a workflow diagram and the historical evaluation results. Saved walkthroughs and the diagram work with the live API offline.

![Local portfolio demo with a synthetic walkthrough expanded](docs/portfolio-preview.png)

```powershell
cd web
npm ci
npm run dev -- --host 127.0.0.1
```

Open the loopback address printed by Vite. Authorized live use adds bounded follow-ups and turn-specific evidence through the same SQL and search tools. Hosted release is pending approval of the public walkthroughs and live processing. [Setup and release checks](docs/operations.md#portfolio-demo)

## Example

A buyer asks, “Why did customers object to delivery charges?” Search can surface a conversation like this synthetic example.

> Customer: The courier fee is too high. I will cancel this sample order.
>
> Store: Understood.

The passage supports an example of a fee objection. For a structured question such as “How many medicine requests ended out of stock?”, the assistant uses published request outcomes in SQL.

Run the synthetic demo and offline tests from the project root with Python 3.11 in a virtual environment.

```powershell
python -m pip install -r tools/web-requirements.txt
python -m retrieval.demo
python -m unittest discover -s retrieval
python -m unittest discover -s tools -t .
python -m unittest evaluation.test_benchmark evaluation.test_ragas_eval
```

The [demo](retrieval/demo.py) shows how a strength match promotes the correct product and how a phrase without an SKU remains searchable. It uses synthetic passages and simulated database rankings with the actual ranking code. It requires no credentials or private data.

For a published Aiven snapshot, install `retrieval/live-requirements.txt` as well and provide an approved `.env` with `RAG_RETRIEVAL_DATABASE_URL`, `RAG_ANALYTICS_DATABASE_URL` and the server CA in `ca.pem`. The [operations guide](docs/operations.md#live-retrieval) covers read-only setup and cached query vectors. Private ingestion and ERP build tools are excluded from this checkout.

Use the [roadmap](plan/roadmap.md) as the starting point for work and the single source of progress. Consult the architecture for design decisions.

## Architecture

```mermaid
flowchart TD
  A[POS and prepared conversations] --> B[Validated ingestion and review]
  B --> C[(Aiven PostgreSQL and pgvector)]
  B --> D[Reviewed passage embeddings]
  D --> C
  B --> E[BM25 index]
  C --> F[Exact cosine search]
  Q[Buyer question and four English variants] --> E
  Q --> F
  E --> G[Per-query RRF, episode deduplication and query fusion]
  F --> G
  C --> J[SQL lookup by SKU or raw phrase]
  J --> K[Promote matching episodes]
  G --> K
  K --> R[Flash-Lite reranks up to 50 chats]
  R --> H[Adaptive number of examples and source citations]
  H --> I[Gemini and FastAPI]
  C --> L[Restricted SQL analytics]
  L -->|Selected chats| E
  L -->|Selected chats| F
  L -->|Product names| J
  L --> I
```

The [architecture](plan/architecture.md) describes the two tools, evidence checks and request limits.

## Assistant evaluation

In the [earlier 30-question synthetic baseline](evaluation/README.md#synthetic-v3-results), all five sales checks passed. Nine of 20 chat questions produced cited answers, with 84.1% mean Ragas faithfulness on those nine. Evaluation of the revised routing is tracked in the [roadmap](plan/roadmap.md#phase-3-evaluate-the-revised-assistant).

## Retrieval benchmark

The separate [live workflow evaluation](evaluation/README.md#active-live-ragas-evaluation) covers 13 questions. The baseline followed seven intended routes and fully answered five. After a full replay and six targeted rechecks, all 13 routes matched, with nine full and four partial answers in model review. The six conversation questions overlap retrieval tuning.

### August buyer questions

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

### Earlier fixed-probe benchmark

Five methods were compared using fixed text probes. Scores are macro averages over 26 positive queries out of 48. The 22 zero-positive queries are excluded from these averages.

| Method | Precision@5 | Recall@20 | Recall@50 |
| --- | ---: | ---: | ---: |
| Semantic | 34.6% | 37.0% | 57.5% |
| BM25 | 46.2% | 56.9% | 73.9% |
| Hybrid RRF | 49.2% | 57.7% | 75.0% |
| Semantic + SQL lookup | 52.3% | 51.3% | 68.4% |
| **Hybrid + SQL lookup** | **61.5%** | **67.2%** | **80.5%** |

Hybrid with SQL lookup led on these measures. SQL lookup can promote matching medicine evidence, while BM25 remains a strong inexpensive baseline. The labels use fixed patterns and speaker direction, so paraphrases can be missed and incidental mentions included. Lexical overlap can favor BM25. Independent human review is needed.

The 12 SKU probes are a separate diagnostic. Their labels share annotations with SQL lookup, making that comparison circular. See the [benchmark notes](evaluation/README.md) for group results, timing and limitations.

## Stack and project map

| Area | Implementation |
| --- | --- |
| Data | Python, PostgreSQL, Aiven, pgvector |
| Retrieval | Gemini Embedding 2 for approved reviewed passages, BM25, RRF, SQL medicine lookup |
| Application | FastAPI, Gemini 3.1 Flash-Lite routing, Gemini 3.5 Flash-Lite SQL and answers, up to two sequential tool calls |
| Validation | Synthetic unittest suites, import reconciliation, source and build checks |

- Private ingestion and ERP tools — validation, import, redaction and embedding builds, excluded from the shared checkout
- [retrieval/](retrieval/) — read-only search and evidence lookup
- [api.py](api.py) — synchronous `POST /ask` and bounded tool selection
- [tools/](tools/) — [live PostgreSQL analytics and conversation tools](docs/operations.md#tool-calls)
- [evaluation/](evaluation/) — benchmark and scoring
- [plan/](plan/) — design and migration plans
- [Operations guide](docs/operations.md) — local setup, restricted data handling, database checks and Python usage

## Boundaries

Private source files and credentials are excluded from shared examples. Reviewed passages require explicit privacy approval for external embedding. The project covers one observed month. Published outcomes describe the last supported state for each request and product. An out-of-stock outcome reflects a reported shortage in the conversation. The assistant cannot infer current stock or attribute POS sales to WhatsApp from those outcomes.

The dispatcher uses `execute_sql` for structured totals and rankings and `retrieve_conversations` for cited examples and qualitative context. The API permits up to two attempted calls per question, one per round, and stops duplicate calls. A ranking can use SQL first and follow with targeted retrieval for examples. The assistant reports when the published data cannot support a metric. See the [roadmap](plan/roadmap.md) for evaluation and rollout progress.
