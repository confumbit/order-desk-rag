# Pharmacy order desk assistant

Use SQL for recorded sales and validated request outcomes. Use retrieval for explanations, examples and source messages. The [roadmap](roadmap.md) distinguishes the published data from pending tool changes. The [migration](phase-1-migration.md) and [embedding](phase-2-embeddings.md) notes describe the original build.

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

Load products first. Resolve `sales.item_code` through the ERP join `DIS.CODE = PRO.CODE`. The CSV's Item Code is one reconciliation field and can contain a product name. Leave ambiguous references null. Preserve unresolved lines and returns. Import each month transactionally, reconcile against the prepared CSV and verify replay leaves totals unchanged. Duplicate-looking lines remain distinct by source row.

Import conversations and messages together in a separate transaction. Verify IDs, membership, tokens, timestamps and reply links. Failed imports roll back independently. Validate mention evidence separately. Use verified input checksums as the data version and rebuild affected retrieval artifacts after source changes.

### Request outcomes

The August build extends `medicine_mentions` in place. A row remains one extracted phrase with its existing text ID and evidence. One **request for one product** has one canonical mention, even if the customer follows up. A new order for the same item gets a new anchor. Keep different strengths and forms separate. Preserve unresolved raw names and nullable `item_code`.

| Added field | Meaning |
| --- | --- |
| `request_mention_id` | Same-episode reference to the first customer mention of this request and item. The anchor references itself. Follow-ups link to it. Leave null for incidental mentions and alternatives that were never requested. |
| `quantity`, `quantity_unit` | Requested amount and unit on the anchor, each nullable if unstated. Use the latest explicit correction. Never infer one pack or treat strength as quantity. |
| `outcome` | Required after backfill. Use the last supported state for the requested item within the episode. Non-anchor rows use `unknown` and are excluded from outcome counts. |
| `substitute_offered` | Reviewed alternative name on the anchor, `unspecified` for an explicit unnamed offer, null for no evidenced offer. An offer alone proves neither acceptance nor fulfillment. Keep free text outside analytics SQL. |
| `outcome_message_ids` | Ordered supporting message IDs for the decision, corrections and offer. Preserve original phrase evidence and stable IDs separately. Use the request as evidence for silence and verify the entire remaining episode. |

| Outcome | Required evidence |
| --- | --- |
| `available` | Staff confirm the item is available. A price alone is insufficient. |
| `ready` | Staff confirm that the order or item is prepared for pickup or dispatch. |
| `billed` | A subsequent pharmacy invoice identifies the requested product. A payment or unrelated invoice is insufficient. |
| `fulfilled` | Explicit collection, delivery or completed supply. A whole-order acknowledgment of receipt covers matching invoiced items except shortfalls. |
| `partially_fulfilled` | Explicit supply of only part of the requested quantity. |
| `out_of_stock` | Pharmacy explicitly reports no stock or insufficient stock for this item. A missing SKU proves nothing about stock. |
| `delayed` | Pharmacy explicitly defers supply. A delivery estimate alone is insufficient. |
| `cancelled` | Explicit cancellation covering this request. |
| `unanswered` | No pharmacy message after the request within the complete observed episode. With an ambiguous reply use `unknown`. |
| `unknown` | Insufficient or conflicting evidence, including replies that cannot be attributed to an item. |

Count identifiable customer-shared products, including prescriptions and images, as requests unless the context rules them out. Apply clear whole-order availability or readiness to the requested items except explicit exclusions. Use `unknown` for ambiguous replies. Prefer a verified invoice match over a generic positive reply. Preserve the customer wording and leave uncertain SKUs null. An invoice variant with a conflicting name or strength proves neither a second request nor fulfillment.

Resolve each item independently. A later confirmed completion supersedes an earlier delay. If several states fit and their order or attribution is unclear, use `unknown`. This design measures **final observed outcomes**. A shortage later resolved by fulfillment is absent from the final shortage count. Keep the evidence for context. Do not claim to count every shortage event or infer current stock.

### Extraction and publication

1. Freeze the reviewed build, ordered messages and existing mention IDs. For this static build, use Copilot CLI in isolated, tool-disabled sessions with reviewed August text, sender, sequence and local mention references. Preserve episode boundaries within batches and verify reply links locally. Request structured decisions for each mention. Do not pass evaluation labels, sales, customer identifiers or tool access. Keep processing private and within the approved data scope.
2. Validate each decision in Python. Require exact coverage of input IDs, one anchor per request-item, same-episode references, positive stated quantities, valid states and attributable evidence. Check sender, order and quoted support against source messages. Flag missing mentions, ambiguous links and conflicts for review. A failed extraction is an incomplete build, never a silent `unknown`.
3. Save private results keyed by source hash and annotation instructions. Audit a blind sample of 100 chats against independent model decisions as specified in the [roadmap](roadmap.md). Check untagged episodes for missed requests. Keep gold labels out of the publication path.
4. Stage the new fields privately, reconcile counts and back up prior values. Publish in one transaction keyed by stable mention IDs only after validation. Reject stale sources and partial coverage. Replay the same output twice and compare IDs, outcomes, quantities and SQL totals. Roll back failures or restore the previous snapshot and SQL projection together. Outcome-only changes leave embeddings and BM25 unchanged.

## 3. Build the retrieval indexes

The implemented read-only Python search layer combines exact cosine search, application-side BM25 and reciprocal rank fusion (RRF).

- **Passages.** Render redacted messages in source sequence with speaker direction. Start with one vector per episode. Split only over the token budget, overlapping at message boundaries and never crossing episodes. Preserve ordered source IDs. Exclude tokens, item annotations and outcome labels from search inputs.
- **Embeddings.** Use compatible model configuration for questions and passages. Rebuild when model or chunking changes and migrate the vector column before changing dimensions. Never mix embedding models between documents and queries.
- **Search.** Use Strategy C in the question API. The router supplies four English probes alongside the original buyer question. Batch missing embeddings. Within the authorized date scope, fuse the top 50 dense and BM25 passage hits per query, deduplicate to conversations and combine the five lists with equal-weight RRF at k = 60. Only original buyer text and validated medicine phrases drive medicine lookup.
- **Reranking.** Send the original question and up to 50 numbered, reviewed conversations to Flash-Lite. Include only in-range dialogue and speaker roles. Keep database identifiers, scores, search variants and annotations out of the scoring prompt. Request scores and an integer k in one response. Choose the smallest top-k set covering the question, including distinct needs and exceptions for broad requests. Sort by descending relevance with prior order for ties. Bound k by the candidate count and any explicit buyer cap. Default to five in retrieval order on invalid or skipped scoring. Include all reviewed, in-range messages from the selected examples in the synthesis request, subject to Gemini request and quota limits. Keep the search pool size internal. Report the number of examples reviewed and use only SQL-verified counts for groups matching a condition. Explicit follow-ups use previously returned aliases directly.
- **Medicine lookup.** Resolve question names against catalogue names and observed raw phrases, retaining compatible matches. Look up codes or normalized raw phrases in date-overlapping episodes. SQL-assisted rankings promote matching episodes in base order, then fill from the base ranking. Names and strengths can be ambiguous or incomplete.
- **Freshness.** Publish complete builds after verifying coverage, hashes and dimensions. Rebuild BM25 on startup or build change and reject mismatched versions.

Private import tools bind the reviewed August redaction overlay to the source checksum before publication. The retrieval package reads the published PostgreSQL snapshot independently. It reconstructs ordered passages with the same speaker labels, location masking and name placeholders used for embedding. Reject incomplete coverage, mixed builds or a mismatch against a stored passage hash before indexing or citing text. The database is the runtime source of truth. Reconciliation with private source files belongs to the import process.

The user authorized Gemini Embedding 2 for reviewed August passage text and approved local question answering for the same build. Buyer questions, reviewed chat excerpts, medicine phrases and scoped SQL results may be processed by Gemini. For passage embeddings, use reviewed dialogue only. Exclude raw data, IDs, display aliases and annotations. Keep unreviewed queries private. Use synthetic fixtures for Gemini tests with an explicit request budget. Cache successful offline embeddings by model, dimensions, task and text hash for resumable builds. Evaluate other models in separate builds.

## 4. Application and API

The [local endpoint](../api.py) uses Gemini for routing, query interpretation, constrained SQL and cited answers. Gemini Embedding 2 handles uncached search queries. The server enforces the approved August build and date scope.

| Tool | Responsibility | Example |
| --- | --- | --- |
| `execute_sql` | Compute sales, request counts, final outcomes, substitution offer rates and rankings over published data. | Which products had the most requests ending out of stock? |
| `retrieve_conversations` | Retrieve ranked, cited dialogue and scoped mention evidence, including untagged chats. | What reasons did customers give for cancelling? |

### Bounded tool use

One synchronous FastAPI `POST /ask` accepts a question and optional dates. The host fixes scope and budgets. Gemini may clarify or decline without tools. Otherwise allow at most **two rounds, one tool call per round**. Count attempted calls, including failures. Reject parallel calls and repeated identical calls. Stop as soon as the evidence suffices. At the cap, answer from verified evidence or explain what remains unresolved. Final synthesis cannot request another tool.

The five routes are SQL alone, conversation retrieval alone, SQL followed by retrieval, clarification and explaining an unsupported request. For a metric plus qualitative evidence, run SQL first. Product names returned by SQL can guide medicine matching in the second call. For examples limited to a structured condition, SQL can select the matching chats directly. The dispatcher supports reopening previously returned chat aliases. The current router only schedules a second lookup for SQL plus retrieval. No question-time outcome classifier, corpus scan, temporary findings relation or generated Python is needed.

Before choosing a route, Gemini receives the host's inclusive India-time reporting bounds, the permitted relation and column names from the SQL allowlist, and a summary of what each source measures. This initial call contains no database rows. The router infers clear intent from ordinary usage and recent turns. It asks only when plausible interpretations would materially change the answer and no clear choice emerges. A missing list size alone never blocks a ranking. Answers briefly identify inferred measures. The host stops before lookup when the router supplies a clarification question, even if the selected route conflicts. The router checks what can be derived from recorded fields before declining a request. Detailed query-writing rules remain in the SQL step.

Flash-Lite chooses a structured plan before seeing the SQL schema. The plan includes any English probes, verbatim medicine phrases and an optional no-staff-reply filter. For that filter the host supplies a fixed grouped SELECT. Otherwise a separate generation writes constrained SQL with up to 20 catalogue matches per supplied medicine from the existing resolver. These candidates guide SQL generation and do not guarantee a correct variant. All statements pass through the same parser and read-only dispatcher.

The final generation sees the question, executed query and model-visible evidence. It returns claims with SQL flags and message numbers. The API renders inline references, normalizes grouped message numbers and rejects out-of-range or missing evidence types. The checks verify reference presence and range. They cannot establish that each cited sentence follows from the evidence.

### Portfolio boundary

The web boundary serves the React build and exposes the same synchronous `POST /ask` workflow. It uses invitation sessions and an exact origin check. The browser receives turn-local reference numbers, redacted quotes and approved aggregate SQL projections. The application keeps source IDs, raw queries and ranking pool sizes server-side. User-visible traces record attempted tools, observed outcomes and measured execution times.

The browser sends up to three recent completed turns. Each turn displays the buyer's words and uses the router's validated question for subsequent history. A clarification reply carries the earlier choices forward even after the original turn expires. Standalone requests use the buyer's exact wording. The existing router uses recent text only to interpret the question. SQL generation, search and synthesis use one validated effective question and fresh evidence. A verified example token carries only the displayed order of cited conversations, encrypted with the session, build and date bounds. Reopening still checks the fresh authorized dates and any SQL-selected conversation set. Ranking and model-call caps stay unchanged.

Hosted question and provider reservations share one short PostgreSQL transaction per reservation on a dedicated quota row. The quota credential writes only to this store. Analytics and retrieval retain separate read-only connections. The live switch defaults to disabled. Publication and hosted processing require separate approvals. [Operations](../docs/operations.md#portfolio-demo)

When the assistant projects only an unaliased `conversation_id` without a limit or offset, the server intersects distinct results with the authorized set for this question. Only the matching count reaches Gemini. A zero match leaves retrieval empty. Reject selections above 1,000 chats instead of returning a partial scope. Other reports retain the 100-row display limit. Ordinary aggregate queries do not select chats. Use message direction across the entire date scope for no-reply chats and request anchors for unanswered products.

### SQL boundaries

Keep the parser allowlist, scoped projections, bound parameters, read-only Aiven roles, timeouts and row limits. Never expose raw phrases, dialogue, vectors, customer or ledger identifiers or free-text substitutes through SQL. Project a boolean for an offer. Restrict message access to approved metadata. Only the reviewed retrieval path may return dialogue.

The [outcome views](../tools/request_outcomes.sql) grant read access to the analytics login. The outcome projection keeps source evidence IDs server-side for the request timestamp. Before outcome queries, check published mention and anchor counts and validate scoped anchor evidence in the same read-only transaction. Sales-only queries remain independent of these views.

## 5. Answering buyer questions

- Count request-items using `mention_id = request_mention_id` and filter by the original request timestamp in store time. Count distinct conversations for chat metrics. Group resolved products by exact code, unresolved names separately by normalized phrase. Report unknowns and unresolved coverage. Sum only compatible stated units. Aggregate sales and requests independently before joining by product. Never multiply counts through message joins.
- For examples, use full-question hybrid retrieval with automatic medicine matching and scoped mention enrichment. Validate extracted phrases against the question. Preserve unique one-edit leading-name correction, exact codes and strength/form constraints. Fuzzy candidates never rewrite item identities. Return supporting messages with citations.
- For qualitative questions, describe evidence within retrieved chats only. If no validated field captures a requested metric, explain the limitation and offer examples. Withhold population claims for incomplete data. Distinguish a count of final outcomes from any historical event.

### Optional chat-to-sale matching

Compare a resolved `item_code` and approximate time only. Compare the relevant message's `sent_at` with sale date plus creation time in store time, and state the window. Never link by identity, ledger, bill number, price or quantity. Return possible matches only, flag multiple candidates as ambiguous and skip requests without reliable item or time.

### Reporting rules

- Sales, mentions, inquiries, explicit orders and reported shortages are distinct measures. Do not add chat counts to sales to estimate total demand.
- Item and time overlap cannot verify a customer's purchase or WhatsApp sales. Offer inquiry or explicit order rankings when channel attribution is unavailable.
- A staff report of unavailability supports a shortage report. It does not prove lost revenue, current inventory or a purchase quantity.
- Describe patterns within the observed month. Forecasting, supplier comparisons, scheme optimization and margin recommendations require additional history, inventory, terms and cost data.

### Worked examples

- **Reported shortages.** A customer asks for A and B, repeats A, and staff say only A is unavailable. Count one shortage request for A. B remains unknown.
- **Missed inquiries.** Count unanswered request-items or distinct affected chats as requested. A response-time SLA requires a separate definition and timing evidence.
- **Alternatives.** Distinguish an offer, explicit acceptance and a possible nearby sale. Similar names or past acceptance do not establish pharmaceutical equivalence.

## 6. Verification

Run [Ragas offline](../evaluation/README.md#synthetic-ragas-suite) as an evaluation-only dependency. Feed the assistant only the question and synthetic source data. Keep references and expected routes outside retrieval. Score ID precision and recall for retrieval, check SQL values and tool choices in code, and optionally judge faithfulness against the actual supplied passages within an explicit model budget. Keep model-reviewed synthetic scores separate from the August proxy benchmark and human reviews.

Use the same business definitions for answer synthesis and faithfulness judging. Select SQL definitions by validated source relations and keep them separate from observed rows. The assistant should explain a definition only when the buyer asks or the reported result would otherwise be misleading. Reference answers and evaluation labels remain outside this shared context.

Use synthetic fixtures for known SQL totals, joins, returns, ambiguous products, repeated requests, tool failures, citations and budget limits. Keep manually reviewed evaluation labels separate from production. On a small set of realistic multilingual questions, compare retrieval accuracy against the current baseline. Review answers for correctness and citation support. Record token use and latency. Test SQL-only, qualitative and combined questions, unknown outcomes, evidence links, incomplete builds and unsupported metrics. Evaluate outcome extraction separately from retrieval and answer faithfulness.

## 7. Privacy and deployment

Restrict prepared files and verify redaction before indexing, external processing or logging. Treat chat text as untrusted evidence. Use synthetic fixtures in tests and public examples. The hosted demo uses live Aiven data with server-side access restrictions. Keep secrets out of the browser and expose only authorized redacted excerpts. Keep credentials outside the repository and use certificate-verified TLS for Aiven. Monitor storage, latency and inference costs.

Use Hyderabad naming conventions for detection only. Screen Telugu, Tenglish, Hindi, Urdu and other local variants, including initials, with contextual review. Fictional generic display names can repeat across people. Never infer identity, religion or demographics from them. Use reviewed placeholder text for retrieval so aliases cannot influence rankings.
