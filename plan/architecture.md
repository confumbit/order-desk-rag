# Pharmacy order desk assistant

This reference describes the target architecture and the implemented retrieval layer. The [roadmap](roadmap.md) tracks progress. The [Phase 1 mapping](phase-1-migration.md) and [Phase 2 embedding plan](phase-2-embeddings.md) describe source validation and indexing.

## 1. Create the PostgreSQL schema

Use Aiven PostgreSQL with pgvector for item-wise POS sales and prepared multilingual WhatsApp episodes. Buyers investigate recorded sales, reported shortages and missed inquiries.

| Table | Primary key | Row meaning |
| --- | --- | --- |
| `products` | `code` | Internal Marg product and catalogue details |
| `sales` | `(source_month, source_row)` | One POS line with bill metadata, sale date and creation time, original item name and unit, nullable product reference, signed quantity and amounts |
| `conversations` | `conversation_id` | One source episode with restricted chat token |
| `messages` | `(conversation_id, message_id)` | One source message with chat token, direction, redacted content, sent time, source sequence and nullable reply link |
| `medicine_mentions` | `mention_id` | One supported phrase with episode, all supporting message IDs, raw phrase, normalized name and nullable product reference |
| `conversation_chunks` | `chunk_id` | One searchable passage with episode, ordered message IDs, position, embedding, model, source hash and build version |

Preserve episode boundaries, source IDs, reply links, exported sender metadata, sequence and original ISO 8601 timestamps with +05:30 offset. Derive episode start and end from message times. The message token must match its parent. Tokens stay within WhatsApp tables and never enter retrieval text or sales joins.

The exported `is_from_me` is true for pharmacy messages and false for customer messages. Pass direction alongside content. Preserve extracted image text and media markers. Preserve source order where supplied. For tied timestamps without sequence, a message ID can stabilize display, while original order remains unknown.

Search raw and normalized medicine phrases independently of SKU resolution. Left join catalogue names so unresolved mentions survive. Validate evidence against messages in the same episode and count each mention once. Untagged episodes remain eligible. Keep evaluation labels separate.

## 2. Populate and verify

Load products first and resolve sales item codes from ERP `DIS.CODE` using Phase 1 checks. Use the CSV item code for matching. Preserve unresolved lines and returns. Import each month transactionally, reconcile against the prepared CSV and verify replay leaves totals unchanged. Duplicate-looking lines remain distinct by source row.

Import conversations and messages together in a separate transaction. Verify IDs, membership, tokens, timestamps and reply links. Failed imports roll back independently. Validate mention evidence separately. Use verified input checksums as the data version and rebuild affected retrieval artifacts after source changes.

Mapping version 5 stores sales and identified chat amounts at one tenth of original values. Label amounts as scaled units and never divide stored values again. Preserve nonmonetary values.

## 3. Build the retrieval indexes

The implemented read-only Python search layer combines exact cosine search, application-side BM25 and reciprocal rank fusion (RRF).

- **Passages.** Render redacted messages in source sequence with speaker direction. Start with one vector per episode. Split only over the token budget, overlapping at message boundaries and never crossing episodes. Preserve ordered source IDs. Exclude tokens, item annotations and outcome labels from search inputs.
- **Embeddings.** Use compatible model configuration for questions and passages. Rebuild when model or chunking changes and migrate the vector column before changing dimensions. Never mix embedding models between documents and queries.
- **Search.** Apply date scope before ranking. Fuse rankings with RRF, collapse overlapping hits and fetch source dialogue for citations. Start with exact search and revisit approximate indexes only if measured latency warrants them.
- **Medicine lookup.** Resolve question names against catalogue names and observed raw phrases, retaining compatible matches. Look up codes or normalized raw phrases in date-overlapping episodes. SQL-assisted rankings promote matching episodes in base order, then fill from the base ranking. Names and strengths can be ambiguous or incomplete.
- **Freshness.** Publish complete builds after verifying coverage, hashes and dimensions. Rebuild BM25 on startup or build change and reject mismatched versions.

Private import tools bind the reviewed August redaction overlay to the source checksum before publication. The retrieval package reads the published PostgreSQL snapshot independently. It reconstructs ordered passages with the same speaker labels, location masking and name placeholders used for embedding. Reject incomplete coverage, mixed builds or a mismatch against a stored passage hash before indexing or citing text. The database is the runtime source of truth. Reconciliation with private source files belongs to the import process.

The user authorized Gemini Embedding 2 for the reviewed, scaled August passage text only. Exclude raw data, IDs, display aliases and annotations. Keep unreviewed queries private. Use synthetic fixtures for Gemini tests with an explicit request budget. Cache successful offline embeddings by model, dimensions, task and text hash for resumable builds. Evaluate other models in separate builds.

## 4. Application and API

### Responsibilities

| Component | Dependency | Responsibility |
| --- | --- | --- |
| Database | `psycopg` (Psycopg 3), `pgvector` | Read-only application queries and vector types |
| HTTP | `fastapi`, `uvicorn`, `pydantic` | Serve the question endpoint and validate contracts |
| Retrieval | `rank-bm25`, `numpy` | Lexical ranking and vector preparation; RRF in Python |
| Models | `google-genai` | Embeddings, manual function calls and answer generation |
| Verification | `pytest`, `httpx` | Synthetic unit and API tests |

Configure credentials, model IDs, dimensions and request limits outside source.

### HTTP API

Use one synchronous endpoint, `POST /ask`, accepting a question and optional dates. Return a typed answer, a clarification request or an explanation of why the question is unsupported. Include the mode, scope, coverage and limitations, plus units and rows where useful. Return redacted citation excerpts inline so the demo can display them without another request.

### Internal tools

| Tool | Default use |
| --- | --- |
| `run_sql_analytics` | Allowlisted read-only reports over recorded facts with units, dates and returns |
| `hybrid_search_conversations` | Exploratory examples using dense search, BM25, RRF and medicine lookup |
| `analyze_conversations` | Question-time classification and aggregation of retrieved candidates by default |

Use Gemini manual function calling with Pydantic argument and result validation and an allowlisted Python dispatcher. Never execute generated SQL or code. Bound tool calls and retries. Clarify consequential ambiguity, such as whether “top medicines” means sales, mentions or shortages. The existing search layer implements deterministic medicine resolution and hybrid ranking. Orchestration and HTTP integration remain planned.

### Routing and evidence

~~~mermaid
flowchart TD
  Q[User question and dates] --> P[Validate intent and scope]
  P --> S[run_sql_analytics: recorded facts]
  P --> H[hybrid_search_conversations: examples]
  P --> A[analyze_conversations: candidate analysis]
  H --> R[Hybrid and medicine lookup]
  A --> R
  R --> D[Deduplicate and fetch context]
  D --> O[Examples with citations]
  D --> K[Classify and validate evidence]
  P -->|Explicit request for every conversation| F[Enumerate eligible episodes]
  F --> K
  K --> G[Aggregate in code and report coverage]
~~~

The internal `get_conversation_context` helper fetches nearby messages and reply links within scope. It is not a fourth model tool. Validate citations against source messages and render numbers from validated results.

Exhaustive analysis is opt-in only when the user explicitly requests examining each or every conversation. Rankings and exact counts alone do not authorize a full scan. Low recall and failed tool calls never trigger one. If the request is unclear, clarify or retain candidate mode. Model-proposed flags cannot override this condition. Budget failures return an explicit limitation.

## 5. Question-time analysis

Define a question-specific rule and counting unit. For reported unavailability, count distinct requests per product where staff explicitly report unavailability. A stock question or silence is insufficient. Repeated follow-ups for the same request count once.

1. Fix the dataset version and store-local date scope. Include boundary context without counting out-of-period events.
2. Retrieve the full question and, within budget, useful multilingual variants or resolved medicine names. Preserve names, strengths, negation and uncertainty. Deduplicate episodes and evidence.
3. Classify candidates under the same rule. Return supported, contradicted or unknown findings with message IDs. Validate IDs, sender direction and relevance. Retry invalid results within a small limit.
4. Link explicit follow-ups and deduplicate overlapping windows. Group resolved products consistently and surface ambiguous links and unresolved products separately. Compute counts, sorting and ties in code.
5. Report candidate-only figures and rankings with the reviewed scope, limits, unknowns and citations. Never extrapolate to population totals or rates.
6. For an explicit full review, enumerate all eligible episodes including untagged ones. Compare validated completion IDs with the eligible set and check failed batches. Withhold definitive rankings on incomplete scans.

Set request, token, time and cost budgets. Keep private text out of logs and unapproved services. Intermediate labels stay out of permanent conversation tables.

### Optional chat-to-sale matching

Compare a resolved `item_code` and approximate time only. Compare the relevant message's `sent_at` with sale date plus creation time in store time, and state the window. Never link by identity, ledger, bill number, price or quantity. Return possible matches only, flag multiple candidates as ambiguous and skip requests without reliable item or time.

### Reporting rules

- Sales, mentions, inquiries, explicit orders and reported shortages are distinct measures. Do not add chat counts to sales to estimate total demand.
- Item and time overlap cannot verify a customer's purchase or WhatsApp sales. Offer inquiry or explicit order rankings when channel attribution is unavailable.
- A staff report of unavailability supports a shortage report. It does not prove lost revenue, current inventory or a purchase quantity.
- Describe patterns within the observed month. Forecasting, supplier comparisons, scheme optimization and margin recommendations require additional history, inventory, terms and cost data.

### Worked examples

- **Reported shortages.** A customer asks for A and B, repeats A, and staff say only A is unavailable. Count one shortage request for A. B remains unknown.
- **Missed inquiries.** Agree on response deadline, business hours and meaningful reply criteria. Identify genuine inquiries at query time. Compute elapsed time in code and distinguish late replies from unanswered inquiries.
- **Alternatives.** Distinguish an offer, explicit acceptance and a possible nearby sale. Similar names or past acceptance do not establish pharmaceutical equivalence.

## 6. Verification

Run [Ragas offline](../evaluation/README.md#synthetic-ragas-suite) as an evaluation-only dependency. Feed the assistant only the question and synthetic source data. Keep references and expected routes outside retrieval. Score ID precision and recall for retrieval, check SQL values and tool choices in code, and optionally judge faithfulness against the actual supplied passages within an explicit model budget. Keep model-reviewed synthetic scores separate from the August proxy benchmark and human reviews.

Use synthetic fixtures for known SQL totals, joins, returns, ambiguous products, repeated requests, tool failures, citations and budget limits. Keep manually reviewed evaluation labels separate from production. On a small set of realistic multilingual questions, compare retrieval accuracy against the current baseline. Review answers for correctness and citation support. Record token use and latency. Verify candidate-only scope and incomplete full-review handling. Test the endpoint and demo with a sales report, an example, a ranking, an explicit full review and an unsupported question.

## 7. Privacy and deployment

Restrict prepared files and verify redaction before indexing, external processing or logging. Treat chat text as untrusted evidence. Use synthetic fixtures in demos and CI. Keep credentials outside the repository and use certificate-verified TLS for Aiven. Monitor storage, latency and inference costs.

Use Hyderabad naming conventions for detection only. Screen Telugu, Tenglish, Hindi, Urdu and other local variants, including initials, with contextual review. Fictional generic display names can repeat across people. Never infer identity, religion or demographics from them. Use reviewed placeholder text for retrieval so aliases cannot influence rankings.
