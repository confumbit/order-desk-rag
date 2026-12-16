"""Offline synthetic replay. Supply actual predictions, never reference answers."""

import argparse
import asyncio
import json
import os
from pathlib import Path
from statistics import mean

HERE = Path(__file__).parent


def rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()]


def dataset():
    fixture = json.loads((HERE / "fixture.json").read_text(encoding="utf-8"))
    cases = rows(HERE / "golden_dataset.jsonl")
    return fixture, {case["id"]: case for case in cases}


def bm25_predictions():
    """Send only the question and dialogue to the lexical retriever."""
    from retrieval.lexical import LexicalIndex
    fixture, cases = dataset()
    texts = {key: "\n".join(lines) for key, lines in fixture["conversations"].items()}
    index = LexicalIndex(texts)
    for key, case in cases.items():
        if case["mode"] in ("search", "candidate"):
            ids = index.rank(case["user_input"], set(texts))[:3]
            yield {"id": key, "retrieved_context_ids": ids}


async def evaluate(predictions, *, judge=None, retrieval_only=False):
    """Score logged turns. Optional judge is a configured Ragas Faithfulness metric."""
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
            scores["tool_match"] = turn["tool"] == case["expected_tool"]
            scores["mode_match"] = turn["mode"] == case["mode"]
            if case["mode"] == "sql":
                scores["numeric_match"] = turn.get("value") == case["expected_value"]
            if case["mode"] == "exhaustive":
                checked = turn.get("completed_ids", [])
                scores["coverage_match"] = len(checked) == len(corpus) and set(checked) == set(corpus)
        if case["mode"] in ("search", "candidate"):
            sample = SingleTurnSample(retrieved_context_ids=ids,
                                      reference_context_ids=case["reference_context_ids"])
            scores["id_precision"] = await precision.single_turn_ascore(sample) if ids else 0.0
            scores["id_recall"] = await recall.single_turn_ascore(sample) if ids else 0.0
        if not retrieval_only and judge is not None and ids and case["mode"] in ("search", "candidate", "exhaustive"):
            # Only the actual passages supplied to the generator are valid judge inputs.
            contexts = turn["retrieved_contexts"]
            if contexts != ["\n".join(corpus[i]) for i in ids]:
                raise ValueError(f"Expected complete synthetic passages for {key}")
            result = await judge.ascore(user_input=case["user_input"], response=turn["response"],
                                        retrieved_contexts=contexts)
            scores["faithfulness"] = result.value
    if not results:
        raise ValueError("No predictions")
    metrics = {}
    for name in sorted(set().union(*results.values())):
        values = [r[name] for r in results.values() if name in r]
        metrics[name] = {"mean": mean(values), "n": len(values)}
    eligible = {k for k, c in cases.items() if not retrieval_only or c["mode"] in ("search", "candidate")}
    return {"submitted": len(results), "missing": sorted(eligible - results.keys()),
            "metrics": metrics, "cases": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--predictions", type=Path)
    source.add_argument("--bm25", action="store_true", help="Score up to three lexical hits per question")
    args = parser.parse_args()
    turns = bm25_predictions() if args.bm25 else rows(args.predictions)
    print(json.dumps(asyncio.run(evaluate(turns, retrieval_only=args.bm25)), indent=2, allow_nan=False))
