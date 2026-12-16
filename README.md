# Pharmacy order desk assistant

Which medicines do customers ask for but struggle to buy? A pharmacy buyer can use this project to compare recorded sales with evidence from WhatsApp conversations in English, Hinglish and Tenglish. A sale shows what moved. A conversation can reveal a request the pharmacy couldn't fill.

The August snapshot covers **28,462 sales and return lines, 743 conversations and 4,688 messages**. Adding SQL medicine lookup to hybrid search raised **Precision@5 from 49.2% to 61.5%** on 26 queries with positive rule-based labels. The gains came from questions about specific strengths. [See the benchmark and limitations](#retrieval-benchmark).

## What works

- Repeatable ingestion and validation of POS lines, products, conversations and medicine mentions in PostgreSQL.
- Read-only exploratory search over reviewed passages using dense vectors, BM25 and reciprocal rank fusion (RRF), with optional medicine evidence lookup.
- Source-linked citations, authorization and date filtering, and offline synthetic tests.
- A question-answering HTTP application and exhaustive text analytics are **planned**. The current implementation is a Python retrieval layer. See the [roadmap](plan/roadmap.md).

## Example

A buyer asks, “Why did customers object to delivery charges?” Search can surface a conversation like this synthetic example.

> Customer: The courier fee is too high. I will cancel this sample order.
>
> Store: Understood.

The passage supports an example of a fee objection. Retrieval-first answers describe findings among reviewed candidates, including when the question asks for a ranking. They cannot estimate corpus frequency.

Run the synthetic demo and offline tests from the project root with Python 3.11 in a virtual environment.

```powershell
python -m pip install -r retrieval/requirements.txt
python -m retrieval.demo
python -m unittest discover -s retrieval
python -m unittest evaluation.test_benchmark evaluation.test_ragas_eval
```

The [demo](retrieval/demo.py) shows how a strength match promotes the correct product and how a phrase without an SKU remains searchable. It uses synthetic passages and simulated database rankings with the actual ranking code. It requires no credentials or private data.

For a published Aiven snapshot, install `retrieval/live-requirements.txt` as well and provide an approved `.env` with `DATABASE_URL` and the server CA in `ca.pem`. The [operations guide](docs/operations.md#live-retrieval) covers read-only setup and cached query vectors. Private ingestion and ERP build tools are excluded from this checkout.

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
  E --> G[RRF and episode deduplication]
  F --> G
  C --> J[SQL lookup by SKU or raw phrase]
  J --> K[Promote matching episodes]
  G --> K
  K --> H[Ranked examples and source citations]
  H -.-> I[Planned question answering API]
```

Solid paths represent implemented components. The dashed path represents planned application integration. The [design plan](plan/architecture.md) describes the intended analytics and API boundaries.

## Retrieval benchmark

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
| Validation | Synthetic unittest suites, import reconciliation, source and build checks |

- Private ingestion and ERP tools — validation, import, redaction and embedding builds, excluded from the shared checkout
- [retrieval/](retrieval/) — read-only search and evidence lookup
- [evaluation/](evaluation/) — benchmark and scoring
- [plan/](plan/) — design and migration plans
- [Operations guide](docs/operations.md) — local setup, restricted data handling, database checks and Python usage

## Boundaries

Private source files and credentials are excluded from shared examples. Reviewed passages require explicit privacy approval for external embedding. Search results support exploration and citations. They cannot establish stockouts, sales attribution or population counts. The planned assistant will rank text findings within reviewed candidates by default. Only an explicit request to review every eligible conversation will trigger exhaustive analysis. Recorded sales rankings will use SQL directly. Amounts in the approved snapshot use scaled units. The project covers one observed month.

The planned application tools are `run_sql_analytics`, `hybrid_search_conversations` and `analyze_conversations`.
