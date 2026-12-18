"""Describe observed SQL evidence without supplying reference answers."""
import json

from tools.sql import sql_definitions


def sql_context(query, result, start, end):
    if not query or not result.get("rows"):
        raise ValueError("Expected executed SQL and returned rows")
    return "[SQL] " + json.dumps({
        "scope": f"{start} through {end} inclusive, India time. SQL predicates further narrow this range.",
        "definitions": sql_definitions(query),
        "executed_select": query,
        "result": result,
    }, ensure_ascii=False, default=str)
