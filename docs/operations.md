# Operations

Start with the [roadmap](../plan/roadmap.md) for progress and the [architecture](../plan/architecture.md) for design decisions. The application is planned. The Python retrieval layer is implemented.

## Offline demo and tests

From the repository root, use a Python 3.11 virtual environment.

```powershell
python -m pip install -r retrieval/requirements.txt
python -m retrieval.demo
python -m unittest discover -s retrieval
python -m unittest evaluation.test_benchmark evaluation.test_ragas_eval
```

The demo uses synthetic passages and simulated database rankings with the real ranking code. The tests need no credentials or private data. See the [evaluation guide](../evaluation/README.md) for the separate Ragas environment.

## Live retrieval

Install the optional database driver with the retrieval dependencies.

```powershell
python -m pip install -r retrieval/requirements.txt -r retrieval/live-requirements.txt
```

Provide an authorized Aiven PostgreSQL database with pgvector and the published snapshot. Put its `DATABASE_URL` in a local, ignored `.env` and the server CA certificate in `ca.pem` at the repository root. The connection verifies TLS against that CA and sets transactions to read-only by default. Use read-only database credentials where available. Keep both files private.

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

## Question routing and scope

The planned application tools are `run_sql_analytics`, `hybrid_search_conversations` and `analyze_conversations`. Search retrieves examples and supporting messages. Text analysis defaults to reviewing retrieved candidates and reporting findings only within those candidates. Enable exhaustive mode only when the user explicitly asks to examine every eligible conversation. Validate evidence, deduplicate and check complete coverage before reporting population measures. A request for exact figures or a failed tool call never triggers a full scan.
