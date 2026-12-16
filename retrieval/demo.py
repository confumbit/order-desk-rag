"""Run with python -m retrieval.demo. All data and dense ranks are synthetic."""

from datetime import datetime, timezone
from types import SimpleNamespace

from .medicine import MedicineResolver
from .search import SearchIndex, chunk_id


class FixtureDB:
    """In-memory stand-in for the two read-only SQL queries used in this demo."""

    def __init__(self, dense_order, mentions):
        self.dense_order = dense_order
        self.mentions = mentions

    def execute(self, sql, params):
        if "WITH candidates AS MATERIALIZED" in sql:
            scope = set(params[0])
            rows = [(chunk,) for chunk, episode in self.dense_order if episode in scope]
        elif "FROM public.medicine_mentions" in sql:
            scope, codes, names = map(set, params)
            rows = [row for row in self.mentions if row[1] in scope
                    and (row[4] in codes or row[3].casefold() in names)]
        else:
            raise ValueError("Unexpected fixture query")
        return SimpleNamespace(fetchall=lambda: rows)


def main():
    version = "synthetic"
    entries = [
        ("wrong-strength", "Customer asks for Dolo 500 tablets."),
        ("right-strength", "Customer asks for Dolo 650 tablets."),
        ("unmapped", "Customer asks for Samplemix 5 mg."),
        ("delivery", "Customer asks about delivery fees."),
    ]
    stamp = datetime(2026, 8, 1, tzinfo=timezone.utc)
    parts = [SimpleNamespace(episode=e, position=0, ids=("m1",), text=t) for e, t in entries]
    messages = {(e, "m1"): (False, stamp, 0) for e, _ in entries}
    resolver = MedicineResolver(
        [("P500", "Dolo 500 Tablet", "Dolo 500 Tablet"),
         ("P650", "Dolo 650 Tablet", "Dolo 650 Tablet")],
        ["Samplemix 5 mg"],
    )
    index = SearchIndex(parts, version, "fixture", messages, resolver)
    # Predetermined ranks illustrate the pipeline without generating embeddings.
    order = ["wrong-strength", "delivery", "right-strength", "unmapped"]
    db = FixtureDB(
        [(chunk_id(version, e, 0), e) for e in order],
        [("m1", "wrong-strength", ["m1"], "Dolo 500", "P500", "Dolo 500 Tablet"),
         ("m2", "right-strength", ["m1"], "Dolo 650", "P650", "Dolo 650 Tablet"),
         ("m3", "unmapped", ["m1"], "Samplemix 5 mg", None, None)],
    )
    allowed = {e for e, _ in entries}
    print("Synthetic fixture. Dense order is preassigned, not model output.")
    for query in ("Dolo 650", "Samplemix 5 mg"):
        result = index.rank(db, query, [1.0] + [0.0] * 767, allowed=allowed)
        matches = index.medicine_matches(db, query, allowed=allowed)
        print(f"\nQuery: {query}")
        for mode in ("dense", "lexical", "hybrid", "dense_sql", "hybrid_sql"):
            print(f"  {mode}: {', '.join(result[mode])}")
        for row in matches:
            print(f"  Evidence: {row['conversation_id']} | {row['raw_mention']} | "
                  f"code={row['item_code'] or 'unresolved'}")
    print("\nSQL priority promotes matching evidence. Rankings are examples only.")


if __name__ == "__main__":
    main()
