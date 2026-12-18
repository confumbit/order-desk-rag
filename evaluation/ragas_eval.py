"""Offline synthetic replay. Supply actual predictions, never reference answers."""

import argparse
import asyncio
import hashlib
import json
import os
import re
from datetime import date, datetime
from math import isclose
from pathlib import Path
from statistics import mean, median

HERE = Path(__file__).parent
CACHE = HERE.parent / "data/local/phase3" / json.loads((HERE / "fixture.json").read_text())["version"]
RANKED = {"search", "combined"}
ROUTES = {
    "sql": ["execute_sql"],
    "search": ["retrieve_conversations"],
    "combined": ["execute_sql", "retrieve_conversations"],
    "unsupported": [],
    "clarify": [],
}


def _checkpoint_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run_fingerprint():
    # Keep in sync with replay.run_fingerprint. This scorer also runs in an
    # isolated Ragas environment without the application dependencies.
    root = HERE.resolve().parent
    sources = (
        root / "api.py",
        *(root / "evaluation" / name for name in
          ("fixture.json", "golden_dataset.jsonl", "fixture.py", "replay.py", "judge.py", "requirements.txt")),
        *(path for folder in ("retrieval", "tools") for path in sorted((root / folder).glob("*.py"))
          if not path.name.startswith("test_")),
    )
    data = {path.relative_to(root).as_posix(): _checkpoint_digest(path) for path in sources}
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _load_checkpoint(path, fingerprint):
    checkpoint = json.loads(path.read_text(encoding="utf-8"))
    if checkpoint.get("fingerprint") != fingerprint:
        raise ValueError(f"Stale checkpoint {path.name}")
    return checkpoint


def saved_turns():
    fingerprint = _run_fingerprint()
    for path in sorted(CACHE.glob("Q??.json")):
        turn = _load_checkpoint(path, fingerprint)
        judged = path.with_suffix(".judge.json")
        if judged.exists():
            judgment = _load_checkpoint(judged, fingerprint)
            if judgment["source_digest"] != _checkpoint_digest(path):
                raise ValueError(f"Stale judgment for {path.stem}")
            turn["faithfulness"] = judgment["faithfulness"]
        yield turn


def _key(value):
    return re.sub(r"[\s-]+", "_", str(value).strip().casefold())


def _matches(actual, expected, tolerance=0):
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        if type(actual) not in (int, float, str) or not re.fullmatch(
                r"[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?", str(actual).strip()):
            return False
        return isclose(float(str(actual).replace(",", "")), expected, rel_tol=0, abs_tol=tolerance)
    return actual == expected


def _single_row(columns, records):
    if len(records) == 1 and len(columns) == len(set(map(_key, columns))) and len(columns) == len(records[0]):
        return dict(zip(map(_key, columns), records[0]))


def _metric_values(row, expected, aliases):
    result = {}
    for metric in expected:
        keys = {_key(name) for name in (metric, *aliases.get(metric, ()))}
        matching = keys & row.keys()
        if len(matching) == 1:
            result[metric] = row[next(iter(matching))]
    return result


def _metric_match(actual, expected):
    return actual.keys() == expected.keys() and all(_matches(actual[k], v) for k, v in expected.items())


def _group_match(case, columns, records):
    expected = {_key(name): value for name, value in case["expected_groups"].items()}
    if not case.get("rank"):
        row = _single_row(columns, records)
        aliases = case.get("metric_aliases", {})
        if row and len(row) == len(expected) and _metric_match(_metric_values(row, expected, aliases), expected):
            return True
    if len(records) != len(expected):
        return False
    # Locate the columns by declared aliases when present. Otherwise identify a
    # unique key column by the expected values and a distinct numeric column.
    names = list(map(_key, columns))
    group = _key(case.get("group_column", "group"))
    count = _key(case.get("value_column", "value"))
    # Prefer unambiguous numeric/group names and allow descriptive SQL aliases.
    group_indices = [names.index(group)] if names.count(group) == 1 else [
        i for i in range(len(names)) if all(isinstance(row[i], str) for row in records)]
    count_indices = [names.index(count)] if names.count(count) == 1 else [
        i for i in range(len(names)) if all(type(row[i]) in (int, float) for row in records)]
    for group_index in group_indices:
        for count_index in count_indices:
            if group_index == count_index:
                continue
            keys = [_key(row[group_index]) for row in records]
            values = [row[count_index] for row in records]
            if len(set(keys)) != len(keys) or set(keys) != set(expected):
                continue
            if case.get("rank") and [expected[k] for k in keys] != sorted(expected.values(), reverse=True):
                continue
            if all(_matches(value, expected[key]) for key, value in zip(keys, values)):
                return True
    return False


def _ratio_match(case, columns, records):
    ratio = case["expected_ratio"]
    numerator, denominator = ratio["numerator"], ratio["denominator"]
    expected = numerator / denominator
    row = _single_row(columns, records)
    if not row:
        return False
    operands = dict(numerator=numerator, denominator=denominator)
    aliases = {
        "numerator": ["offers", "offer_count", "substitute_offers", "substitute_offer_count",
                      "total_substitute_offers", "requests_with_offer"],
        "denominator": ["total", "total_requests", "request_count", "request_items"],
        **case.get("metric_aliases", {}),
    }
    actual = _metric_values(row, operands, aliases)
    if actual and not _metric_match(actual, operands):
        return False
    if actual.keys() == operands.keys():
        ratio_fields = {"ratio", "share", "percentage", "percent", "offer_share", "offer_rate", "offer_pct",
                        "substitute_offer_percentage", "substitute_share_percentage"}
        for name in ratio_fields & row.keys():
            value = row[name]
            percentage = isinstance(value, str) and value.strip().endswith("%")
            if percentage:
                value = value.strip()[:-1]
            if not ((_matches(value, expected, .00005) and not percentage)
                    or _matches(value, expected * 100, .005)):
                return False
        return True
    if len(row) == 1:
        value, = row.values()
        if isinstance(value, str) and re.fullmatch(r"\d+\s*/\s*\d+", value.strip()):
            return tuple(map(int, value.split("/"))) == (numerator, denominator)
    return False


def _sql_scores(turn, case):
    result = next((step["result"] for step in reversed(turn.get("trace", []))
                   if step["name"] == "execute_sql"), {})
    columns, records = result.get("columns", []), result.get("rows", [])
    complete = bool(records) and not result.get("error") and not result.get("truncated")
    complete = complete and all(len(row) == len(columns) for row in records)
    scores = {"sql_complete": complete}
    if "expected_groups" in case:
        scores["ranking_exact" if case.get("rank") else "groups_match"] = (
            complete and _group_match(case, columns, records))
    if "expected_ratio" in case:
        scores["ratio_match"] = complete and _ratio_match(case, columns, records)
    if "expected_metrics" in case:
        row = _single_row(columns, records)
        expected = case["expected_metrics"]
        scores["metrics_match"] = bool(complete and row and _metric_match(
            _metric_values(row, expected, case.get("metric_aliases", {})), expected))
    if "expected_value" in case:
        row = _single_row(columns, records)
        values = [v for v in (row or {}).values() if type(v) in (int, float)]
        scores["numeric_match"] = bool(complete and len(values) == 1
                                       and _matches(values[0], case["expected_value"]))
        # SQL may leave the unit in a separate column or implicit in its filter.
        # Check stated units against the final answer's case-specific rubric.
    scores["sql_data_match"] = all(scores.values())
    return scores


def _sqlite_dialect_gap(turn):
    # Preserve the failed tool/answer scores while calling out syntax that
    # passed the production PostgreSQL parser but cannot run in SQLite.
    for step in turn.get("trace", []):
        if step["name"] != "execute_sql" or step["result"].get("error") != "query_rejected":
            continue
        query = step.get("args", {}).get("query", "")
        if not isinstance(query, str) or not re.search(r"\bFETCH\s+(?:FIRST|NEXT)\b", query, re.I):
            continue
        from tools.sql import _select
        try:
            validated = _select(query)
        except ValueError:
            continue
        if re.search(r"\bFETCH\s+(?:FIRST|NEXT)\b", validated, re.I):
            return True
    return False


def _visible_messages(turn):
    visible = {}
    k = 0
    for step in turn.get("trace", []):
        if step["name"] != "retrieve_conversations":
            continue
        for episode in step["result"].get("examples", []):
            for message in episode["messages"]:
                k += 1
                visible[k] = episode["conversation_id"], message
    return visible


def _valid_citation(citation, visible, corpus, case, timestamps):
    ref = citation.get("ref")
    actual = visible.get(ref) if type(ref) is int else None
    if not actual:
        return False
    cid, message = actual
    mid = citation.get("message_id", "")
    if (citation.get("conversation_id") != cid or mid != message["message_id"]
            or citation.get("quote") != message["text"]):
        return False
    for index, line in enumerate(corpus.get(cid, ()), 1):
        if mid == f"{cid}-M{index}":
            speaker, text = line.split(": ", 1)
            if text != message["text"] or message["is_from_me"] != (speaker == "Pharmacy"):
                return False
            try:
                stamp = datetime.fromisoformat(message["sent_at"])
                expected = timestamps.get(cid)
                if expected and stamp != datetime.fromisoformat(expected[index - 1]):
                    return False
                day = stamp.date()
            except (KeyError, ValueError, TypeError):
                return False
            return (("start" not in case or day >= date.fromisoformat(case["start"]))
                    and ("end" not in case or day <= date.fromisoformat(case["end"])))
    return False


def trace_scores(turn, case, corpus, *, timestamps=None):
    tools = turn["tools"]
    mode = case["mode"]
    response = turn.get("response", "")
    scores = dict(tool_match=tools == case["expected_tools"], mode_match=turn["mode"] == mode,
                  within_budget=len(tools) <= 2, completed=turn.get("status", "completed") == "completed",
                  tool_errors=sum("error" in step["result"] for step in turn.get("trace", [])))
    if "execute_sql" in case["expected_tools"]:
        scores.update(_sql_scores(turn, case))
        scores["sql_cited"] = "[SQL]" in response
        scores["sqlite_dialect_gap"] = _sqlite_dialect_gap(turn)
    scores["answer_checks_pass"] = bool(response.strip()) and all(
        re.search(pattern, response, re.I) for pattern in case.get("answer_checks", []))
    if case["reference_context_ids"]:
        citations = turn.get("citations", [])
        gold = set(case["reference_context_ids"])
        visible = _visible_messages(turn)
        valid = [citation for citation in citations
                 if _valid_citation(citation, visible, corpus, case, timestamps or {})]
        cited = {c["conversation_id"] for c in valid}
        scores["citation_recall"] = len(cited & gold) / len(gold)
        scores["citation_present"] = bool(citations)
        inline = {int(ref) for ref in re.findall(r"\[(\d+)\]", response)}
        scores["quotes_verified"] = bool(citations) and len(valid) == len(citations)
        scores["inline_citations_match"] = bool(inline) and inline == {c.get("ref") for c in citations}
        messages = {c["message_id"] for c in valid}
        scores["citation_sufficient"] = bool(scores["inline_citations_match"] and scores["quotes_verified"]
                                             and all(messages.intersection(group)
                                                     for group in case.get("reference_evidence", [])))
        if citations:
            scores["citation_precision"] = len(cited & gold) / len({c.get("conversation_id") for c in citations})
        scores["zero_hits"] = not bool(gold.intersection(turn["retrieved_context_ids"]))
        scores["faithfulness_eligible"] = bool(citations and turn.get("retrieved_contexts"))
        if turn.get("faithfulness") is not None:
            scores["faithfulness"] = turn["faithfulness"]
    return scores


def rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()]


def dataset():
    fixture = json.loads((HERE / "fixture.json").read_text(encoding="utf-8"))
    cases = rows(HERE / "golden_dataset.jsonl")
    keyed = {case["id"]: case for case in cases}
    if list(keyed) != [f"Q{i:02}" for i in range(1, 31)] or len(keyed) != len(cases):
        raise ValueError("Expected unique, ordered cases Q01–Q30")
    if len({case["user_input"] for case in cases}) != len(cases):
        raise ValueError("Duplicate buyer questions")
    for case in cases:
        mode = case["mode"]
        chats = case["reference_context_ids"]
        evidence = case.get("reference_evidence", [])
        if (mode not in ROUTES or case["expected_tools"] != ROUTES[mode]
                or len(chats) != len(set(chats)) or set(chats) - fixture["conversations"].keys()
                or bool(chats) != (mode in RANKED) or bool(evidence) != (mode in RANKED)):
            raise ValueError(f"Invalid route or evidence in {case['id']}")
        known_ids = {f"{cid}-M{index}" for cid in chats
                     for index in range(1, len(fixture["conversations"][cid]) + 1)}
        if any(not group or set(group) - known_ids for group in evidence):
            raise ValueError(f"Invalid message ID in {case['id']}")
    return fixture, keyed


def bm25_predictions():
    """Send only the question and dialogue to the lexical retriever."""
    from retrieval.lexical import LexicalIndex
    fixture, cases = dataset()
    texts = {key: "\n".join(lines) for key, lines in fixture["conversations"].items()}
    index = LexicalIndex(texts)
    for key, case in cases.items():
        if case["mode"] in RANKED:
            ids = index.rank(case["user_input"], set(texts))[:3]
            yield {"id": key, "retrieved_context_ids": ids}


async def evaluate(predictions, *, retrieval_only=False):
    """Score locally. Faithfulness is computed separately from the recorded tool inputs."""
    os.environ["RAGAS_DO_NOT_TRACK"] = "true"
    from ragas import SingleTurnSample
    from ragas.metrics import IDBasedContextPrecision, IDBasedContextRecall

    precision, recall = IDBasedContextPrecision(), IDBasedContextRecall()
    fixture, cases = dataset()
    corpus = fixture["conversations"]
    results = {}
    for turn in predictions:
        key = turn["id"]
        if key in results or key not in cases:
            raise ValueError(f"Duplicate or unknown case: {key}")
        case = cases[key]
        ids = turn["retrieved_context_ids"]
        if not isinstance(ids, list) or len(set(ids)) != len(ids) or set(ids) - corpus.keys():
            raise ValueError(f"Expected unique fixture conversation IDs for {key}")
        scores = results[key] = {}
        if not retrieval_only:
            if not isinstance(turn["response"], str) or not turn["response"].strip():
                raise ValueError(f"Missing answer for {key}")
            scores.update(trace_scores(turn, case, corpus, timestamps=fixture.get("message_timestamps")))
            scores["tool_attempts"] = len(turn["tools"])
            for field in ("latency", "tokens", "requests", "wait_seconds"):
                if field in turn:
                    scores[field] = turn[field]
        if case["mode"] in RANKED:
            sample = SingleTurnSample(retrieved_context_ids=ids,
                                      reference_context_ids=case["reference_context_ids"])
            scores["id_precision"] = await precision.single_turn_ascore(sample) if ids else 0.0
            scores["id_recall"] = await recall.single_turn_ascore(sample) if ids else 0.0
    if not results:
        raise ValueError("No predictions")
    metrics = {}
    for name in sorted(set().union(*results.values())):
        values = [r[name] for r in results.values() if name in r]
        metrics[name] = {"mean": mean(values), "n": len(values)}
        if name in ("latency", "tokens", "requests", "wait_seconds"):
            metrics[name].update(total=sum(values), median=median(values))
    eligible = {k for k, c in cases.items() if not retrieval_only or c["mode"] in RANKED}
    by_mode = {}
    for mode in ROUTES:
        intended = {key for key in eligible if cases[key]["mode"] == mode}
        scored = [results[key] for key in sorted(intended & results.keys())]
        if intended:
            by_mode[mode] = {"expected": len(intended), "submitted": len(scored)}
            if not retrieval_only:
                for metric in ("completed", "tool_match", "mode_match", "answer_checks_pass", "sql_data_match",
                               "sqlite_dialect_gap",
                               "citation_sufficient", "faithfulness_eligible", "faithfulness"):
                    if metric in ("faithfulness_eligible", "faithfulness") and mode in RANKED:
                        by_mode[mode][metric] = sum(
                            r.get(metric, False) if metric == "faithfulness_eligible" else metric in r for r in scored)
                    elif any(metric in r for r in scored):
                        by_mode[mode][metric] = sum(r.get(metric, False) for r in scored)
    return {"submitted": len(results), "missing": sorted(eligible - results.keys()),
            "metrics": metrics, "by_mode": by_mode, "cases": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--saved", action="store_true", help="Score local Phase 3 checkpoints")
    source.add_argument("--predictions", type=Path)
    source.add_argument("--bm25", action="store_true", help="Score up to three lexical hits per question")
    args = parser.parse_args()
    turns = bm25_predictions() if args.bm25 else saved_turns() if args.saved else rows(args.predictions)
    print(json.dumps(asyncio.run(evaluate(turns, retrieval_only=args.bm25)), indent=2, allow_nan=False))
