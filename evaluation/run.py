"""Run exploratory retrieval benchmarks against a read-only August snapshot.

Only fixed synthetic questions are sent for embedding. Scores are weak-label
proxies, not a human-reviewed relevance gold set.
"""

import argparse
import json
from itertools import combinations
from pathlib import Path
from time import perf_counter

from .benchmark import cases, metrics

ROOT = Path(__file__).resolve().parents[1]
METHODS = ("dense", "lexical", "hybrid", "dense_sql", "hybrid_sql")
SCORE_KEYS = ("recall@5", "recall@10", "recall@20", "recall@50",
              "hit@5", "mrr@5", "precision@5")

# Catalogue-prefix probes are scored against resolved annotation codes only.
SKU_PROBES = (
    ("Show chats mentioning Dolo 650.", "DOLO 650MG"),
    ("Find conversations about Ecosprin 75.", "ECOSPRIN 75MG"),
    ("Which chats mention Telma 40?", "TELMA 40MG"),
    ("Show Telma 20 messages.", "TELMA 20MG"),
    ("Pan 40 gurinchi chats", "PAN 40MG"),
    ("Find Met XL 25 discussions.", "MET XL 25MG"),
    ("Shelcal 500 ke baare mein chats", "SHELCAL 500MG"),
    ("Show mentions of Storvas 10.", "STORVAS 10MG"),
    ("Which conversations mention Clopitab 75?", "CLOPITAB 75MG"),
    ("Ecosprin 150 gurinchi messages", "ECOSPRIN 150MG"),
    ("Find chats discussing Sompraz D 40.", "SOMPRAZ D 40MG"),
    ("Show Ecosprin AV 75 discussions.", "ECOSPRIN AV 75"),
)


def sku_cases(tables):
    products = tables["products"]
    mentions = tables["medicine_mentions"]
    names = {row[0]: row[1] for row in products}
    return sku_cases_from_evidence((row[1], row[5], names.get(row[5])) for row in mentions)


def sku_cases_from_evidence(evidence):
    """Build weak labels from episode, item code and canonical product name."""
    evidence = list(evidence)
    output = []
    for query, prefix in SKU_PROBES:
        gold = {episode for episode, code, name in evidence
                if code is not None and (name or "").upper().startswith(prefix)}
        output.append(("sku", query, gold))
    return output


def summarize(rows):
    """Macro-average only queries with positive relevance evidence."""
    scored = [row for row in rows if row["relevant_count"]]
    result = {"queries": len(rows), "scored": len(scored),
              "zero_positive": len(rows) - len(scored), "methods": {}, "recall_comparisons": {}}
    for method in METHODS:
        result["methods"][method] = {
            key: sum(row["scores"][method][key] for row in scored) / len(scored)
            if scored else None
            for key in SCORE_KEYS
        }
    for cutoff in (5, 20):
        comparisons = {}
        for first, second in combinations(METHODS, 2):
            wins = ties = losses = 0
            for row in scored:
                a = row["scores"][first][f"recall@{cutoff}"]
                b = row["scores"][second][f"recall@{cutoff}"]
                wins += a > b
                ties += a == b
                losses += a < b
            comparisons[first + "_vs_" + second] = {
                "wins": wins, "ties": ties, "losses": losses}
        result["recall_comparisons"][f"recall@{cutoff}"] = comparisons
    return result


def run(*, embed_network=False):
    # Imports are deferred so the synthetic benchmark tests need no database client.
    from retrieval.database import connect
    from retrieval.search import SearchIndex
    from retrieval.query import embed_queries

    with connect() as db:
        index = SearchIndex.load(db)
        with db.transaction():
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            evidence = db.execute("""SELECT DISTINCT m.conversation_id,m.item_code,p.canonical_name
                FROM public.medicine_mentions m JOIN public.products p ON p.code=m.item_code
                WHERE m.conversation_id=ANY(%s)""", (sorted(index.days),)).fetchall()
        parts = sorted(index.parts.values(), key=lambda p: (p.episode, p.position))
        by_episode = {}
        for part in parts:
            by_episode.setdefault(part.episode, []).append(part.text)
        texts = {episode: "\n".join(chunks) for episode, chunks in by_episode.items()}

        # Form all labels before requesting vectors or ranking.
        probes = [(group, query, {eid for eid, text in texts.items() if predicate(text)})
                  for group, query, predicate in cases()]
        probes.extend(sku_cases_from_evidence(evidence))
        del evidence, texts, by_episode
        vectors = embed_queries([query for _, query, _ in probes], allow_network=embed_network)
        if len(vectors) != len(probes):
            raise ValueError("Incomplete query embeddings")
        rows = []
        started = perf_counter()
        with db.transaction():
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            for number, ((group, _, gold), vector) in enumerate(zip(probes, vectors), 1):
                ranked = index.rank(db, probes[number - 1][1], vector, depth=50)
                rows.append({"query_number": number, "group": group,
                             "relevant_count": len(gold),
                             "scores": {method: metrics(ids, gold)
                                        for method, ids in ranked.items()}})
        elapsed = perf_counter() - started
    report = {
        "version": index.version,
        "label_method": "Dialogue regex or resolved SKU annotations; weak labels",
        "ranking_seconds": elapsed,
        "primary_text": summarize([row for row in rows if row["group"] != "sku"]),
        "sku_diagnostic": summarize([row for row in rows if row["group"] == "sku"]),
        "groups": {group: summarize([row for row in rows if row["group"] == group])
                   for group in ("medicine", "strength", "operational")},
        "queries": rows,
    }
    path = ROOT / "data/local/benchmark.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({
        "ranking_seconds": elapsed,
        "primary_text": {key: report["primary_text"][key]
                         for key in ("scored", "zero_positive", "methods")},
        "sku_diagnostic": {key: report["sku_diagnostic"][key]
                           for key in ("scored", "zero_positive")},
        "report": str(path),
    }, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--embed-queries", action="store_true",
                        help="Allow sending fixed synthetic probes for missing embeddings")
    run(embed_network=parser.parse_args().embed_queries)
