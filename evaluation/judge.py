"""Ragas faithfulness with an injected, budgeted structured generator."""

import asyncio
import json
import math
import os

os.environ["RAGAS_DO_NOT_TRACK"] = "true"
from collections import Counter

from ragas.llms.base import InstructorBaseRagasLLM
from ragas.metrics.collections import Faithfulness
from tools.sql import CHAT_DEFINITIONS


class _Generator(InstructorBaseRagasLLM):
    def __init__(self, generate):
        self.callback = generate
        self.claims = None

    def generate(self, prompt, response_model):
        raise NotImplementedError

    async def agenerate(self, prompt, output_model):
        result = output_model.model_validate(
            self.callback(prompt, output_model.model_json_schema())
        )
        if result.statements and isinstance(result.statements[0], str):
            self.claims = result.statements
        elif self.claims is not None:
            if Counter(s.statement for s in result.statements) != Counter(self.claims):
                raise ValueError("Faithfulness verdicts do not match claims")
            if any(s.verdict not in (0, 1) for s in result.statements):
                raise ValueError("Invalid faithfulness verdict")
        return result


async def faithfulness(generate, question, response, contexts):
    """Return a Ragas score, or None when the answer contains no claims."""
    result = await Faithfulness(llm=_Generator(generate)).ascore(
        user_input=question, response=response,
        retrieved_contexts=[*contexts, "Interpretation only, not observed events: " + CHAT_DEFINITIONS]
    )
    return None if math.isnan(result.value) else result.value


async def run():
    """Judge only completed synthetic chat answers against the actual tool payloads."""
    from .ragas_eval import CACHE, dataset
    from .replay import (checkpoint_digest, load_checkpoint, remaining_attempts, run_fingerprint,
                         save_checkpoint)
    from tools.gemini import Gemini, JUDGE_MODEL
    from tools.quota import QuotaExceeded

    fingerprint = run_fingerprint()
    eligible = scored = 0
    paused = False
    for key, case in dataset()[1].items():
        source = CACHE / f"{key}.json"
        target = CACHE / f"{key}.judge.json"
        if not source.exists() or not case["reference_context_ids"]:
            continue
        turn = load_checkpoint(source, fingerprint)
        if turn["status"] != "completed" or not turn["citations"] or not turn["retrieved_contexts"]:
            continue
        eligible += 1
        digest = checkpoint_digest(source)
        if target.exists():
            saved = load_checkpoint(target, fingerprint)
            if saved.get("source_digest") != digest:
                raise ValueError(f"Judge checkpoint disagrees with replay for {key}")
            if saved.get("status") == "completed":
                scored += saved["faithfulness"] is not None
                continue
        if paused or not remaining_attempts():
            continue
        client = Gemini(evaluation=True, model=JUDGE_MODEL)

        def generate(prompt, schema):
            content = client._generate([{"role": "user", "parts": [{"text": prompt}]}],
                                       generationConfig={"temperature": 0, "maxOutputTokens": 4096,
                                                         "responseMimeType": "application/json",
                                                         "responseJsonSchema": schema,
                                                         "thinkingConfig": {"thinkingLevel": "minimal"}})
            return json.loads("".join(p["text"] for p in content["parts"] if not p.get("thought")))

        try:
            score = await faithfulness(generate, case["user_input"], turn["response"], turn["retrieved_contexts"])
            result = dict(faithfulness=score, status="completed")
            scored += score is not None
        except (ValueError, KeyError, OSError, RuntimeError) as exc:
            result = dict(faithfulness=None, status="failed", error=type(exc).__name__)
        result.update(requests=client.calls, tokens=client.tokens, wait_seconds=client.wait_seconds,
                      fingerprint=fingerprint, source_digest=digest)
        save_checkpoint(target, result)
        print(key, result["status"], result["faithfulness"], result["requests"], flush=True)
        if result.get("error") == QuotaExceeded.__name__:
            paused = True
    print(f"Scored {scored}/{eligible} eligible completed cited answers.", flush=True)


if __name__ == "__main__":
    asyncio.run(run())
