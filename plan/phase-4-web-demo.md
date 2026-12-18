# Phase 4 handoff · Launch the pharmacy assistant

## Start here

Give GPT‑6.2 Sol this instruction at the repository root, at medium effort.

> Read AGENTS.md, plan/roadmap.md, plan/phase-4-web-demo.md and the relevant sections of plan/architecture.md and docs/operations.md. Implement Phase 4 in the order below. Start by inspecting the working tree. Preserve existing work, private data boundaries, evaluation baselines and caches. Build and test locally with synthetic inputs first. Verify each milestone before updating the roadmap. Keep going through all independent work if hosting or publication approval is missing. Never publish private material or incur charges. Finish with the verified results, any remaining blockers and the demo URL only if verified.

The [roadmap](roadmap.md) owns progress. This document specifies the implementation. The [architecture](architecture.md) and [operations guide](../docs/operations.md) describe the current backend. Check current platform documentation through Context7 per AGENTS.md. Keep the implementation small and avoid unrelated refactors.

**Goal.** A recruiter should understand the business problem in 30 seconds, inspect a complete answer and its sources without spending API quota, and explore the engineering in two minutes. Authorized visitors can run live questions and follow-ups. Target ₹0 per month, with no automatic paid fallback.

## 4.1 · Build the question-first experience

Use React and TypeScript in a small Vite app under `web/`. Use Tailwind and only the shadcn/ui components needed. There is no existing frontend scaffold. Commit a lockfile. Ignore dependencies, build output, local hosting files and secrets. Keep the existing Python API. Use one origin for the deployed UI and API where possible.

Design for a clean, editorial appearance with warm white surfaces, dark readable text, restrained teal accents, clear spacing and subtle motion. Avoid a grid of category buttons, a wall of technology badges or a generic chatbot splash screen.

1. Header with project name, How it works, Evaluation, verified repository link and New Chat.
2. Lead with **Pharmacy Intelligence Assistant** and a short promise such as “Explore pharmacy sales and multilingual customer conversations with hybrid RAG.” Explain that keyword and vector search find conversations and SQL verifies recorded figures. Show the August 2026 snapshot size once near the introduction. The [README](../README.md) records 743 conversations, 4,688 messages and 28,462 sales and return lines. Never imply all chats match a search.
3. Put a labelled live composer above the examples. Keep it accessible while scrolling without obscuring content or the mobile keyboard. Show availability and the disclaimer beside it. Enter submits, Shift+Enter adds a line. Prevent duplicate submissions. Show honest pending states and elapsed time without inventing backend progress.
4. Display **Explore example conversations** with the visible guide “Click a question to expand the saved conversation and inspect its evidence. No API usage required.” Use full-width accordion rows with prominent question text, a small secondary capability label and a chevron. The question itself is the accessible toggle. Wrap long questions and move labels below on narrow screens.
5. Follow with the interactive architecture diagram, benchmark results and data limitations. Keep these accessible during a live chat. Provide keyboard navigation, visible focus, screen reader status messages, sufficient contrast, reduced motion and mobile layouts.

### Six saved walkthroughs, in this order

| Question shown to the recruiter | Secondary label | What the walkthrough should show |
|---|---|---|
| How well did Rejunet tablets sell, and did customers have to wait for them? | SQL + hybrid RAG | Separate product variants, sales units, requested quantity and the wait. Avoid claiming pickup. |
| What were customers asking for in conversations we never replied to? | Filtered hybrid RAG | SQL defines the group before retrieval. Distinguish the group count from the reviewed sample. |
| Have customers mentioned buying elsewhere because we took too long to respond? | Conversation search | A cited customer statement, without estimating lost revenue. |
| How do customers negotiate prices or ask for discounts? | Multilingual retrieval | Show different negotiation approaches and distinguish requests from offers. |
| What are our best-selling medicines? | Clarification | Show the assistant asking for a measure and list size. Include a verified second turn if available. |
| Which three products brought in the most revenue in August after returns, and how much did each bring in? | Sales analytics | A readable ranked list with INR values, dates and the source of the calculation. |

Each expansion shows a **Saved example** label, full exchange, inline citations, a redacted evidence drawer, actual tool sequence, measured timing and evidence counts where available. Show approved aggregate SQL results when applicable. Label missing measurements honestly. Include **Run live** and a link to the highlighted diagram path. A live run sends the question through the normal API, starts an independent example thread and keeps the saved answer intact. Do not silently discard an existing conversation. Enable follow-ups on the live exchange. Expanding examples, reading citations and exploring the diagram must work without a model call, API connection or database.

**Publication boundary.** Prepare saved content separately from production prompts, indexes and evaluation files. Shared fixtures and commits must be synthetic. Build the component with clearly labelled illustrative fixtures for development. For release, use only separately reviewed, explicitly publication-approved redacted walkthroughs, packaged outside the shared source tree. Review every quote, figure, alias, screenshot and metadata field. Anything bundled in a public page is public. Never ship a private checkpoint, raw SQL, hidden corpus, reference answer file or internal ID. Never represent invented or edited output as an unmodified live result. If release content is unavailable, keep that milestone open and continue the rest locally.

**Verify** at phone and desktop widths, with keyboard only and with the API offline. All six examples must expand without requests to the backend. Test citation focus, closing the drawer and returning to the originating reference.

## 4.2 · Wire the live answer and evidence view

Start with [api.py](../api.py). Preserve synchronous `POST /ask`, the existing question and optional date fields, and the response fields `answer`, `citations`, `scope`, `limitations` and `tools`. Use a typed frontend client. Render plain text safely, preserving paragraphs, numbered rankings, units, currency and uncertainty. Never render model HTML. Map each numbered reference to that turn's returned quote. Make repeated references work. Show a safe explanation for a missing reference.

The API currently returns message identifiers and no displayable SQL table. Keep original IDs on the server. Adapt the web response at the public boundary while preserving internal evaluation references. For [SQL] use a safe summary of the actual verified scope, metric, units and allowlisted aggregate rows when available. Omit raw query text and unapproved columns. Never infer a table by parsing generated prose. A collapsed “How this answer was produced” section should show observed tool calls and measured time. Distinguish actual from attempted steps, especially when reranking falls back. No prompts, chain of thought, keys, technical traces or search pool totals.

**Verify** with mocked SQL, search, combined, clarification, unsupported, empty, truncated, invalid-citation and error responses. Confirm the initial page sends no live query automatically.

## 4.3 · Add bounded conversational memory

- Keep the last three completed live question/answer pairs, including clarifications and turn-local citation references, in React memory. No browser persistence. Drop the oldest after the fourth pair. New Chat and reload clear context. Ignore late responses after reset. Keep failed turns, drafts and saved walkthroughs out of history.
- Extend the strict request model with optional bounded history, default empty. Define and document limits on turns, text length, total bytes and references. Reject malformed, oversized or sensitive input before external calls. Do not accept role instructions, scope, unrestricted IDs, SQL or tool arguments from history. Treat prior answers as untrusted context.
- Extend the **existing** structured call in [Gemini._plan](../tools/gemini.py) to distinguish standalone, follow-up and ambiguous references. Preserve the current five business routes and clarification check. Use the exact original text for standalone requests. Resolve follow-ups into a self-contained question. Preserve explicit changes to product, date and metric within host scope. Ask a short clarification when multiple referents fit. Avoid question-specific rules or extra model calls.
- Use one validated effective question consistently for SQL, medicine extraction, expansion, retrieval, reranking and synthesis. In particular, `api.answer` currently overwrites the search query with the original text and `Gemini.turn` rereads the first history entry. Address both without trusting a model-supplied arbitrary search query. Never send prior answers as factual evidence. Recompute facts from the approved build.
- For references like “the second example”, preserve the displayed example order separately from message numbers. Use opaque, expiring, session-bound references verified by the backend. Revalidate build, access, dates and selected scope before resolving prior citations. [Conversation retrieval](../tools/conversations.py) checks a fresh per-question examples set. Restore only server-verified eligible references. Reject forged, stale or cross-session references without widening search. Keep the two-attempt tool cap, one call per round, and duplicate rejection.

**Verify** a chat-to-sales follow-up, a ranking clarification answered with a metric and size, the second displayed example, a changed product/date, a genuinely ambiguous pronoun, and an unrelated question. Test history eviction, reset during a pending request, expiry, tampering, malicious text and no increase in model rounds. Preserve existing single-turn behavior. Use independent synthetic cases.

## 4.4 · Free-tier reliability and access

The current [quota guard](../tools/quota.py) uses a local file. Hosted instances need shared atomic reservations. Prefer a small separate quota table on the existing database with a dedicated least-privilege credential. Never grant writes to the analytics or retrieval roles. Document the row grain, expiration, concurrent reservation behavior, migration and rollback. Keep the local guard for development. Fail closed for live calls when the hosted guard is unavailable. Keep the public examples accessible.

Start with configurable limits of 10 questions per visitor per day, 3 per minute, one in flight and 100 globally per day. These are demo ceilings, not guaranteed capacity. Preserve stricter provider, embedding, token, cooldown, tool and time budgets. Count failed provider attempts. Use an authenticated visitor or server-issued session, enforce limits server-side and store no question text in counters. Do not rotate keys to circumvent quotas.

Keep the current disclaimer visible near the composer, with a longer explanation under data coverage. Suggested wording follows.

> This demo covers a limited August 2026 snapshot of pharmacy sales and redacted chats. Answers may be incomplete. Free API limits can temporarily pause live questions. Please avoid personal or medical details.

Extend the current generic quota/error responses with safe machine-readable reasons. Preserve the question and prior conversation. Provide a direct link to saved examples in every unavailable state.

| Condition | User experience |
|---|---|
| Confirmed short-term limit | “This demo uses a free AI plan and has reached its temporary usage limit. Try again shortly or explore a saved example.” Show a countdown only with reliable retry information. |
| Confirmed daily budget exhausted | “Today's free demo allowance has been used. Saved conversations and their evidence are still available.” Show the reset time only when known. |
| Unknown provider limit | Explain free-tier limits without guessing the reset or billing status. No automatic resubmission. |
| Timeout, database outage or provider error | Explain that live answers are temporarily unavailable. Offer manual retry. Do not mislabel an outage as a quota issue. |
| Invalid input, denied access, incomplete evidence | Give a specific safe next action. Never expose internal diagnostics or private data. |

**Verify** concurrent requests across instances, release after timeout, daily reset, 429 with and without retry metadata, 503, invalid dates, offline mode and an unauthorized direct API request. Test with doubles rather than consuming the real allowance.

## 4.5 · Explain the engineering

Implement an accessible interactive diagram with selectable nodes, short plain-language explanations and a vertical mobile view. Use this flow as the specification. Highlight the path for the chosen example, with text as well as colour. Show conditional paths accurately. A mixed question can use product names from SQL or restrict eligible chats for **both** ranking methods. A sales-only lookup skips retrieval.

```mermaid
flowchart TD
  Q[Question and optional recent turns] --> R[Gemini router and reference resolution]
  R -->|Ambiguous| C[Ask for clarification]
  R -->|Unsupported| U[Explain the data gap]
  R -->|SQL or mixed| S[Validated read-only SQL]
  R -->|Search| E[Original query and four English variants from router]
  S -->|SQL only| A[Generate grounded answer]
  S -->|Mixed| F[Use verified product terms or chat filter]
  F --> E
  E --> B[BM25 keyword search]
  E --> D[Dense vector search]
  B --> M[Hybrid ranking and reciprocal rank fusion]
  D --> M
  M --> K[Flash-Lite reranks up to 50 chats and selects depth]
  K --> T[Selected dialogue and any SQL evidence]
  T --> A
  A --> V[Check citations and render answer]
```

Explain that expansion happens in the routing call, even when SQL executes first. Preserve Strategy C and its existing fallback. Explain when verified follow-ups reopen a specific example directly. The diagram must never imply that every answer used every step.

### Evaluation section

Use two distinct panels with methodology and limitations. Treat these as historical measurements of the single-turn backend. Do not present them as measurements of hosted latency or conversational memory.

| Evaluation | Figures to display | Context |
|---|---|---|
| [August application evaluation](roadmap.md#phase-3-evaluate-the-revised-assistant) | 12/13 routes matched. RAGAS faithfulness 98.77% on 9 cited answers. Retrieval precision 88.41% and recall 76.69% across 6 retrieval-bearing questions. Median 4.12 s excluding quota waits. | 13 questions in the final Phase 3 run. Adaptive depth. Model review found 8 passes and 5 partials. Faithfulness measures support in supplied evidence, not overall correctness. |
| [Retrieval benchmark](../README.md#retrieval-benchmark) | Strategy C Recall@5 increased from 48.7% to 68.9% after reranking. Precision@5 was 46.7%, Hit@5 100%, MRR@10 0.922 and nDCG@5 0.851. | 15 questions, ten search and five with fixed SQL filters. Fixed cutoffs, model-reviewed labels, same set used for strategy selection. Independent human validation is pending. |

**Verify** the displayed values and denominators against the linked sources. Check all five routes, keyboard operation, diagram labels at narrow widths and that saved paths match observed execution.

## 4.6 · Deployment and verification

Target a personal portfolio deployment on Vercel Hobby using the React build, Python FastAPI function, existing Aiven PostgreSQL with pgvector and Gemini free quotas. Treat zero cost as a constraint. Verify plan eligibility, current usage, database storage, region, TLS, function size, memory, cold starts, connections and end-to-end timeout headroom against the current 60-second model deadline. Verify actual cost and availability before publishing. No paid upgrades or paid fallback. Check [hosting limits](https://vercel.com/docs/plans/hobby), [Python hosting](https://vercel.com/docs/frameworks/backend/fastapi), [database limits](https://aiven.io/docs/products/postgresql/concepts/pg-free-tier), [provider quotas](https://ai.google.dev/gemini-api/docs/rate-limits) and [data terms](https://ai.google.dev/gemini-api/terms) again at release.

1. Build from a minimal allowlist. Keep `data/`, private directories, local credentials, certificates, tests and evaluation artifacts out of deployment bundles. Provide secrets and trusted CA material server-side. Inspect the final client bundle, source maps, logs and network responses. Avoid request-body logging.
2. Separate public portfolio content from authorized live access. The current authorization covers local Gemini use of the reviewed August build. Obtain explicit approval for hosted processing and publication of reviewed content before exposing either. Confirm service terms, data suitability and visitor eligibility. Keep live access off until approved. Never treat redaction alone as publication consent.
3. Enforce access on the server, including direct API calls. Preserve approved build and date checks, least-privilege credentials, TLS, input screening and safe errors. Check origins, session protection, cross-user isolation and disabled caching of private responses. Provide a switch to disable live service while keeping approved saved content available.
4. Smoke-test an authorized deployment with SQL, conversation search, mixed evidence, clarification, unsupported questions, a follow-up, inaccessible references and denied access. Verify that the target processes a real query without local files or a developer machine. If deployment is blocked, report the exact blocker and still deliver the tested local build and deployment instructions.

### Repeatable checks

Run from the repository root on Windows. Use the equivalent interpreter paths on other systems. The last command runs the optional RAGAS tests in the separate evaluation environment. Report skips and failures. Do not start a paid or live benchmark just to verify UI work.

```powershell
.venv/Scripts/python.exe -B -m unittest discover -s tools
.venv/Scripts/python.exe -B -m unittest discover -s retrieval
.venv/Scripts/python.exe -B -m unittest discover -s evaluation -t .
data/local/ragas-env/Scripts/python.exe -B -W ignore -m unittest evaluation.test_ragas_eval
```

Provide frontend scripts for lint, type checking, noninteractive tests and production build. Verify a clean install using the lockfile. Add browser coverage for the main journeys and inspect desktop and mobile screenshots. Keep synthetic tests independent of credentials, network and private directories.

## 4.7 · Final handoff

Update the README with a verified URL when available, a publication-safe screenshot, architecture overview, honest benchmark summaries, setup and limitations. Document environment variable names without values, quota storage, recovery, rollback and how to disable live access in the operations guide. Update architecture decisions and mark only verified roadmap items complete. Summarize changed files, test results, deployment status, costs, outstanding approvals and any limitations. Leave the deferred evaluation work separate.
