"""Read-only live lookup checks. Never embeds queries or prints source values."""
from datetime import timedelta


class CheckFailure(Exception):
    pass


def require(condition, label):
    if not condition:
        raise CheckFailure(label)


def run():
    from retrieval.database import connect
    from retrieval.search import SearchIndex
    from retrieval.query import embed_queries
    from evaluation.benchmark import cases

    with connect() as db:
        index = SearchIndex.load(db)
        with db.transaction():
            db.execute("SET TRANSACTION READ ONLY")
            allowed = set(index.days)
            row = db.execute("""SELECT item_code FROM public.medicine_mentions
                WHERE item_code IS NOT NULL AND conversation_id=ANY(%s)
                ORDER BY mention_id LIMIT 1""", (sorted(allowed),)).fetchone()
            require(row is not None, "coded evidence available")
            code = row[0]
            expected = db.execute("""SELECT mention_id,conversation_id,evidence_message_ids
                FROM public.medicine_mentions WHERE item_code=%s AND conversation_id=ANY(%s)
                ORDER BY conversation_id,mention_id""", (code, sorted(allowed))).fetchall()
            actual = index.medicine_matches(db, "", allowed=allowed, item_code=code)
            require([(r["mention_id"], r["conversation_id"], r["evidence_message_ids"])
                     for r in actual] == expected, "exact coded evidence")
            require(all(r["item_code"] == code for r in actual), "coded identity")

            candidates = db.execute("""SELECT MIN(mention_id),MIN(conversation_id),MIN(raw_mention)
                FROM public.medicine_mentions WHERE conversation_id=ANY(%s)
                GROUP BY normalized_name HAVING COUNT(*)=1 AND BOOL_AND(item_code IS NULL)
                ORDER BY MIN(mention_id)""", (sorted(allowed),)).fetchall()
            chosen = None
            for mid, episode, raw in candidates:
                resolved = index.medicine.resolve(raw)
                if raw in resolved["raw_names"]:
                    matches = index.medicine_matches(db, raw, allowed=allowed)
                    if any(r["mention_id"] == mid and r["item_code"] is None for r in matches):
                        chosen = mid, episode, raw
                        break
            require(chosen is not None, "unresolved phrase evidence")
            mid, episode, raw = chosen
            day = index.days[episode][0]
            scoped = index.medicine_matches(db, raw, allowed={episode}, start=day, end=day)
            require(any(r["mention_id"] == mid for r in scoped), "inclusive date")
            require(all(r["conversation_id"] == episode for r in scoped), "authorized scope")
            outside = index.days[episode][1] + timedelta(days=1)
            require(not index.medicine_matches(db, raw, allowed={episode}, start=outside),
                    "excluded date")
            require(not index.medicine_matches(db, raw, allowed=set()), "excluded scope")

            a = index.medicine.resolve("Telma 20")["codes"]
            b = index.medicine.resolve("Telma 40")["codes"]
            require(bool(a) and bool(b) and a.isdisjoint(b), "strength code separation")
            require(index.medicine.conflicts("Telma 20", "Telma 40")
                    and index.medicine.conflicts("Telma 40", "Telma 20"),
                    "strength conflict rejection")
            matches = index.medicine_matches(db, "Telma 20", allowed=allowed)
            require(all(not index.medicine.conflicts("Telma 20", r["raw_mention"])
                        for r in matches), "strength evidence filtering")

            tagged = {r[0] for r in db.execute("""SELECT DISTINCT conversation_id
                FROM public.medicine_mentions WHERE conversation_id=ANY(%s)""",
                (sorted(allowed),)).fetchall()}
            found = False
            for group, query, _ in cases():
                if group != "operational":
                    continue
                try:
                    vector = embed_queries([query], allow_network=False)[0]
                except RuntimeError as exc:
                    if str(exc) == "Query vectors missing from offline cache":
                        continue
                    raise
                if index.medicine_matches(db, query, allowed=allowed):
                    continue
                hits = index.rank(db, query, vector, allowed=allowed, depth=50)
                if set(hits["hybrid"]) - tagged:
                    require(hits["hybrid_sql"] == hits["hybrid"], "untagged hybrid fallback")
                    found = True
                    break
            require(found, "cached operational untagged fallback")
            return len(expected), len(candidates), len(matches)


def main():
    try:
        coded, unresolved, strength = run()
    except CheckFailure as exc:
        print("Lookup verification failed:", str(exc))
        return 1
    except Exception as exc:
        # Database and source exceptions may contain private values.
        print("Lookup verification failed:", type(exc).__name__)
        return 1
    print("Lookup checks passed. Coded rows, unresolved candidates, strength rows:",
          coded, unresolved, strength)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
