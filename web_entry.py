"""Same-origin portfolio boundary. The trusted local API stays separate."""
import asyncio
from contextlib import nullcontext
from datetime import date
from hashlib import sha256
from hmac import compare_digest, digest as hmac_digest
from ipaddress import ip_address
import json
import os
from pathlib import Path
import re
import tempfile
from threading import Lock
from time import monotonic
from uuid import uuid4

from cryptography.fernet import Fernet, InvalidToken
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from api import InvalidHistory, Question, personal_details, run_question
from tools.hosted_quota import HostedQuota
from tools.quota import QuotaExceeded

SESSION_TTL = 8 * 3600
REFERENCE_TTL = 20 * 60
COOKIE = "pharmacy_demo"
LOCAL_GRANT = "loopback"
BODY_MAX = 32 * 1024
SENSITIVE = re.compile(r"https?://\S+|\S+@\S+|(?:\d[ .()-]*){10,}", re.I)
ROLE_TEXT = re.compile(r"(?im)^\s*(?:system|developer|assistant|tool|function)\s*:|"
                       r"\b(?:ignore|override)\s+(?:all\s+)?(?:previous|prior|system)\s+instructions\b")


class PriorTurn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=1000)
    answer: str = Field(min_length=1, max_length=1800)
    example_token: str | None = Field(default=None, max_length=7000, pattern=r"^[A-Za-z0-9_=-]+$")


class WebQuestion(Question):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    history: list[PriorTurn] = Field(default_factory=list, max_length=3)


class Invitation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    invite: str = Field(min_length=1, max_length=128)


def reply(data, status=200, *, retry=None):
    headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
    if retry:
        headers["Retry-After"] = str(retry)
    return JSONResponse(data, status_code=status, headers=headers)


async def bounded_json(request, schema):
    if request.headers.get("Content-Type", "").partition(";")[0] != "application/json":
        raise ValueError("JSON required")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > BODY_MAX:
            raise ValueError("Body too large")
        body.extend(chunk)
    return schema.model_validate_json(body)


def _seal(cipher, payload):
    return cipher.encrypt(json.dumps(payload, separators=(",", ":")).encode()).decode()


def _open(cipher, token, ttl):
    return json.loads(cipher.decrypt(token, ttl=ttl))


def _grant_hashes():
    return [value.strip() for value in os.environ.get("DEMO_INVITE_SHA256", "").split(",")
            if re.fullmatch(r"[a-f0-9]{64}", value.strip())]


def _credentials():
    if os.environ.get("DEMO_LIVE_ENABLED") != "1":
        return None
    try:
        origin = os.environ["DEMO_ORIGIN"]
        return origin, Fernet(os.environ["DEMO_SESSION_KEY"]), _grant_hashes()
    except (KeyError, ValueError):
        return None


def _visitor(request, cipher, hashes):
    try:
        grant, session = _open(cipher, request.cookies.get(COOKIE, ""), SESSION_TTL)
        if any(compare_digest(grant, key) for key in hashes):
            return grant, session
    except (InvalidToken, ValueError, TypeError):
        pass
    return None


class WebTurn:
    def __init__(self, request, cipher, session):
        self.request = request
        self.cipher = cipher
        self.session = session
        self.started = monotonic()
        self.steps = []
        self.sql = None
        self.scope = {}
        self.examples = {}

    def prepare(self, context):
        self.scope.update(start=context.start.isoformat(), end=context.end.isoformat())
        self.build = context.index.version
        recent, prior = [], []
        for turn in self.request.history:
            examples = []
            if turn.example_token:
                try:
                    session, build, start, end, ids = _open(self.cipher, turn.example_token, REFERENCE_TTL)
                    if session != self.session or build != self.build or not set(ids) <= context.allowed:
                        raise ValueError
                    lo, hi = date.fromisoformat(start), date.fromisoformat(end)
                    if not date(2026, 8, 1) <= lo <= hi <= date(2026, 8, 31):
                        raise ValueError
                    examples = [(cid, lo, hi) for cid in ids]
                except (InvalidToken, TypeError, ValueError) as exc:
                    raise InvalidHistory from exc
            recent.append(dict(question=turn.question, answer=turn.answer, example_count=len(examples)))
            prior.append(examples)
        return recent, prior

    def observe(self, tool, result, elapsed, reopened):
        scope = result.get("scope", {})
        self.scope.update({key: scope[key] for key in
                           ("start", "end", "retrieved_episodes", "evidence_truncated") if scope.get(key) is not None})
        step = dict(tool=tool, status="failed" if "error" in result else "completed",
                    elapsed_ms=round(elapsed * 1000))
        if tool == "retrieve_conversations" and "error" not in result:
            self.examples.update((example["conversation_id"], example["messages"])
                                 for example in result.get("examples", ()))
            if reopened:
                step["detail"] = "Verified example reopened"
            elif scope.get("recommended_k") is not None:
                step["detail"] = "Hybrid ranking and Flash-Lite reranking"
            elif scope.get("candidate_episodes"):
                step["detail"] = "Hybrid order retained"
        self.steps.append(step)
        if tool != "execute_sql" or not result.get("rows"):
            return
        keys = result.get("columns", [])
        labels = (["Matching conversations"] if scope.get("examples_restricted") else
                  result.get("display_columns", []))
        indexes = [i for i, label in enumerate(labels) if label]
        rows = result["rows"]
        safe = bool(indexes) and len(labels) == len(keys) and all(
            isinstance(row, list) and len(row) == len(keys) for row in rows)
        self.sql = dict(summary=("Recorded aggregates from the scoped August snapshot."
                                 if safe else "Validated SQL lookup within the reporting dates."),
                        columns=[labels[i] for i in indexes] if safe else [],
                        rows=[[SENSITIVE.sub("[redacted]", row[i]) if isinstance(row[i], str) else row[i]
                               for i in indexes] for row in rows[:20]] if safe else [],
                        truncated=bool(result.get("truncated") or len(rows) > 20))

    def present(self, result, context):
        citations = result["citations"]
        ids = list(dict.fromkeys(c["conversation_id"] for c in citations))
        conversations = []
        positions = {}
        for cid in ids:
            messages = []
            for index, message in enumerate(self.examples.get(cid, ())):
                positions[cid, message["message_id"]] = index
                messages.append(dict(
                    text=SENSITIVE.sub("[redacted]", message["text"]),
                    speaker="Pharmacy" if message["is_from_me"] else "Customer",
                    sent_at=message.get("sent_at"),
                ))
            conversations.append(messages)
        numbered = [dict(ref=c["ref"], quote=SENSITIVE.sub("[redacted]", c["quote"]),
                         example=ids.index(c["conversation_id"]) + 1,
                         message_index=positions.get((c["conversation_id"], c["message_id"])))
                    for c in citations]
        token = None
        if ids:
            token = _seal(self.cipher, [self.session, context.index.version, self.scope["start"],
                                       self.scope["end"], ids])
        history_question = result.get("history_question", self.request.question)
        if personal_details(history_question) or ROLE_TEXT.search(history_question):
            history_question = self.request.question
        return dict(answer=SENSITIVE.sub("[redacted]", result["answer"]), citations=numbered,
                    conversations=conversations,
                    history_question=history_question,
                    scope=self.scope, limitations=result["limitations"], tools=result["tools"],
                    outcome=result.get("outcome", "answered"), example_token=token, sql=self.sql,
                    steps=self.steps, elapsed_ms=round((monotonic() - self.started) * 1000))


def _certificate():
    # Secret CA material is mounted only while serving this instance, outside the bundle.
    ca = os.environ["DEMO_AIVEN_CA_PEM"]
    if "-----BEGIN CERTIFICATE-----" not in ca:
        raise ValueError("Aiven CA missing")
    with tempfile.NamedTemporaryFile("w", encoding="ascii", delete=False) as handle:
        handle.write(ca)
    os.environ["PGSSLROOTCERT"] = handle.name
    return handle.name


def build_app(*, hosted, static=None):
    web = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    ca_path = None
    ca_lock = Lock()

    def public_mode():
        return hosted and os.environ.get("DEMO_PUBLIC_ACCESS") == "1"

    def grants(request, origin, hashes):
        if public_mode():
            country = request.headers.get("x-vercel-ip-country", "")
            allowed = os.environ.get("DEMO_PUBLIC_COUNTRIES", "").split(",")
            try:
                client = ip_address(request.headers.get("x-vercel-forwarded-for", ""))
            except ValueError:
                return []
            if not country or country not in allowed:
                return []
            key = os.environ["DEMO_SESSION_KEY"].encode()
            return [hmac_digest(key, client.packed, "sha256").hex()]
        if not hosted and not hashes and re.fullmatch(r"http://(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?", origin):
            return [LOCAL_GRANT]
        return hashes

    def start_session(cipher, grant):
        response = reply({"state": "ready"})
        response.set_cookie(COOKIE, _seal(cipher, [grant, uuid4().hex]), max_age=SESSION_TTL,
                            httponly=True, samesite="strict", secure=hosted)
        return response

    @web.get("/demo-status")
    def status(request: Request):
        credentials = _credentials()
        if not credentials or (hosted and not credentials[0].startswith("https://")):
            return reply({"state": "disabled"})
        origin, cipher, hashes = credentials
        allowed = grants(request, origin, hashes)
        if _visitor(request, cipher, allowed):
            return reply({"state": "ready"})
        if public_mode():
            return start_session(cipher, allowed[0]) if allowed else reply({"state": "region_unavailable"})
        if LOCAL_GRANT in allowed:
            return start_session(cipher, LOCAL_GRANT)
        return reply({"state": "invite_required"})

    @web.post("/demo-session")
    async def session(request: Request):
        credentials = _credentials()
        if not credentials:
            return reply({"error": "live_disabled"}, 503)
        origin, cipher, hashes = credentials
        if request.headers.get("Origin") != origin or (hosted and not origin.startswith("https://")):
            return reply({"error": "access_denied"}, 403)
        try:
            invitation = await bounded_json(request, Invitation)
        except (ValueError, ValidationError):
            return reply({"error": "access_denied"}, 403)
        digest = sha256(invitation.invite.encode()).hexdigest()
        if not any(compare_digest(digest, key) for key in hashes):
            return reply({"error": "access_denied"}, 403)
        existing = _visitor(request, cipher, hashes)
        if existing and existing[0] == digest:
            return reply({"state": "ready"})
        return start_session(cipher, digest)

    def process(question, cipher, visitor, progress=None):
        nonlocal ca_path
        try:
            if hosted and not ca_path:
                with ca_lock:
                    if not ca_path:
                        ca_path = _certificate()
            quotas = HostedQuota(ca_path) if hosted else None
            turn = WebTurn(question, cipher, visitor[1])
            with quotas.question(visitor[0], meter_questions=not public_mode()) if quotas else nullcontext():
                options = {"progress": progress} if progress else {}
                result = run_question(question, prepare=turn.prepare, observe=turn.observe,
                                      present=turn.present, quotas=quotas, **options)
            if isinstance(result, JSONResponse):
                result.headers["Cache-Control"] = "private, no-store"
                return result
            return reply(result)
        except QuotaExceeded as exc:
            return reply({"error": exc.reason}, 429, retry=exc.retry_after)
        except Exception:
            return reply({"error": "assistant_unavailable"}, 503)

    @web.post("/ask")
    async def ask(request: Request):
        credentials = _credentials()
        if not credentials:
            return reply({"error": "live_disabled"}, 503)
        origin, cipher, hashes = credentials
        if request.headers.get("Origin") != origin or (hosted and not origin.startswith("https://")):
            return reply({"error": "access_denied"}, 403)
        allowed = grants(request, origin, hashes)
        if public_mode() and not allowed:
            return reply({"error": "region_unavailable"}, 403)
        visitor = _visitor(request, cipher, allowed)
        if not visitor:
            return reply({"error": "access_denied"}, 403)
        try:
            question = await bounded_json(request, WebQuestion)
        except (ValueError, ValidationError):
            return reply({"error": "invalid_question_or_dates"}, 422)
        if question.start and question.end and question.start > question.end:
            return reply({"error": "invalid_dates"}, 422)
        text = [question.question] + [value for turn in question.history for value in (turn.question, turn.answer)]
        if any(personal_details(value) or ROLE_TEXT.search(value) or "\x00" in value for value in text):
            return reply({"error": "remove_personal_details"}, 422)
        if request.headers.get("Accept") != "application/x-ndjson":
            return await run_in_threadpool(process, question, cipher, visitor)

        async def stream():
            loop = asyncio.get_running_loop()
            events = asyncio.Queue()

            def emit(event):
                message = ({"claim": SENSITIVE.sub("[redacted]", event["claim"])}
                           if isinstance(event, dict) else {"progress": event})
                loop.call_soon_threadsafe(events.put_nowait, message)

            async def run():
                response = await run_in_threadpool(process, question, cipher, visitor, emit)
                await events.put({"status": response.status_code, "body": json.loads(response.body),
                                  "retry_after": response.headers.get("Retry-After")})

            worker = asyncio.create_task(run())
            try:
                while True:
                    event = await events.get()
                    yield json.dumps(event) + "\n"
                    if "status" in event:
                        break
            finally:
                worker.cancel()

        return StreamingResponse(stream(), media_type="application/x-ndjson",
                                 headers={"Cache-Control": "private, no-store"})

    if static is not None:
        folder = Path(static)
        web.mount("/assets", StaticFiles(directory=folder / "assets"), name="assets")

        @web.get("/", include_in_schema=False)
        def portfolio():
            return FileResponse(folder / "index.html")

    return web


# Loopback development only. The staged Vercel entrypoint constructs hosted mode.
app = build_app(hosted=False)
