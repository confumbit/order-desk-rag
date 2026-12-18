"""Offline adapters for the synthetic fixture. No evaluation labels are loaded."""
import hashlib
import json
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import sqlite3
from types import SimpleNamespace

from retrieval.medicine import MedicineResolver
from retrieval.search import SearchIndex
from retrieval.snapshot import Passage, chunk_id
from tools import ToolContext
from tools.sql import _validated_select, report_row, selection_result

FIXTURE = Path(__file__).with_name("fixture.json")
INDIA = timezone(timedelta(hours=5, minutes=30))


class SyntheticDialectError(ValueError):
    """A supported PostgreSQL construct that the synthetic adapter cannot replay."""


class SyntheticDB:
    """Only the three read operations used by the search layer are supported."""

    def __init__(self, vectors):
        fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.sales = fixture["sales"]
        self.request_outcomes = fixture["request_outcomes"]
        self.vectors = {}
        self.mentions = []
        self.messages = {}
        self.parts = []
        names = sorted({row[2] for row in self.sales} | {"Samplemix 5 mg", "Insulin", "Telma"})
        self.products = [(name, name, name) for name in names if name not in {"Samplemix 5 mg", "Insulin", "Telma"}]
        codes = {p[0] for p in self.products}
        version = fixture["version"]
        timestamps = fixture.get("message_timestamps", {})
        if unknown := timestamps.keys() - fixture["conversations"].keys():
            raise ValueError(f"Timestamps for unknown conversations: {sorted(unknown)}")
        for cid, lines in fixture["conversations"].items():
            ids, bodies, rendered = [], [], []
            source_timestamps = timestamps.get(cid)
            if source_timestamps is not None and len(source_timestamps) != len(lines):
                raise ValueError(f"Expected one timestamp per message in {cid}")
            default_start = datetime(2026, 8, 1, 10, tzinfo=INDIA)
            previous = None
            for i, line in enumerate(lines):
                speaker, body = line.split(": ", 1)
                mid = f"{cid}-M{i + 1}"
                stamp = (datetime.fromisoformat(source_timestamps[i]) if source_timestamps is not None
                         else default_start + timedelta(minutes=i))
                if stamp.utcoffset() != INDIA.utcoffset(None) or (previous is not None and stamp <= previous):
                    raise ValueError(f"Expected increasing India-local timestamps in {cid}")
                previous = stamp
                direction = speaker == "Pharmacy"
                self.messages[cid, mid] = (direction, stamp, i + 1)
                ids.append(mid)
                bodies.append(body)
                rendered.append(f"{'store' if direction else 'customer'}: {body}")
                # Synthetic phrase spans only. Repeated occurrences are separate mentions.
                pattern = r"\b(?:Dolo 650|Dolo 500|Telma 20|Telma 40|Samplemix 5 mg|Insulin|Telma)\b"
                for j, match in enumerate(re.finditer(pattern, body, re.I)):
                    raw = match.group()
                    self.mentions.append((f"{mid}-N{j + 1}", cid, [mid], raw,
                                          raw if raw in codes else None, raw.casefold()))
            text = "\n".join(rendered)
            part = Passage(cid, 0, tuple(ids), text, hashlib.sha256(text.encode()).hexdigest(), tuple(bodies))
            self.parts.append(part)
            vector = vectors[cid]
            if len(vector) != 768 or not any(vector):
                raise ValueError("Expected nonzero 768-dimensional fixture vectors")
            self.vectors[chunk_id(version, cid, 0)] = list(vector)
        self.version = version
        self._check_request_records()

    def _check_request_records(self):
        mentions = {mid: (cid, sources) for mid, cid, sources, *_ in self.mentions}
        for mid, record in self.request_outcomes.items():
            anchor = record.get("request_mention_id", mid)
            if mid not in mentions or anchor not in self.request_outcomes or anchor not in mentions:
                raise ValueError(f"Request record refers to a missing mention or anchor: {mid}")
            cid, sources = mentions[mid]
            target = self.request_outcomes[anchor]
            if cid != mentions[anchor][0] or target.get("request_mention_id", anchor) != anchor:
                raise ValueError(f"Request record must link directly to an anchor in its chat: {mid}")
            if (mid == anchor and "outcome" not in record
                    or not any(not self.messages[cid, source][0] for source in sources)):
                raise ValueError(f"Request record needs customer evidence and an anchor outcome: {mid}")

    def execute(self, sql, params):
        if "WITH candidates AS MATERIALIZED" in sql:
            scope, version, _, encoded = params
            if version != self.version:
                raise ValueError("Unknown fixture version")
            query = json.loads(encoded)
            norm = sum(x*x for x in query) ** .5
            parts = {chunk_id(version, p.episode, p.position): p for p in self.parts}
            def score(key):
                vec = self.vectors[key]
                return -sum(a*b for a, b in zip(vec, query)) / (norm * sum(x*x for x in vec) ** .5)
            keys = sorted((k for k, p in parts.items() if p.episode in scope), key=lambda k: (score(k), k))
            rows = [(k,) for k in keys]
        elif "FROM public.medicine_mentions" in sql and "LEFT JOIN" in sql:
            scope, codes, names = map(set, params)
            rows = [(mid, cid, ids, raw, code, code) for mid, cid, ids, raw, code, name in self.mentions
                    if cid in scope and (code in codes or name.casefold() in names)]
            rows.sort(key=lambda r: (r[1], r[0]))
        elif "FROM public.medicine_mentions" in sql and "ANY(%s)" in sql:
            scope = set(params[0])
            rows = [(cid, mid, ids, raw, name, code) for mid, cid, ids, raw, code, name in self.mentions if cid in scope]
            rows.sort(key=lambda r: (r[1], r[0]))
        else:
            raise ValueError("Unexpected synthetic query")
        return SimpleNamespace(fetchall=lambda: rows)


def synthetic_context(vectors):
    """Build a fresh tool context. Supply one compatible vector per conversation."""
    db = SyntheticDB(vectors)
    resolver = MedicineResolver(db.products, [r[3] for r in db.mentions])
    index = SearchIndex(db.parts, db.version, "synthetic", db.messages, resolver)
    return ToolContext(db=db, analytics_db=db, allowed=frozenset(p.episode for p in db.parts), index=index)


def synthetic_sql(db, query, *, allowed, start=None, end=None, selected_chats=None):
    """Evaluate validated SELECTs against isolated, scoped synthetic projections."""
    statement, _, selection, currency = _validated_select(query, assistant=selected_chats is not None)
    statement = statement.replace("%%", "%")
    if selection:
        statement = f"SELECT DISTINCT conversation_id FROM ({statement}) AS report"
    statement = re.sub(r"\bILIKE\b", "LIKE", statement, flags=re.IGNORECASE)
    in_range = lambda stamp: (start is None or stamp.date() >= start) and (end is None or stamp.date() <= end)
    visible = {key: value for key, value in db.messages.items() if key[0] in allowed and in_range(value[1])}
    evidence_by_mention = {(cid, mid): evidence for mid, cid, evidence, *_ in db.mentions}
    mentions = []
    for mid, cid, evidence, _, code, name in db.mentions:
        if cid not in allowed:
            continue
        facts = db.request_outcomes.get(mid, {})
        anchor = facts.get("request_mention_id", mid) if facts else None
        request_evidence = evidence_by_mention[cid, anchor] if anchor else evidence
        stamps = [db.messages[cid, source][1] for source in request_evidence
                  if not anchor or not db.messages[cid, source][0]]
        requested_at = min(stamps, default=None)
        if requested_at and in_range(requested_at):
            mentions.append((mid, cid, code, None if code else name, anchor,
                             facts.get("quantity"), facts.get("quantity_unit"),
                             facts.get("outcome", "unknown"), facts.get("substitute_offered", False),
                             requested_at.isoformat()))
    with closing(sqlite3.connect(":memory:")) as con:
        con.executescript("""
          CREATE TABLE sales(sale_date TEXT, created_time TEXT, item_code TEXT, item_name TEXT,
            item_unit TEXT, qty REAL, net_sale_amount REAL, line_type TEXT, bill_key TEXT);
          CREATE TABLE products(code TEXT, canonical_name TEXT, product_name TEXT, pack_size TEXT, item_unit TEXT);
          CREATE TABLE messages(conversation_id TEXT, sent_at TEXT, is_from_me BOOLEAN);
          CREATE TABLE medicine_mentions(mention_id TEXT, conversation_id TEXT, item_code TEXT, normalized_name TEXT,
            request_mention_id TEXT, quantity REAL, quantity_unit TEXT, outcome TEXT, substitute_offered BOOLEAN,
            requested_at TEXT);
          CREATE VIEW sales_by_product AS SELECT item_code,item_unit,sum(qty) qty,sum(net_sale_amount) net_sale_amount
            FROM sales WHERE item_code IS NOT NULL GROUP BY item_code,item_unit;
          CREATE VIEW requests_by_product AS
            SELECT item_code, normalized_name,
              count(*) AS request_count, count(DISTINCT conversation_id) AS request_chat_count,
              count(*) FILTER (WHERE outcome = 'out_of_stock') AS out_of_stock_count,
              count(*) FILTER (WHERE outcome = 'unanswered') AS unanswered_count,
              count(*) FILTER (WHERE outcome = 'unknown') AS unknown_count,
              count(*) FILTER (WHERE substitute_offered) AS substitute_offer_count
            FROM medicine_mentions WHERE mention_id = request_mention_id
            GROUP BY item_code, normalized_name;
        """)
        con.executemany("INSERT INTO sales VALUES(?,?,?,?,?,?,?,?,?)",
            [(day, None, name, name, "pack", qty, amount, "Re" if qty < 0 else "S", bill)
             for day, bill, name, qty, amount in db.sales if (not start or day >= str(start)) and (not end or day <= str(end))])
        con.executemany("INSERT INTO products VALUES(?,?,?,?,?)", [(c,n,p,None,"pack") for c,n,p in db.products])
        con.executemany("INSERT INTO messages VALUES(?,?,?)", [(cid, stamp.isoformat(), direction) for (cid,_), (direction,stamp,_) in visible.items()])
        con.executemany("INSERT INTO medicine_mentions VALUES(?,?,?,?,?,?,?,?,?,?)", mentions)
        con.execute("PRAGMA query_only = ON")
        try:
            cursor = con.execute(statement)
            columns = [d[0] for d in cursor.description]
            rows = cursor.fetchmany(1001 if selection else 101)
        except sqlite3.Error:
            if re.search(r"\bFETCH (?:FIRST|NEXT) \d+ ROWS? WITH TIES\s*$", statement, re.IGNORECASE):
                raise SyntheticDialectError("SQLite replay cannot execute FETCH WITH TIES") from None
            raise ValueError("Synthetic SELECT failed") from None
    if selection:
        return selection_result(rows, allowed, selected_chats, dict(
            start=str(start) if start else None, end=str(end) if end else None, allowed_episodes=len(allowed)))
    return dict(columns=columns, rows=[report_row(r, currency) for r in rows[:100]], truncated=len(rows)>100,
                units="Signed item quantities. India time.",
                scope=dict(start=str(start) if start else None, end=str(end) if end else None,
                           allowed_episodes=len(allowed)))
