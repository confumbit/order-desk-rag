"""Replay synthetic questions through the real dispatcher and Gemini."""
import argparse
from dataclasses import replace
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic
from unittest.mock import patch

import api
from retrieval.query import MODEL, PREFIX, validate
from tools.gemini import Gemini
from tools.quota import QuotaExceeded, _read
from .ragas_eval import CACHE, dataset


ROOT = Path(__file__).resolve().parent.parent


def checkpoint_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_fingerprint():
    """Bind checkpoints to all evaluation inputs and the code that produces them."""
    sources = (
        ROOT / "api.py",
        *(ROOT / "evaluation" / name for name in
          ("fixture.json", "golden_dataset.jsonl", "fixture.py", "replay.py", "judge.py", "sql_context.py", "requirements.txt")),
        *(path for folder in ("retrieval", "tools") for path in sorted((ROOT / folder).glob("*.py"))
          if not path.name.startswith("test_")),
    )
    data = {path.relative_to(ROOT).as_posix(): checkpoint_digest(path) for path in sources}
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def load_checkpoint(path, fingerprint):
    record = json.loads(path.read_text(encoding="utf-8"))
    if record.get("fingerprint") != fingerprint:
        raise ValueError(f"Stale checkpoint {path.name}. Use a new evaluation cache directory.")
    return record


def save_checkpoint(path, record):
    with NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        temporary.write_text(json.dumps(record, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def remaining_attempts():
    return max(0, 150 - _read().get("evaluation_attempts", 0))


def vectors(fixture, questions):
    """Batch fixture texts and all questions without consulting their expected routes."""
    docs = {cid: "title: Pharmacy conversation | text: " + "\n".join(
        line.replace("Customer:", "customer:", 1).replace("Pharmacy:", "store:", 1)
        for line in lines) for cid, lines in fixture["conversations"].items()}
    inputs = {**docs, **{q: PREFIX + q for q in questions}}
    result = {}
    items = list(inputs.items())
    for pos in range(0, len(items), 15):
        batch = items[pos:pos + 15]
        requests = [dict(model="models/" + MODEL, outputDimensionality=768,
                         content={"parts": [{"text": text}]}) for _, text in batch]
        digest = hashlib.sha256(json.dumps(requests).encode()).hexdigest()
        path = CACHE / (digest + ".json")
        if not path.exists():
            model = Gemini(evaluation=True)
            data = model._post(MODEL + ":batchEmbedContents", {"requests": requests})
            values = [validate(e["values"]) for e in data["embeddings"]]
            if len(values) != len(batch):
                raise ValueError("Missing synthetic vectors")
            save_checkpoint(path, dict(vectors=values, requests=model.calls, tokens=model.tokens,
                                       wait_seconds=model.wait_seconds))
        saved = json.loads(path.read_text(encoding="utf-8"))
        values = saved["vectors"] if isinstance(saved, dict) else saved
        for (key, _), vector in zip(batch, values, strict=True):
            result[key] = vector
    return {cid: result[cid] for cid in docs}, {q: result[q] for q in questions}


def replay(base, question, embeddings, *, start=None, end=None):
    from .fixture import synthetic_sql

    model = Gemini(evaluation=True)
    model.vectors = embeddings.copy()
    ids, contexts, trace, proposed = [], [], [], []
    original = api.dispatch
    no_tool_mode = "unverified"

    first, last = min(a for a, _ in base.index.days.values()), max(b for _, b in base.index.days.values())
    request = api.Question(question=question, start=start or first, end=end or last)
    if not first <= request.start <= request.end <= last:
        raise ValueError("Replay dates fall outside fixture scope")
    context = replace(base, search_vectors=model.search_vectors, rerank=model.rerank,
                      start=request.start, end=request.end)

    def dispatch(ctx, name, args, **options):
        result = original(ctx, name, args, **options)
        trace.append(dict(name=name, args=args, result=result))
        ids.extend(e["conversation_id"] for e in result.get("examples", []))
        return result

    def turn(history, *, final):
        nonlocal no_tool_mode
        if len(history) > 1:
            content = history[-1]["parts"][0]["functionResponse"]["response"]
            if content.get("rows") and trace[-1]["name"] == "execute_sql":
                from .sql_context import sql_context
                contexts.append(sql_context(trace[-1]["args"]["query"], content, request.start, request.end))
            else:
                contexts.append(json.dumps(content, ensure_ascii=False))
        result = Gemini.turn(model, history, final=final)
        proposed.append([p["functionCall"]["name"] for p in result["parts"] if "functionCall" in p])
        if len(history) == 1 and not proposed[-1]:
            text = "".join(p.get("text", "") for p in result["parts"] if not p.get("thought")).strip()
            if text.startswith(("CLARIFY:", "UNSUPPORTED:")) and text.split(":", 1)[1].strip():
                no_tool_mode = text.split(":", 1)[0].lower()
        return result

    model.turn = turn
    started = monotonic()
    error = None
    with patch("tools.execute_sql", synthetic_sql), patch("api.dispatch", dispatch):
        try:
            output = api.answer(request, context, model)
        except (QuotaExceeded, OSError, RuntimeError, KeyError, ValueError) as exc:
            error = type(exc).__name__
            output = dict(answer="Replay interrupted.", citations=[], limitations=[],
                          tools=[step["name"] for step in trace], scope={})
    tools = output["tools"]
    if "retrieve_conversations" in tools:
        mode = "combined" if "execute_sql" in tools else "search"
    else:
        mode = "sql" if tools else no_tool_mode
    return dict(response=output["answer"], tools=tools, proposed_tools=proposed, mode=mode, trace=trace,
                status="failed" if error else "completed", error=error,
                retrieved_context_ids=list(dict.fromkeys(ids)), retrieved_contexts=contexts,
                citations=output["citations"], scope=output["scope"], limitations=output["limitations"],
                start=request.start.isoformat(), end=request.end.isoformat(),
                tokens=model.tokens, requests=model.calls, wait_seconds=round(model.wait_seconds, 2),
                latency=round(monotonic() - started - model.wait_seconds, 2))


def run(selected=()):
    from .fixture import synthetic_context

    fixture, cases = dataset()
    if set(selected) - cases.keys():
        raise ValueError("Unknown synthetic case ID")
    fingerprint = run_fingerprint()
    pending = []
    for key, case in cases.items():
        path = CACHE / f"{key}.json"
        previous = load_checkpoint(path, fingerprint) if path.exists() else None
        if selected and key not in selected:
            continue
        if previous is None or previous["status"] != "completed":
            pending.append((key, case, path, previous))
    print(f"{len(pending)} cases pending, {remaining_attempts()} evaluation attempts remaining.", flush=True)
    if not pending or not remaining_attempts():
        return
    CACHE.mkdir(parents=True, exist_ok=True)
    try:
        docs, questions = vectors(fixture, [c["user_input"] for c in cases.values()])
    except QuotaExceeded as exc:
        print(f"Embedding paused: {exc}", flush=True)
        return
    base = synthetic_context(docs)
    for key, case, path, previous in pending:
        if not remaining_attempts():
            break
        result = replay(base, case["user_input"], questions, start=case.get("start"), end=case.get("end"))
        if previous:
            previous_attempt = {field: previous[field] for field in ("error", "requests", "tokens", "wait_seconds", "latency")}
            result["earlier_attempts"] = [*previous.get("earlier_attempts", []), previous_attempt]
        save_checkpoint(path, dict(id=key, fingerprint=fingerprint, **result))
        print(key, result["status"], result["mode"], result["requests"], len(result["citations"]), flush=True)
        if result["error"] == "QuotaExceeded":
            break
    print(f"{remaining_attempts()} evaluation attempts remaining.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", action="append", default=[], help="Replay a specific case ID. May be repeated.")
    run(parser.parse_args().case)
