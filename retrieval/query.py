"""Query embeddings for explicitly approved synthetic evaluation queries."""

import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import time

ROOT = Path(__file__).resolve().parents[1]
MODEL = "gemini-embedding-2"
CACHE = ROOT / "data/local/query-embedding-2"
PREFIX = "task: search result | query: "
CAP = 4
INTERVAL = 21
BATCH = 24
BYTE_LIMIT = 19000


def validate(values):
    if len(values) != 768 or not all(math.isfinite(v) for v in values):
        raise ValueError("invalid vector")
    norm = math.sqrt(sum(x*x for x in values))
    if not norm or not math.isfinite(norm):
        raise ValueError("invalid vector norm")
    return [x/norm for x in values]


def batches(pending):
    group = []
    size = 0
    for digest, text in pending.items():
        n = len(text.encode())
        if n > 7000:
            raise ValueError("oversized query")
        if len(group) >= BATCH or size + n > BYTE_LIMIT:
            yield group
            group, size = [], 0
        group.append((digest, text))
        size += n
    if group:
        yield group


def reserve() -> None:
    """Persist attempts before sending a request, including failed requests."""
    CACHE.mkdir(parents=True, exist_ok=True)
    attempts = list(CACHE.glob("attempt-*"))
    if len(attempts) >= CAP:
        raise RuntimeError("Query request cap reached")
    if attempts:
        time.sleep(max(0, INTERVAL + max(p.stat().st_mtime for p in attempts) - time.time()))
    # Exclusive creation also prevents concurrent callers reserving the same slot.
    (CACHE / f"attempt-{len(attempts):03}").touch(exist_ok=False)


def configured_key(name):
    key = os.environ.get(name, "").strip()
    if not key and (ROOT / ".env").is_file():
        key = next((s.split("=", 1)[1].strip().strip('"').strip("'")
                    for s in (ROOT / ".env").read_text(encoding="utf-8-sig").splitlines()
                    if s.startswith(name + "=")), "")
    return key


def api_key():
    key = configured_key("GAI_API_KEY")
    if not key:
        raise RuntimeError("Gemini configuration missing")
    return key


def embed(group, *, reserve_fn=reserve):
    """Send an explicitly approved synthetic batch. No automatic retries."""
    key = api_key()
    payload = {"requests": [dict(model="models/" + MODEL, outputDimensionality=768,
                                 content=dict(parts=[dict(text=t)])) for _, t in group]}
    conn = http.client.HTTPSConnection("generativelanguage.googleapis.com", timeout=75)
    try:
        reserve_fn()
        conn.request("POST", f"/v1beta/models/{MODEL}:batchEmbedContents",
                     json.dumps(payload), {"Content-Type": "application/json", "x-goog-api-key": key})
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Embedding request stopped on HTTP {response.status}")
        vectors = [validate(x["values"]) for x in json.loads(response.read())["embeddings"]]
        if len(vectors) != len(group):
            raise ValueError("incomplete embedding response")
        return vectors
    except (OSError, http.client.HTTPException, ValueError, KeyError) as exc:
        raise RuntimeError("Embedding request stopped: " + type(exc).__name__) from None
    finally:
        conn.close()


def _path(text: str) -> Path:
    digest = hashlib.sha256((MODEL + "|768|" + text).encode()).hexdigest()
    return CACHE / (digest + ".json")


def embed_queries(queries: list[str], *, allow_network: bool = False) -> list[list[float]]:
    """Replay cached vectors offline. Network requires explicit synthetic-query approval.

    Callers must never pass private or unreviewed text with allow_network enabled.
    """
    if any(not isinstance(q, str) or not q.strip() for q in queries):
        raise ValueError("Queries must be nonempty strings")
    texts = [PREFIX + q for q in queries]
    vectors = {}
    pending = {}
    for text in dict.fromkeys(texts):
        path = _path(text)
        if path.exists():
            vectors[text] = validate(json.loads(path.read_text(encoding="utf-8")))
        else:
            pending[path.stem] = text
    if pending and not allow_network:
        raise RuntimeError("Query vectors missing from offline cache")
    groups = list(batches(pending))
    if groups and len(groups) + len(list(CACHE.glob("attempt-*"))) > CAP:
        raise RuntimeError("Query request cap reached")
    if groups:
        CACHE.mkdir(parents=True, exist_ok=True)
    for group in groups:
        values = embed(group, reserve_fn=reserve)
        for (_, text), vector in zip(group, values, strict=True):
            vector = validate(vector)
            path = _path(text)
            temporary = path.with_suffix(".partial")
            temporary.write_text(json.dumps(vector), encoding="utf-8")
            temporary.replace(path)
            vectors[text] = vector
    return [vectors[text] for text in texts]
