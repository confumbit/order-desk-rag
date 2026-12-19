# Operations

See the [project architecture](../README.md#architecture) for the dispatcher and retrieval workflow.

## Offline demo and tests

From the repository root, use a Python 3.11 virtual environment.

```powershell
python -m pip install -r tools/requirements.txt
python -m retrieval.demo
python -m unittest discover -s retrieval
python -m unittest discover -s tools -t .
python -m unittest evaluation.test_benchmark evaluation.test_ragas_eval
```

The demo uses synthetic passages and simulated database rankings with the real ranking code. The tests need no credentials or private data. See the [evaluation guide](../evaluation/README.md) for the separate Ragas environment.

## Live retrieval

Install the optional database driver with the retrieval dependencies.

```powershell
python -m pip install -r tools/requirements.txt -r retrieval/live-requirements.txt
```

Provide an authorized Aiven PostgreSQL database with pgvector and the published snapshot. Keep the restricted URLs in the ignored local `.env` or server secrets. Put the server CA certificate in `ca.pem` at the repository root or set the process variable `PGSSLROOTCERT`. Both connections verify TLS, check the login and require read-only sessions.

| Server secret | Login | Allowed data |
| --- | --- | --- |
| `RAG_RETRIEVAL_DATABASE_URL` | `rag_retrieval` | Reviewed message content and metadata, chunks, medicine evidence and catalogue lookup fields |
| `RAG_ANALYTICS_DATABASE_URL` | `rag_analytics` | Restricted sales and medicine mention views, catalogue fields and message metadata |

The sales view computes a distinct bill key without granting either login access to the sales table, ledger codes or bill numbers. Both roles default to a five-second statement timeout and allow five connections each. Keep the administrative `DATABASE_URL` private for ingestion. The application never falls back to it.

`SearchIndex.load(db)` checks stored chunk hashes, vector metadata, and message coverage against the database and builds the BM25 index from the verified passages. It expects one published build. If the database contains multiple builds, use `SearchIndex.load(db, version=published_version)` to select one. Load an index again after a build changes. No private ingestion or ERP source files are needed for retrieval. Those build tools are excluded from this checkout.

Query vectors must come from Gemini Embedding 2 with the search query prefix and 768 dimensions. By default, `embed_queries` replays an existing local cache in `data/local/query-embedding-2/` and stops if a vector is missing. The cache is excluded from the shared checkout. A fresh clone may therefore need an approved cache copy or an explicitly approved synthetic query request. Network access requires `allow_network=True` and a local `GAI_API_KEY` in `.env`. Never send private or unreviewed queries through this helper.

The example uses fixed synthetic text. Supply the authenticated caller's authorized episode IDs as `authorized_episode_ids`.

```python
from datetime import date
from retrieval.database import connect
from retrieval.query import embed_queries
from retrieval.search import SearchIndex

query = "Which customer objected to delivery charges?"
vector = embed_queries([query])[0]  # requires a cached synthetic query
with connect() as db:
    index = SearchIndex.load(db)
    hits = index.rank(db, query, vector, allowed=authorized_episode_ids,
                      start=date(2026, 8, 1), end=date(2026, 8, 31), depth=50)
    for episode in hits["hybrid"]:
        evidence = index.citations(episode, allowed=authorized_episode_ids)
```

Date bounds are inclusive store-local dates and select episodes overlapping the range. Omit either bound for an open range. Always derive `allowed` from authorization. Rankings return episode IDs for dense, lexical and hybrid examples. Depth limits returned episodes, and hybrid fusion uses up to that many chunks per stream before deduplication. Citations include reviewed passage text and ordered message references. These examples cannot establish population counts or rankings.

### Medicine evidence lookup

`index.medicine_matches(db, query, allowed=authorized_episode_ids, start=..., end=...)` returns all matching evidence rows in the authorized, date-overlapping episodes. Rows contain the mention ID, episode ID, supporting message IDs, raw phrase, nullable item code and catalogue name. A query can match several compatible codes and raw phrases, including unresolved phrases. Check each row and its dialogue before interpreting intent or outcomes. For a known code, use `index.medicine_matches(db, "", allowed=authorized_episode_ids, item_code=code)`. No vector or top-k limit is required.

`index.rank` also returns `dense_sql` and `hybrid_sql` alongside the dense, lexical and hybrid baselines. These variants promote episodes with matching evidence in their base ranking order, then fill with remaining episodes. Matching can miss names or retain ambiguity, and a mention does not establish an order, sale or shortage. Non-medicine queries retain the base results.

### Live checks

With an authorized database and the relevant cached query vectors, run `python -m evaluation.check_lookup` for read-only lookup checks. Run `python -m evaluation.run` for the August proxy benchmark. See the [evaluation guide](../evaluation/README.md) for limitations.

## Local question API

Install `tools/requirements.txt` and configure the two restricted connections above. Keep `GAI_API_KEY` and `GEMINI_REVIEWED_BUILD` in the ignored local `.env` or server environment. The latter pins the independently approved August 2026 build. A missing or mismatched build blocks processing. Never automatically approve the latest build.

Run locally with a single worker. This development endpoint has no public authentication.

~~~powershell
python -m uvicorn api:app --host 127.0.0.1 --port 8000
~~~

In another terminal, submit a question without personal details. Each live question consumes quota.

~~~powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/ask -ContentType application/json -Body '{"question":"How many sales lines including returns were recorded?","start":"2026-08-01","end":"2026-08-31"}'
~~~

The optional dates default to the first and last days of the approved conversation snapshot, currently August 1–31 inclusive. The API returns the answer, citations, scope, limitations and attempted tools. It rejects unknown parameters and screens common contact details. Screening cannot guarantee anonymization. Only submit reviewed questions. Gemini receives the question and, as needed, reviewed dialogue with local references, medicine phrases and scoped SQL results.

The API and synthetic evaluator share the following local ceilings. Other clients and private import scripts consume project quota independently.

| Model | Attempts per minute | Estimated input tokens per minute | Attempts per Pacific day |
| --- | ---: | ---: | ---: |
| Gemini 3.5 Flash-Lite for SQL and answers | 12 | 200,000 | 400 |
| Gemini 3.1 Flash-Lite for routing, reranking and RAGAS | 10 | 200,000 | 350 |
| Gemini Embedding 2 | 60 | 20,000 | 800 |

The [Phase 3 evaluation](../evaluation/README.md#assistant-replay) has an additional persistent 150-attempt cap across all models. The 13-question model comparison uses its own persistent 100-attempt budget. Reservations include failures. Evaluation pins the selected model and waits for rolling minute capacity. The ignored `data/local/gemini-quota.json` stores timestamps, model categories, estimates and the evaluation counter. These local limits apply only to processes sharing the same file.

Live requests can try the other Flash-Lite model after a model-specific quota rejection or temporary provider error. A project-wide or unclassified 429 starts a shared cooldown. Embeddings keep the configured embedding model so vectors remain comparable. Two transient failures can trigger one final attempt through `GAI_API_KEY_PREVIOUS` when `GEMINI_TRANSIENT_BACKUP_ENABLED=1` is set. Enable that option only for an approved Gemini connection. Every attempt observes the existing shared budgets and question deadline. JSON remains the default for other clients.

The web client requests `application/x-ndjson` from `POST /ask`. Each line carries a progress code, a provisional claim or the terminal status and body. Progress follows the actual route, including provider recovery. Only final synthesis uses Gemini streaming. A preview requires a complete claim with a valid reference to available SQL results or retrieved messages. Server-side redaction runs before display. Citation checks verify source references, not factual entailment.

Discard previews on recovery, interruption or failure. Replace the preview with the terminal response after whole-answer validation, including required source coverage for mixed answers. Only the terminal response supplies clickable evidence and follow-up history. A stream ending without terminal status is a failed request.

A question gets at most five Gemini requests in 60 seconds, including any uncached query embeddings. Structured metrics use the published database fields. The assistant declines unsupported aggregates.

For Strategy C, Gemini 3.1 Flash-Lite generates four English probes in the structured route plan. Only SQL and combined plans can request SQL generation. The no-staff-reply filter uses a fixed SELECT. Each embedding batch counts once per input for minute and daily quotas. A dated project usage offset accounts for known external consumption and caps estimated project usage at 970 embeddings per Pacific day. The API batches missing embeddings and scores up to 50 reviewed conversations in one additional generation request. This can send more redacted dialogue to Gemini than appears in the answer. Only the approved local build and authorized dates are eligible. A singleton skips scoring. Missing or invalid probes fall back to the original question. Oversized scoring inputs (over 64,000 UTF-8 bytes), insufficient request budget for synthesis, malformed scores and scoring timeouts retain the candidate order. Quota failures still stop the request. No benchmark files are needed at runtime.

## Tool calls

Install `python -m pip install -r tools/requirements.txt`. Use the [restricted connections](#live-retrieval). Do not expose credentials to the browser or model.

~~~python
from retrieval.database import connect
from tools import ToolContext, declarations, dispatch

with connect("analytics") as analytics:
    context = ToolContext(analytics_db=analytics, allowed=set())  # sales only, no chat access
    result = dispatch(context, "execute_sql", {
        "query": "SELECT item_code, item_unit, SUM(qty) AS sold FROM sales "
                 "GROUP BY item_code, item_unit ORDER BY sold DESC LIMIT 10"
    })
~~~

`declarations()` returns the Gemini REST tools array, including the SQL projection. Pass only the returned call name and arguments to `dispatch` with a fresh trusted context. Use unqualified relation names in model SQL and ISO date strings. Dates are inclusive in India time. The permitted conversation IDs scope chat retrieval and chat records in SQL independently of POS access.

## Question routing and scope

For combined questions open both `connect()` and `connect("analytics")` and pass them as `db` and `analytics_db` respectively. Reuse one `ToolContext` across calls for one question only. The host supplies the authorized conversation IDs, dates and optional published index. The API supplies `search_vectors=model.search_vectors` and `rerank=model.rerank` on the same Gemini instance. The `embed(query)` callback alone runs the single-query baseline.

- Call `execute_sql` for recorded sales, request counts, final outcomes and rankings. Count rows with `mention_id = request_mention_id` for request-items and use `COUNT(DISTINCT conversation_id)` for chats. The request date comes from the original request. Group unresolved products by normalized name and retain `unknown` outcomes. Preserve quantity units, treat substitute offers as offers, and aggregate sales and requests independently before joining by item code.
- For combined metrics, `requests_by_product` has one row per resolved item code or unresolved normalized name. Join resolved codes to `sales_by_product`, which has one row per code and sales unit. Keep `item_unit` in the result so request counts repeated across sales units are counted only once.
- Call `retrieve_conversations` for qualitative questions and cited examples. Flash-Lite returns scores and an integer `k` from one to the candidate count in the same call. Omit `limit` unless the buyer requests a cap. Invalid decisions or unavailable scoring fall back to the first five candidates, respecting smaller caps. Pass previously returned chat aliases in `conversation_ids` for a longer view. Retrieved examples describe the sampled dialogue. Published SQL fields support population totals within the verified scope.
- For ranked Strategy C searches, inspect `scope.eligible_episodes`, `candidate_episodes`, `recommended_k` and `retrieved_episodes`. A null recommendation indicates no valid model decision, including when only one chat was eligible. Synthesis receives the full reviewed, in-range dialogue from the selected examples. Request and quota errors surface through the API. These counts describe evidence coverage.
- For a metric with examples, run SQL first and use the remaining call for targeted retrieval. A final outcome reports the last supported state within the episode. A request fulfilled after a reported shortage counts as fulfilled in final-state analytics.
- To restrict examples to matching conversations, select only `conversation_id` without alias, limit or offset. The dispatcher retains the authorized IDs locally and returns `matching_chats` to Gemini. Selections over 1,000 fail closed. Ordinary aggregates and product totals do not impose a chat filter. For a product ranking, use the returned names to guide the second lookup.

For example, this first call selects conversations with no pharmacy reply during the requested dates. A second call to `retrieve_conversations` can then show what those customers asked for.

```sql
SELECT conversation_id
FROM messages
GROUP BY conversation_id
HAVING SUM(CASE WHEN is_from_me THEN 1 ELSE 0 END) = 0
```

For example, count published request-items by final state within the host's date and conversation scope.

~~~sql
SELECT outcome, COUNT(*) AS requests
FROM medicine_mentions
WHERE mention_id = request_mention_id
GROUP BY outcome
ORDER BY requests DESC, outcome
~~~

The [offline tests](../tools/test_tools.py) exercise the same dispatcher. The API limits Gemini to two attempted calls per question, one per round, and stops repeated calls. At deployment, configure both restricted URLs and the CA on the server.

## Portfolio demo

### Local preview

Use Node 22.13 or newer and the project's Python 3.11 environment. Nothing calls Gemini when you open the page or expand a saved walkthrough. The local walkthroughs contain fictional quotes and measures.

~~~powershell
cd web
npm ci
npm run dev -- --host 127.0.0.1
~~~

For a local live session, install `tools/web-requirements.txt` and start `web_entry:app` on loopback port 8000. Vite proxies the public web routes. The trusted `api:app` endpoint remains available for existing local clients and evaluation. Bind it only to loopback.

Run `npm run lint`, `npm run typecheck`, and `npm test` from `web/` for the repeatable frontend checks. Install Chromium once with `npx playwright install chromium --only-shell`. The browser tests load the built files and mock API responses, with no Aiven or Gemini access.

~~~powershell
.venv/Scripts/python.exe -m pip install -r tools/web-requirements.txt
.venv/Scripts/python.exe -B -m uvicorn web_entry:app --host 127.0.0.1 --port 8000
~~~

Set the web variables in the API process environment. For Vite on loopback, use `http://127.0.0.1:5173` as the exact origin. Leave live disabled for routine development.

| Variable | Purpose |
| --- | --- |
| `DEMO_LIVE_ENABLED` | Set to `1` only for authorized live processing. Unset it or set it to `0` to pause live questions. |
| `DEMO_ORIGIN` | Exact browser origin. Hosted mode requires HTTPS. |
| `DEMO_PUBLIC_ACCESS` | Set to `1` to open hosted browser sessions automatically. |
| `DEMO_PUBLIC_COUNTRIES` | Comma-separated uppercase ISO country codes eligible for the project's Gemini tier. Unlisted or unknown locations can still read the walkthroughs. |
| `DEMO_SESSION_KEY` | Server-only Fernet key from `Fernet.generate_key()`. Rotate after leakage or to revoke all sessions and references. |
| `DEMO_INVITE_SHA256` | Leave unset for direct access on loopback. For hosting, provide comma-separated SHA-256 digests of distinct invitation codes with at least 128 bits of randomness. Remove a digest to revoke access. |
| `GEMINI_REVIEWED_BUILD`, `GAI_API_KEY` | Approved build pin and server-only key for the verified free project. |
| `DEMO_GENERATION_MODEL` | Optional hosted setting for SQL generation and answer synthesis. Choose a model with verified project access and quota. Supported values are `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, `gemini-3.6-flash` and `gemini-3.8-flash`. The default is Gemini 3.5 Flash-Lite. |
| `RAG_RETRIEVAL_DATABASE_URL`, `RAG_ANALYTICS_DATABASE_URL` | Existing dedicated read-only Aiven logins. |
| `DEMO_QUOTA_DATABASE_URL` | Hosted-only connection for the dedicated `rag_demo_quota` login. |
| `DEMO_AIVEN_CA_PEM` | Hosted-only trusted Aiven CA supplied as PEM text. The function writes it to its temporary directory. |
| `DEMO_VISITOR_DAILY`, `DEMO_VISITOR_MINUTE`, `DEMO_GLOBAL_DAILY`, `DEMO_CONCURRENCY` | Optional ceiling reductions from defaults of 10/day, 3/minute, 100/day and 4 globally concurrent questions. Each visitor has one in flight. |

The browser stores completed turns only in React memory. Each request is at most 32 KiB of JSON and history is limited to three pairs. Each previous question has a 1,000-character cap, each answer a 1,800-character cap and each opaque evidence envelope a 7,000-character cap. The newest turns supersede older turns and New Chat or reload clears memory. An invitation session lasts eight hours. An example reference expires after 20 minutes. If a reference expires, start a new chat. Contact screening is heuristic. Avoid submitting personal, sensitive, confidential or medical details.

### Shared hosted quota

Public sessions use a keyed hash of the Vercel client IP to enforce concurrent request limits. They use the shared provider counters and skip the demo question counters. The service keeps no raw IP address in the quota table.

Provision a dedicated `rag_demo_quota` login and apply [demo_quota.sql](../tools/demo_quota.sql) as the schema owner after deployment approval. One singleton row holds Pacific-day question and provider attempt counters, a rolling minute of timestamps and token estimates, a cooldown and live lease identifiers. The visitor key is an invitation digest. The row stores no question text, source records or browser cookies. Each transaction locks the row, checks limits and commits the reservation before work begins. It releases the lock before contacting the model. Attempts, including failures, count. Leases are released on completion or expire after 120 seconds. A late release checks the lease identifier before removing it. Stale counters are pruned on the next transaction after expiry. The four-request ceiling budgets eight concurrent analytics and retrieval connections plus short quota transactions. Confirm actual connection headroom on the target.

Reapplying the migration preserves the existing counters. On a disposable database verify that the quota login can select and update only the quota row and cannot read application views, and that neither read-only application login can change quotas. Confirm role memberships and PUBLIC grants in the target. To roll back, disable live access and wait for active leases to expire, export the counter state securely if needed, revoke the quota grants and drop the dedicated schema and login after approval. For an outage, keep live off while checking TLS, grants and the quota row. Re-enable after a successful authorized smoke test. Avoid resetting counters or switching keys to obtain more capacity.

### Release to Vercel Hobby

The public portfolio serves the approved HTML and assets from `public/`. Vercel discovers `main.py` and installs the direct dependencies from the staged `requirements.txt`. Production opens an automatic session for eligible visitors. The live smoke test returned the verified August sales-line count and private paths returned 404. [Public demo](https://order-desk-rag.vercel.app/)

Build the local synthetic bundle first. For a local staged check, run this from the repository root.

~~~powershell
.venv/Scripts/python.exe -B tools/stage_web_demo.py smoke --local-smoke
~~~

This produces `.phase4-release/smoke/local-only`. Run the staged `main:app` with the project interpreter from that directory to check static assets and the disabled live response. The staging script copies only the runtime files, requirements and built client assets. The local-only stage forces live off.

For release, verify the personal project qualifies for Hobby, inspect current Vercel usage, confirm Aiven plan, storage, connections, TLS and region, and check the project-specific Gemini models and limits in AI Studio. Keep Cloud Billing disabled on the Gemini project. Free usage terms prohibit submitting sensitive, confidential or personal material and restrict eligible visitors and regions. Confirm that the approved input is suitable for possible human review and Google's product-improvement use. Do not distribute free-tier invitations in the EEA, Switzerland or the UK. [Vercel Hobby](https://vercel.com/docs/plans/hobby) · [Aiven free tier](https://aiven.io/docs/products/postgresql/concepts/pg-free-tier) · [Gemini quotas](https://ai.google.dev/gemini-api/docs/rate-limits) · [Gemini terms](https://ai.google.dev/gemini-api/terms)

Obtain separate written approval for hosted processing and each public walkthrough. Supply a separately reviewed JSON file outside the repository with six walkthroughs in the handoff order. Its fields mirror the synthetic `Walkthrough` type in `web/src/examples.ts`. Include the approved conversation context for each message citation. `example` is one-based and `message_index` is zero-based. The cited quote must match the selected message. Provide the verified public GitHub repository URL.

~~~powershell
.venv/Scripts/python.exe -B tools/stage_web_demo.py release --approved-walkthroughs <approved-json-path> --verified-repository <verified-github-url>
~~~

Use only the `.phase4-release/release/deploy` folder as the Vercel project root. Inspect the HTML and built assets before upload. Keep source maps, local secret files, certificates, private data, tests and evaluation artifacts out of the upload. Leave live disabled for the initial deployment. Configure the server variables in the approved environment and keep request body logging off. Check the built function size, memory, cold startup, connection counts and region in the dashboard. The staged configuration requests a 100-second function duration with Fluid Compute to leave headroom around the existing 60-second question deadline. Verify that limit and measured headroom before enabling live access. Roll back to a known-good disabled deployment or redeploy with `DEMO_LIVE_ENABLED=0` if needed. [Vercel FastAPI](https://vercel.com/docs/frameworks/backend/fastapi) · [Vercel function duration](https://vercel.com/docs/functions/configuring-functions/duration)

After approval and quota migration, test the deployed origin with an authorized account. Check SQL, search, mixed evidence, clarification, unsupported questions, a follow-up and inaccessible references. Confirm direct unauthenticated and cross-origin `POST /ask` calls are denied and private responses use `Cache-Control: private, no-store`. Verify the live request works against the approved Aiven build without any developer machine. Confirm costs and add the URL to the README only after these checks pass.
