"""Bounded PostgreSQL SELECTs over scoped records."""
import json
import logging
from datetime import date, time
from decimal import Decimal, ROUND_HALF_UP

from pglast import ast, parse_sql
from pglast.stream import RawStream

# These CTEs shadow physical tables. Model SQL may reference only their unqualified names.
# The router, SQL writer and parser allowlist share these identifiers.
_SCHEMA = {
    "sales": ("one POS line, including repeated lines and returns", dict(
        sale_date="date business day", created_time="time local clock",
        item_code="text? variant key", item_name="text invoice name", item_unit="text? invoice unit",
        qty="numeric signed units", net_sale_amount="numeric signed INR",
        line_type="text exactly 'Sale' (qty >= 0) or 'S/Re' (return, qty < 0)",
        bill_key="bigint shared by lines of one bill, possibly both types")),
    "products": ("one catalogue variant per code", dict(
        code="text unique", canonical_name="text? billing name", product_name="text? secondary name",
        pack_size="text? pack label", item_unit="text? catalogue unit")),
    "messages": ("one chat message, metadata only", dict(
        conversation_id="text chat key", sent_at="timestamptz", is_from_me="boolean true for pharmacy")),
    "medicine_mentions": ("one mention, including follow-ups and incidental references", dict(
        mention_id="text mention key", conversation_id="text chat key", item_code="text? variant key",
        normalized_name="text? only populated for unresolved items",
        request_mention_id="text? original mention key, null for non-requests",
        quantity="numeric? requested amount", quantity_unit="text? requested unit",
        outcome="text final request status", substitute_offered="boolean offer only",
        requested_at="timestamptz original request time for linked mentions, else evidence time")),
    "sales_by_product": ("sales totals per non-null code and invoice unit", dict(
        item_code="text", item_unit="text?", qty="numeric signed units", net_sale_amount="numeric net INR")),
    "requests_by_product": ("one row per resolved code or unresolved name, counting originals only", dict(
        item_code="text?", normalized_name="text? only for unresolved items",
        request_count="bigint requests", request_chat_count="bigint distinct chats for this item",
        out_of_stock_count="bigint final out_of_stock", unanswered_count="bigint final unanswered",
        unknown_count="bigint final unknown", substitute_offer_count="bigint requests with an offer")),
}

_REQUEST_RELATIONS = {"medicine_mentions", "requests_by_product"}


def routing_schema():
    """The router sees the same permitted columns as the SQL writer, without rows."""
    return {name: list(fields) for name, (_, fields) in _SCHEMA.items()}

CHAT_DEFINITIONS = (
    "Chat examples are a sample of eligible conversations. An offer alone does not show "
    "acceptance. Availability, readiness, billing, partial supply and confirmed receipt "
    "are distinct. A supply estimate does not confirm pickup."
)

REQUEST_DEFINITIONS = (
    "A product request counts once per distinct request and product, including any follow-ups. "
    "One chat can contain several product requests. In medicine_mentions the original request "
    "has mention_id = request_mention_id. The outcome is the final model-reviewed status. "
    "Unanswered means no answer to that request. Unknown means the outcome is undetermined."
)


def sql_definitions(query):
    """Interpret validated relations, never infer definitions from question text or row values."""
    _, relations, selection, _ = _validated_select(query, assistant=True)
    facts = []
    if relations & {"sales", "sales_by_product"}:
        facts.append("Sales include signed returns. net_sale_amount is net revenue in Indian "
                     "rupees (INR). qty is measured in item_unit.")
    if "products" in relations:
        facts.append("products.code identifies a product variant.")
    if relations & _REQUEST_RELATIONS:
        facts.append(REQUEST_DEFINITIONS)
    if "messages" in relations:
        facts.append("is_from_me indicates a pharmacy message.")
    if selection:
        facts.append("matching_chats counts distinct conversations selected for search.")
    return " ".join(facts)


_SQL_EXAMPLES = (
    "SELECT sale_date, COUNT(DISTINCT bill_key) AS bills FROM sales GROUP BY sale_date ORDER BY sale_date",
    "SELECT item_code, item_name, COUNT(DISTINCT bill_key) AS bills FROM sales "
    "GROUP BY item_code, item_name ORDER BY bills DESC FETCH FIRST 3 ROWS WITH TIES",
    "SELECT quantity_unit, SUM(quantity) FROM medicine_mentions "
    "WHERE mention_id = request_mention_id AND quantity IS NOT NULL GROUP BY quantity_unit",
    "SELECT r.item_code, p.canonical_name, r.normalized_name, r.request_count, s.item_unit, s.qty "
    "FROM requests_by_product r LEFT JOIN products p ON p.code = r.item_code "
    "LEFT JOIN sales_by_product s ON s.item_code = r.item_code",
)


def sql_description():
    """Describe the scoped relations available to the model."""
    tables = [f"{name} ({grain}): " + ", ".join(f"{col} {info}" for col, info in fields.items())
              for name, (grain, fields) in _SCHEMA.items()]
    rules = """Use one PostgreSQL SELECT. All relations already respect the supplied India date scope.
Only narrow dates when requested. Types marked ? may be NULL. NULL means unknown or absent.
No schema prefixes, SELECT *, CTEs, subqueries, casts or writes. Use COUNT(*), COUNT(DISTINCT ...),
SUM, AVG, MIN, MAX, ROUND, CASE, COALESCE, LIKE or ILIKE. Use ISO date literals and exclusive
next-day bounds for timestamps. Return aggregates or named products. Never return bill or mention IDs.

Use sales for product rankings. Group by item_code and item_name, also item_unit for quantity.
Rank by the requested metric: SUM(qty) for units, SUM(net_sale_amount) for revenue in INR,
COUNT(DISTINCT bill_key) for bills. Include signed returns by default. Never negate them twice.
Filter line_type only for a requested subset. Do not deduplicate lines or convert unlike packs.
Order only by the metric DESC for highest, ASC for lowest, NULLS LAST FETCH FIRST n ROWS WITH TIES.
Use n=1 for a single leader. Preserve ties. At most 100 rows are displayed.
Join item_code to products.code as text, keeping leading zeros. Names are not keys.
Use LEFT JOIN to keep missing matches. Preserve variants, strengths and forms.

One product request is one medicine_mentions row WHERE mention_id = request_mention_id.
Count these anchors with COUNT(*) or count distinct conversation_id for affected chats.
Use requested_at for the original request. Preserve unresolved products by normalized_name.
Group stated quantities by quantity_unit. Never infer one pack or use strength as quantity.
Final outcome values: available, ready, billed, fulfilled, partially_fulfilled, out_of_stock,
delayed, cancelled, unanswered, unknown. Use outcome = 'unanswered' for unanswered requests.
substitute_offered is boolean. Acceptance and intermediate events require dialogue.
For demand alongside sales join requests_by_product and sales_by_product by item_code.
One code may have several sales units. Never sum repeated request counts or add per-item chat
counts for distinct chats. A missing sales match (s.item_code IS NULL) differs from zero net qty.
Unresolved names cannot establish absence of sales. No verified link connects a bill to a chat.
Messages and mentions share conversation_id only at chat level. Joining raw rows multiplies counts.

To restrict examples to chats meeting a condition, project only conversation_id without alias or LIMIT.
This returns a chat count and restricts the next retrieval. is_from_me is true for pharmacy messages.
For chats without any staff response use SELECT conversation_id FROM messages GROUP BY conversation_id
HAVING SUM(CASE WHEN is_from_me THEN 1 ELSE 0 END) = 0. Do not prefilter away staff messages.
For a product or outcome filter use SELECT DISTINCT conversation_id FROM medicine_mentions with the
appropriate conditions. For sales or ranked totals with examples return item_code and item_name,
canonical_name, product_name or normalized_name for the next lookup."""
    return "\n".join([rules, *tables, "Independent syntax examples. Adapt to the requested measure and scope:",
                      *_SQL_EXAMPLES])


_PROJECTIONS = {
    "sales": """sales AS (
 SELECT sale_date, created_time, item_code, item_name, item_unit, qty, net_sale_amount, line_type, bill_key
 FROM public.rag_sales WHERE sale_date BETWEEN %(start)s::date AND %(end)s::date
)""",
    "products": "products AS (SELECT code, canonical_name, product_name, pack_size, item_unit FROM public.products)",
    "messages": """messages AS (
 SELECT conversation_id, sent_at, is_from_me FROM public.messages
 WHERE conversation_id = ANY(%(allowed)s::text[])
 AND sent_at::date BETWEEN %(start)s::date AND %(end)s::date
)""",
    # rag_mentions is a restricted view exposing substitute_offered as a boolean.
    "medicine_mentions": """medicine_mentions AS (
 SELECT n.mention_id::text AS mention_id, n.conversation_id, n.item_code,
 CASE WHEN n.item_code IS NULL THEN n.normalized_name END AS normalized_name,
 n.request_mention_id::text AS request_mention_id, n.quantity, n.quantity_unit, n.outcome,
 n.substitute_offered, evidence.sent_at AS requested_at
 FROM public.rag_mentions n
 JOIN LATERAL (
   SELECT m.sent_at FROM public.messages m
   WHERE m.conversation_id = n.conversation_id AND m.message_id = ANY(
     CASE WHEN n.request_mention_id IS NOT NULL THEN
       (SELECT anchor.evidence_message_ids FROM public.rag_mentions anchor
        WHERE anchor.conversation_id = n.conversation_id AND anchor.mention_id = n.request_mention_id)
     ELSE n.evidence_message_ids END)
   AND (n.request_mention_id IS NULL OR NOT m.is_from_me)
   ORDER BY m.sent_at, m.message_id LIMIT 1
 ) evidence ON true
 WHERE n.conversation_id = ANY(%(allowed)s::text[])
 AND evidence.sent_at::date BETWEEN %(start)s::date AND %(end)s::date
)""",
    "sales_by_product": """sales_by_product AS (
 SELECT item_code, item_unit, sum(qty) AS qty, sum(net_sale_amount) AS net_sale_amount
 FROM sales WHERE item_code IS NOT NULL GROUP BY item_code, item_unit
)""",
    "requests_by_product": """requests_by_product AS (
 SELECT item_code, normalized_name, count(*) AS request_count,
        count(DISTINCT conversation_id) AS request_chat_count,
        count(*) FILTER (WHERE outcome = 'out_of_stock') AS out_of_stock_count,
        count(*) FILTER (WHERE outcome = 'unanswered') AS unanswered_count,
        count(*) FILTER (WHERE outcome = 'unknown') AS unknown_count,
        count(*) FILTER (WHERE substitute_offered) AS substitute_offer_count
 FROM medicine_mentions WHERE mention_id = request_mention_id
 GROUP BY item_code, normalized_name
)""",
}

_OUTCOME_CHECK = """SELECT NOT COALESCE((SELECT complete FROM public.rag_request_build), FALSE) OR EXISTS (
 SELECT 1 FROM public.rag_mentions n
 WHERE n.conversation_id = ANY(%(allowed)s::text[])
 AND EXISTS (
   SELECT 1 FROM public.messages d WHERE d.conversation_id = n.conversation_id
   AND d.sent_at::date BETWEEN %(start)s::date AND %(end)s::date
 )
 AND (n.outcome IS NULL OR n.outcome NOT IN (
   'available', 'ready', 'billed', 'fulfilled', 'partially_fulfilled', 'out_of_stock',
   'delayed', 'cancelled', 'unanswered', 'unknown'
 ) OR (n.request_mention_id IS NOT NULL AND NOT EXISTS (
   SELECT 1 FROM public.rag_mentions a JOIN public.messages m
     ON m.conversation_id = a.conversation_id AND m.message_id = ANY(a.evidence_message_ids)
   WHERE a.conversation_id = n.conversation_id AND a.mention_id = n.request_mention_id
   AND a.request_mention_id = a.mention_id AND NOT m.is_from_me
 )))
)"""
_NODES = set("""ResTarget ColumnRef String A_Star A_Const Integer Float Boolean RangeVar Alias
JoinExpr FuncCall A_Expr BoolExpr BooleanTest NullTest SortBy CaseExpr CaseWhen CoalesceExpr""".split())
_FUNCTIONS = set("abs avg count sum min max round lower upper date_trunc date_part extract".split())
_OPERATORS = set("= <> < > <= >= + - * / % ~~ !~~ ~~* !~~* BETWEEN".split()) | {"NOT BETWEEN"}
_COLUMNS = {field for _, fields in _SCHEMA.values() for field in fields}


def _check(node, aliases, relations, used):
    if isinstance(node, tuple):
        for child in node:
            _check(child, aliases, relations, used)
    if not isinstance(node, ast.Node):
        return
    if type(node).__name__ not in _NODES:
        raise ValueError
    if isinstance(node, ast.RangeVar):
        if node.schemaname or node.catalogname or not node.inh or node.relname not in relations:
            raise ValueError
        used.add(node.relname)
    if isinstance(node, ast.ColumnRef):
        last = node.fields[-1]
        if len(node.fields) > 2 or (isinstance(last, ast.String) and last.sval not in _COLUMNS | aliases):
            raise ValueError
    if isinstance(node, ast.FuncCall):
        name = tuple(part.sval for part in node.funcname)
        if name != ("pg_catalog", "extract") and (len(name) != 1 or name[0] not in _FUNCTIONS):
            raise ValueError
    if isinstance(node, ast.A_Expr) and (len(node.name) != 1 or node.name[0].sval not in _OPERATORS):
        raise ValueError
    if isinstance(node, ast.SortBy) and node.useOp:
        raise ValueError
    for field in node:
        _check(getattr(node, field), aliases, relations, used)


def _safe_projection(node):
    """Keep internal keys out of assistant results, including renamed columns."""
    if isinstance(node, tuple):
        for child in node:
            _safe_projection(child)
    if not isinstance(node, ast.Node):
        return
    if isinstance(node, ast.FuncCall) and node.funcname[-1].sval == "count":
        return
    if isinstance(node, ast.ColumnRef):
        column = node.fields[-1]
        if isinstance(column, ast.A_Star) or column.sval in {
            "conversation_id", "mention_id", "request_mention_id", "bill_key"
        }:
            raise ValueError("Internal field")
    if isinstance(node, ast.CaseWhen):
        # A condition can compare two keys to identify a request anchor.
        _safe_projection(node.result)
        return
    for field in node:
        _safe_projection(getattr(node, field))


def _money_power(node):
    """Track INR through projections, independent of aliases and filter predicates."""
    if isinstance(node, ast.ColumnRef):
        return int(getattr(node.fields[-1], "sval", None) == "net_sale_amount")
    if isinstance(node, ast.FuncCall) and node.funcname[-1].sval in {
        "abs", "avg", "sum", "min", "max", "round"
    } and node.args:
        return _money_power(node.args[0])
    if isinstance(node, ast.CaseExpr):
        return max(_money_power(node.defresult), *(_money_power(a.result) for a in node.args))
    if isinstance(node, ast.CoalesceExpr):
        return max(map(_money_power, node.args))
    if isinstance(node, ast.A_Expr):
        op = node.name[0].sval
        left, right = _money_power(node.lexpr), _money_power(node.rexpr)
        if op in ("+", "-", "%"):
            return max(left, right)
        if op in ("*", "/"):
            return left + right if op == "*" else left - right
    return 0


def _validated_select(query, *, assistant=False):
    try:
        if not isinstance(query, str) or len(query.encode()) > 4000 or "\x00" in query:
            raise ValueError
        statement, = parse_sql(query)
        select = statement.stmt
        if not isinstance(select, ast.SelectStmt) or not select.fromClause:
            raise ValueError
        aliases = {target.name for target in select.targetList if target.name}
        relations = set(_SCHEMA)
        used = set()
        for field in select:
            _check(getattr(select, field), aliases, relations, used)
        selection = False
        if assistant:
            target = select.targetList[0]
            selection = (len(select.targetList) == 1 and target.name is None
                         and isinstance(target.val, ast.ColumnRef)
                         and getattr(target.val.fields[-1], "sval", None) == "conversation_id")
            if selection:
                if select.limitCount or select.limitOffset:
                    raise ValueError("Partial chat selection")
            else:
                _safe_projection(select.targetList)
        # Execute only the validated tree. Escape percent signs for psycopg parameters.
        currency = {i for i, target in enumerate(select.targetList)
                    if assistant and _money_power(target.val) == 1}
        return RawStream()(select).replace("%", "%%"), used, selection, currency
    except Exception:
        raise ValueError("Expected one restricted PostgreSQL SELECT") from None


def _select(query):
    return _validated_select(query)[0]


def query_shape(query):
    """Only allowlisted schema names and structural facts. Never emit literals or aliases."""
    try:
        _, tables, _, _ = _validated_select(query, assistant=True)
        stmt = parse_sql(query)[0].stmt

        def columns(node):
            if isinstance(node, ast.ColumnRef):
                name = getattr(node.fields[-1], "sval", None)
                if name in _COLUMNS:
                    yield name
            elif isinstance(node, tuple):
                for child in node:
                    yield from columns(child)
            elif isinstance(node, ast.Node):
                for field in node:
                    yield from columns(getattr(node, field))

        return dict(tables=sorted(tables), projected=sorted(set(columns(stmt.targetList))),
                    filters=sorted(set(columns((stmt.whereClause, stmt.havingClause)))),
                    grouped=sorted(set(columns(stmt.groupClause))),
                    functions=[t.val.funcname[-1].sval for t in stmt.targetList
                               if isinstance(t.val, ast.FuncCall)],
                    ordered=bool(stmt.sortClause), limited=bool(stmt.limitCount))
    except Exception:
        return {"shape": "unavailable"}


def _scoped_report(statement, relations, *, selection=False):
    dependencies = {"sales_by_product": "sales", "requests_by_product": "medicine_mentions"}
    included = relations | {dependency for name, dependency in dependencies.items() if name in relations}
    ctes = ",\n".join(projection for name, projection in _PROJECTIONS.items() if name in included)
    if selection:
        return (f"WITH {ctes}\nSELECT DISTINCT conversation_id FROM ({statement}) AS report "
                "LIMIT 1001")
    return f"WITH {ctes}\nSELECT * FROM ({statement}) AS report LIMIT 101"


def selection_result(rows, allowed, selected_chats, scope):
    ids = {row[0] for row in rows}
    if len(rows) > 1000 or not ids <= allowed:
        raise ValueError("Incomplete or invalid chat selection")
    selected_chats.intersection_update(ids)
    return dict(columns=["matching_chats"], rows=[[len(ids)]], truncated=False,
                scope=dict(scope, examples_restricted=True))


def report_row(row, currency):
    values = []
    for i, v in enumerate(row):
        if i in currency and v is not None:
            # Round once, after database aggregation and ordering, before float conversion.
            amount = Decimal(str(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            v = f"INR {amount or Decimal(0):.2f}"
        elif isinstance(v, Decimal):
            v = float(v)
        elif isinstance(v, (date, time)):
            v = v.isoformat()
        values.append(v)
    return values


def _display_columns(select, relations, currency):
    """Label approved aggregate values from the validated projection, never from aliases."""
    labels = []
    recorded = "sales_by_product" in relations
    for i, target in enumerate(select.targetList):
        node = target.val
        label = None
        if isinstance(node, ast.FuncCall):
            function = node.funcname[-1].sval
            source = (node.args or [None])[0]
            column = source.fields[-1].sval if isinstance(source, ast.ColumnRef) else None
            if function == "count":
                label = "Recorded count"
            elif function == "sum" and i in currency:
                label = "Net sales (INR)"
            elif function == "sum" and column == "qty":
                label = "Net units"
        if label:
            recorded = True
        elif isinstance(node, ast.ColumnRef):
            column = node.fields[-1].sval
            label = {"item_name": "Product", "canonical_name": "Product", "product_name": "Product",
                     "item_unit": "Sales unit", "outcome": "Final recorded outcome",
                     "sale_date": "Sale date"}.get(column)
            if "sales_by_product" in relations:
                label = {"qty": "Net units", "net_sale_amount": "Net sales (INR)"}.get(column, label)
        labels.append(label)
    return labels if recorded else []


def execute_sql(db, query, *, allowed, start=None, end=None, selected_chats=None):
    """Run in a read-only transaction. Scope comes from the host, never the model."""
    if not isinstance(allowed, (set, frozenset)) or any(not isinstance(k, str) for k in allowed):
        raise ValueError("Invalid episode scope")
    if any(d is not None and type(d) is not date for d in (start, end)) or (start and end and start > end):
        raise ValueError("Invalid date scope")
    statement, relations, selection, currency = _validated_select(query, assistant=selected_chats is not None)
    params = dict(start=start or date.min, end=end or date.max, allowed=sorted(allowed))
    try:
        with db.transaction():
            db.execute("SET TRANSACTION READ ONLY")
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            db.execute("SET LOCAL search_path = pg_catalog")
            db.execute("SET LOCAL TIME ZONE 'Asia/Kolkata'")
            db.execute("SET LOCAL statement_timeout = '5s'")
            if relations & _REQUEST_RELATIONS and db.execute(_OUTCOME_CHECK, params).fetchone() != (False,):
                raise ValueError("Request outcomes unavailable")
            cursor = db.execute(_scoped_report(statement, relations, selection=selection), params)
            columns = [field.name for field in cursor.description]
            rows = cursor.fetchall()
    except Exception as exc:
        logging.getLogger(__name__).warning("SQL execution failed exception=%s", type(exc).__name__)
        raise ValueError("SQL unavailable or rejected") from None
    scope = dict(start=str(start) if start else None, end=str(end) if end else None,
                 allowed_episodes=len(allowed))
    if selection:
        return selection_result(rows, allowed, selected_chats, scope)
    result = dict(columns=columns, rows=[], truncated=len(rows) > 100,
                  units="Signed item quantities. India time.", scope=scope)
    if selected_chats is not None:
        result["display_columns"] = _display_columns(parse_sql(query)[0].stmt, relations, currency)
    size = 0
    for row in rows[:100]:
        values = report_row(row, currency)
        size += len(json.dumps(values, allow_nan=False))
        if size > 65536:
            result["truncated"] = True
            break
        result["rows"].append(values)
    return result
