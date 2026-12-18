"""Persistent local Gemini attempt limits."""

import json
import os
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

STATE_PATH = Path(__file__).resolve().parents[1] / "data" / "local" / "gemini-quota.json"
_LOCK = threading.Lock()


class QuotaExceeded(RuntimeError):
    """The local Gemini allowance is exhausted or cooling down."""

    def __init__(self, message="", *, reason="request_budget_reached", retry_after=None, model_scoped=False):
        super().__init__(message)
        self.reason = reason
        self.retry_after = retry_after
        self.model_scoped = model_scoped


def _pacific_day(timestamp: float):
    return datetime.fromtimestamp(timestamp, ZoneInfo("America/Los_Angeles")).date()


@contextmanager
def _state_lock():
    # Lock a separate stable file so replacing the state does not release the lock.
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK, STATE_PATH.with_suffix(".lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)


def _read():
    if not STATE_PATH.exists():
        return {"events": [], "until": 0, "evaluation_attempts": 0}
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def _write(state):
    temporary = STATE_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(state), encoding="utf-8")
    os.replace(temporary, STATE_PATH)


_MODEL_LIMITS = {
    "generation": (10, 200_000, 350),  # Gemini 3.1 Flash-Lite, including existing events
    "gemini-3.5-flash-lite": (12, 200_000, 400),
    "gemini-3.8-flash": (4, 200_000, 20),
    "gemini-3.6-flash": (4, 200_000, 20),
    "embedding": (60, 20_000, 800),
}


def reserve(tokens: int, *, embedding: bool = False, evaluation: bool = False,
            model: str = "generation", units: int = 1, evaluation_run: str | None = None) -> None:
    """Reserve an attempt before sending. Evaluation waits only for minute capacity."""
    if type(tokens) is not int or tokens < 0:
        raise ValueError("Token estimate must be a nonnegative integer")
    if embedding:
        model = "embedding"
    if model not in _MODEL_LIMITS:
        raise ValueError("No quota configured for this model")
    rpm, tpm, rpd = _MODEL_LIMITS[model]
    if type(units) is not int or not 1 <= units <= rpm or (not embedding and units != 1):
        raise ValueError("Invalid request count")
    if tokens > tpm:
        raise QuotaExceeded("Gemini request exceeds token limit")
    while True:
        with _state_lock():
            now = time.time()
            state = _read()
            if now < state["until"]:
                raise QuotaExceeded("Gemini cooldown active")
            if now < state.get("model_cooldowns", {}).get(model, 0):
                raise QuotaExceeded("Model cooldown active", model_scoped=not embedding)
            run_attempts = state.setdefault("evaluation_runs", {}) if evaluation_run else {}
            attempts = (run_attempts.get(evaluation_run, 0) if evaluation_run
                        else state.get("evaluation_attempts", 0))
            if evaluation and attempts >= (100 if evaluation_run else 150):
                raise QuotaExceeded("Gemini evaluation attempt limit reached")
            day = _pacific_day(now)
            events = [
                event for event in state["events"]
                if event[0] > now - 60 or _pacific_day(event[0]) >= day
            ]
            # Legacy entries contain only timestamp and tokens. Charge both models.
            relevant = [event for event in events if len(event) < 3 or event[2] == model]
            recent = [event for event in relevant if event[0] > now - 60]
            daily = sum(_pacific_day(event[0]) == day for event in relevant)
            if embedding:
                offset = state.get("embedding_offsets", {}).get(str(day), 0)
                if daily + offset + units > 970:
                    raise QuotaExceeded("Embedding project headroom exhausted")
            if daily + units > rpd:
                raise QuotaExceeded("Gemini daily limit reached", reason="daily_limit", model_scoped=not embedding)
            if len(recent) + units <= rpm and sum(event[1] for event in recent) + tokens <= tpm:
                # Charge batch items individually while counting the body estimate once.
                state["events"] = events + [[now, tokens, model]] + [[now, 0, model]] * (units - 1)
                if evaluation_run and evaluation:
                    run_attempts[evaluation_run] = attempts + 1
                elif evaluation:
                    state["evaluation_attempts"] = attempts + 1
                _write(state)
                return
            if not evaluation:
                raise QuotaExceeded("Gemini rolling limit reached", reason="minute_limit", model_scoped=not embedding)
            wait = max(0.01, min(event[0] for event in recent) + 60 - now)
        time.sleep(wait)


def cooldown(seconds=60, *, model=None) -> None:
    """Block attempts for at least 60 seconds after a rate-limit response."""
    with _state_lock():
        state = _read()
        until = time.time() + seconds
        if model is None:
            state["until"] = max(state["until"], until)
        else:
            models = state.setdefault("model_cooldowns", {})
            models[model] = max(models.get(model, 0), until)
        _write(state)
