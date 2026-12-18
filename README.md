# Pharmacy Intelligence RAG Assistant

[![Open the live demo](https://img.shields.io/badge/Open_live_demo-00796B?style=for-the-badge&logo=vercel&logoColor=white)](https://order-desk-rag.vercel.app/)  [Explore six saved examples](https://order-desk-rag.vercel.app/#examples) · [How it works](#architecture) · [Results](#assistant-evaluation)

**What were customers asking for in conversations we never replied to?**

In the [saved walkthrough](https://order-desk-rag.vercel.app/#examples), read-only SQL finds **233 conversations** with no pharmacy reply. Hybrid RAG selects **40 of those chats** for review. A buyer can open the cited messages to see requests for eye drops and questions about delivery. The examples illustrate individual needs without estimating how common they were.

The assistant combines **28,462 sales and return lines** with **4,688 WhatsApp messages across 743 conversations** in English, Hinglish and Tenglish. The August 2026 snapshot supports questions about demand and reported shortages. It cannot establish current stock or attribute a sale to a chat.

## Assistant evaluation

**Reranking raised Recall@5 from 48.7% to 68.9%** on 15 buyer questions. Every question had at least one relevant conversation in the first five results.

A separate **13-question end-to-end evaluation** tested when to query sales, search chats, combine both, ask for clarification or explain a data gap.

| Final single-turn run | Result |
|---|---|
| Correct workflow | 12 of 13 |
| Answer quality, model-reviewed | 8 complete, 5 partial, 0 failed |
| RAGAS faithfulness | 98.77% across 9 cited answers |
| Retrieval precision / recall | 88.41% / 76.69% across 6 questions at adaptive depth |
| Median response time | 4.12 seconds locally, excluding quota waits |

**Why five partial answers?** Faithfulness measures whether evidence supports the claims made. A response can cite a valid discount negotiation and still miss other ways customers asked for a better price. All six conversation questions overlapped retrieval tuning. [Evaluation method and limitations](evaluation/README.md#active-live-ragas-evaluation)

## Architecture

The [React and TypeScript interface](web/) sends the question and up to three recent exchanges to [FastAPI](api.py). Gemini chooses a route. Each request can use at most two tools, one at a time.

```mermaid
flowchart TD
    Q[Question and recent turns] --> R[Gemini router]
    R -->|Ambiguous or unsupported| C[Clarify or explain the gap]
    R -->|Structured or mixed question| S[Validated read-only SQL]
    R -->|Conversation search| X[Original question + four English variants]
    S -->|SQL only| A[Generate answer]
    S -->|Mixed| F[Apply chat filter or use product names]
    F --> X
    X --> B[BM25 keyword search]
    X --> D[pgvector similarity search]
    B --> M[Reciprocal rank fusion]
    D --> M
    M --> K[Flash-Lite reranks up to 50 chats and selects how many to read]
    R -->|Verified follow-up| O[Reopen cited example]
    K --> E[Selected dialogue and any SQL evidence]
    O --> E
    E --> A
    A --> V[Check citations and display sources]
```

[Inspect the interactive workflow](https://order-desk-rag.vercel.app/#architecture) · [SQL safeguards](tools/sql.py) · [Retrieval code](retrieval/search.py) · [Routing and reranking](tools/gemini.py)

## Retrieval benchmark

With the same queries and candidates, reranking moved more relevant conversations into the first five results.

| Strategy | Precision@5 | Recall@5 | Hit@5 | MRR@10 | nDCG@5 |
|---|---:|---:|---:|---:|---:|
| BM25 + dense search with rank fusion | 33.3% | 48.7% | 86.7% | 0.796 | 0.640 |
| **With Gemini reranking** | **46.7%** | **68.9%** | **100%** | **0.922** | **0.851** |

Ten questions used search alone and five used fixed SQL filters. These fixed-cutoff results use model-reviewed labels and informed strategy selection. Independent human validation is pending. [Compare all four strategies](evaluation/README.md#august-buyer-questions)

## Run locally

The [hosted demo](https://order-desk-rag.vercel.app/) includes saved walkthroughs that work when live questions are unavailable. The local interface uses synthetic examples and needs no credentials.

```sh
cd web
npm ci
npm run dev -- --host 127.0.0.1
```

[Python demo and tests](docs/operations.md#offline-demo-and-tests) · [Live API setup](docs/operations.md#local-question-api) · [Deployment](docs/operations.md#portfolio-demo)
