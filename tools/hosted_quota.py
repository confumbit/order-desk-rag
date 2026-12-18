"""Shared demo reservations. The dedicated login can access only one quota row."""
from contextlib import contextmanager
from datetime import datetime, timedelta
import os
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
from psycopg.types.json import Jsonb

from .quota import QuotaExceeded, _MODEL_LIMITS

PACIFIC = ZoneInfo("America/Los_Angeles")
LEASE_SECONDS = 120


def _ceiling(key, default):
    return max(1, min(default, int(os.environ.get(key, default))))


def _rollover(state, stamp):
    now = stamp.timestamp()
    day = stamp.astimezone(PACIFIC).date().isoformat()
    if state.get("day") != day:
        state.update(day=day, questions={}, attempts={})
    live = state.setdefault("live", {})
    for visitor, (_, expiry) in list(live.items()):
        if expiry <= now:
            del live[visitor]
    # Keep the last minute across midnight while resetting Pacific-day totals.
    for key in ("question_minute", "provider_minute"):
        for subject, events in list(state.setdefault(key, {}).items()):
            recent = [event for event in events if event[0] > now - 60]
            if recent:
                state[key][subject] = recent
            else:
                del state[key][subject]
    return now


def _begin(state, stamp, visitor, lease, *, meter_questions=True):
    now = _rollover(state, stamp)
    if visitor in state["live"] or len(state["live"]) >= _ceiling("DEMO_CONCURRENCY", 4):
        raise QuotaExceeded("Live request active", reason="in_flight")
    if not meter_questions:
        state["live"][visitor] = [lease, now + LEASE_SECONDS]
        return
    counts = state["questions"]
    local = stamp.astimezone(PACIFIC)
    midnight = datetime.combine(local.date() + timedelta(days=1), datetime.min.time(), PACIFIC)
    if (sum(counts.values()) >= _ceiling("DEMO_GLOBAL_DAILY", 100)
            or counts.get(visitor, 0) >= _ceiling("DEMO_VISITOR_DAILY", 10)):
        raise QuotaExceeded("Daily demo allowance", reason="daily_limit",
                            retry_after=max(1, int(midnight.timestamp() - now) + 1))
    recent = state["question_minute"].setdefault(visitor, [])
    if len(recent) >= _ceiling("DEMO_VISITOR_MINUTE", 3):
        raise QuotaExceeded("Rolling demo allowance", reason="minute_limit",
                            retry_after=max(1, int(recent[0][0] + 60 - now) + 1))
    counts[visitor] = counts.get(visitor, 0) + 1
    recent.append([now])
    state["live"][visitor] = [lease, now + LEASE_SECONDS]


def _finish(state, stamp, visitor, lease):
    _rollover(state, stamp)
    if state["live"].get(visitor, [None])[0] == lease:
        del state["live"][visitor]


def _reserve(state, stamp, model, tokens, units):
    now = _rollover(state, stamp)
    if state.get("cooldown", 0) > now:
        raise QuotaExceeded("Provider cooldown", reason="minute_limit",
                            retry_after=int(state["cooldown"] - now) + 1)
    model_until = state.get("model_cooldowns", {}).get(model, 0)
    if model_until > now:
        raise QuotaExceeded("Model cooldown active", reason="provider_limit",
                            retry_after=int(model_until - now) + 1, model_scoped=model != "embedding")
    rpm, tpm, rpd = _MODEL_LIMITS[model]
    daily = state["attempts"].get(model, 0)
    recent = state["provider_minute"].setdefault(model, [])
    if daily + units > rpd:
        raise QuotaExceeded("Provider demo allowance", reason="daily_limit", model_scoped=model != "embedding")
    if tokens > tpm:
        raise QuotaExceeded("Request exceeds allowance")
    retry = max(1, int(recent[0][0] + 60 - now) + 1) if recent else 1
    if sum(event[2] for event in recent) + units > rpm or sum(event[1] for event in recent) + tokens > tpm:
        raise QuotaExceeded("Rolling provider allowance", reason="minute_limit", retry_after=retry,
                            model_scoped=model != "embedding")
    recent.append([now, tokens, units])
    state["attempts"][model] = daily + units


class HostedQuota:
    def __init__(self, certificate):
        self.certificate = Path(certificate)

    @contextmanager
    def _lock(self):
        uri = os.environ["DEMO_QUOTA_DATABASE_URL"]
        parsed = urlsplit(uri)
        if (parsed.scheme not in ("postgresql", "postgres") or parsed.username != "rag_demo_quota"
                or not parsed.hostname or not parsed.hostname.endswith(".aivencloud.com")):
            raise ValueError("Unexpected hosted quota login")
        with psycopg.connect(uri, host=parsed.hostname, sslmode="verify-full",
                             sslrootcert=str(self.certificate), connect_timeout=4,
                             options="-c statement_timeout=3000 -c lock_timeout=2000") as db:
            state, stamp = db.execute(
                "SELECT state, clock_timestamp() FROM demo_limits.state WHERE singleton FOR UPDATE"
            ).fetchone()
            yield state, stamp
            db.execute("UPDATE demo_limits.state SET state = %s WHERE singleton", (Jsonb(state),))

    @contextmanager
    def question(self, visitor, *, meter_questions=True):
        lease = uuid4().hex
        with self._lock() as (state, stamp):
            _begin(state, stamp, visitor, lease, meter_questions=meter_questions)
        try:
            yield
        finally:
            with self._lock() as (state, stamp):
                _finish(state, stamp, visitor, lease)

    def reserve(self, tokens, *, embedding=False, model="generation", units=1, **_):
        with self._lock() as (state, stamp):
            _reserve(state, stamp, "embedding" if embedding else model, tokens, units)

    def cooldown(self, seconds=60, *, model=None):
        with self._lock() as (state, stamp):
            until = stamp.timestamp() + seconds
            if model is None:
                state["cooldown"] = max(state.get("cooldown", 0), until)
            else:
                models = state.setdefault("model_cooldowns", {})
                models[model] = max(models.get(model, 0), until)
