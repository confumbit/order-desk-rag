"""One synchronous question, one trusted scope, at most two sequential tool calls."""
from dataclasses import replace
from datetime import date
import json
import logging
import re
from time import monotonic

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from retrieval.database import connect, setting
from retrieval.search import SearchIndex
from tools import ToolContext, dispatch
from tools.gemini import Gemini, HOSTED_GENERATION_MODELS, TemporaryProviderError
from tools.quota import QuotaExceeded
from tools.sql import query_shape

logger = logging.getLogger(__name__)

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=1000)
    start: date | None = None
    end: date | None = None


def personal_details(text):
    return re.search(r"@|(?:\d[ .()-]*){10,}|https?://", text, re.I)


def _public_scope(scope):
    """Search permissions and pool sizes don't establish topical relevance."""
    return {k: v for k, v in scope.items() if k not in ("allowed_episodes", "eligible_episodes")}


def _evidence(result, references, aliases):
    """Send evidence and coverage, keeping display notes and processing details local."""
    def cite(cid, mid, text):
        references.append(dict(conversation_id=cid, message_id=mid, quote=text))
        return f"[{len(references)}]"

    if "examples" in result:
        examples = []
        for e in result["examples"]:
            cid = e["conversation_id"]
            alias = f"chat{len(aliases) + 1}"
            aliases[alias] = cid
            messages = [dict(ref=cite(cid, m["message_id"], m["text"]), text=m["text"],
                             speaker="pharmacy" if m["is_from_me"] else "customer", time=m["sent_at"])
                        for m in e["messages"]]
            medicines = [dict(phrase=m["raw_phrase"], sku=m["item_code"]) for m in e["mentions"]]
            examples.append(dict(conversation_id=alias, messages=messages,
                                 medicines=medicines, truncated=e["truncated"]))
        scope = {key: result["scope"][key] for key in
                 ("start", "end", "retrieved_episodes", "evidence_truncated") if key in result["scope"]}
        return dict(scope=scope, examples=examples)
    payload = {k: result[k] for k in ("columns", "rows", "truncated") if k in result}
    if "scope" in result:
        payload["scope"] = _public_scope(result["scope"])
    return payload


def _check_citations(text, references, sql_used, *, partial=False):
    text = re.sub(r"\[(\d+(?:\s*,\s*\d+)+)\]",
                  lambda m: " ".join(f"[{i}]" for i in re.findall(r"\d+", m[1])), text)
    refs = list(dict.fromkeys(int(i) for i in re.findall(r"\[(\d+)\]", text)))
    # A mixed answer can cite SQL and chat in different claims. Require both
    # sources across the final answer, and at least one valid source per preview.
    problem = None
    if any(i < 1 or i > len(references) for i in refs):
        problem = "Invalid citation."
    elif references and not refs and not partial:
        problem = "Missing message citation."
    elif ("[SQL]" in text and not sql_used) or (sql_used and "[SQL]" not in text and not partial):
        problem = "SQL citation mismatch."
    elif not text or (partial and not refs and "[SQL]" not in text):
        problem = "Empty answer."
    return text, refs, problem


def answer(request, context, model, *, recent=(), prior_examples=(), observe=None, trace=None):
    if context.index and hasattr(model, "medicine"):
        model.medicine = context.index.medicine
    question = request.question
    initial = request.model_dump(mode="json", exclude_none=True)
    if recent:
        initial["recent_turns"] = recent
    history = [{"role": "user", "parts": [{"text": json.dumps(initial)}]}]
    calls, seen, references, aliases = [], set(), [], {}
    scope, warnings = {}, []
    sql_used = False
    sql_terms = set()

    def response(text, citations=(), *, outcome="incomplete"):
        if trace is not None:
            trace["outcome"] = outcome
        result = dict(answer=text, citations=list(citations), scope=_public_scope(scope),
                      limitations=warnings, tools=calls)
        if observe is not None:
            result["outcome"] = outcome
            if recent and isinstance(model, GeminiEngine) and outcome in ("answered", "clarify"):
                result["history_question"] = model.effective_question(question)
        return result

    if isinstance(model, GeminiEngine) and model.progress is not None and not model.evaluation:
        def preview(line):
            text, _, problem = _check_citations(line, references, sql_used, partial=True)
            if not problem:
                model.progress({"claim": text})
        model.preview = preview

    for round_number in range(3):
        turn = model.turn(history, final=round_number == 2)
        parts = turn["parts"]
        actions = [p["functionCall"] for p in parts if "functionCall" in p]
        if not actions:
            text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
            if not calls:
                if text.startswith(("CLARIFY:", "UNSUPPORTED:")):
                    label, reply_text = text.split(":", 1)
                    return response(reply_text.strip(), outcome=label.lower())
                return response("Please specify a sales metric or a question about the conversations.")
            if text == "NO_EVIDENCE":
                if trace is not None:
                    trace["reason"] = "claims_rejected" if trace.get("claims") else "no_claims"
                return response("No supporting evidence was found in the reviewed scope.")
            text, refs, problem = _check_citations(text, references, sql_used)
            if problem:
                if trace is not None:
                    trace["reason"] = problem
                warnings.append(problem)
                return response("I couldn't verify the answer's citations. Try asking for one figure or a specific example.")
            return response(text, [dict(ref=i, **references[i - 1]) for i in refs], outcome="answered")

        if len(actions) != 1 or round_number == 2:
            return response("I couldn't finish within the two-call limit. Ask about sales and customer conversations separately.")
        if round_number == 0 and isinstance(model, GeminiEngine) and (dates := (model.plan or {}).get("dates")):
            context = replace(context, start=dates[0], end=dates[1])
        action = actions[0]
        name, args = action["name"], dict(action.get("args", {}))
        expansions = ()
        if name == "retrieve_conversations":
            expansions = args.pop("expansions", ())
            args["query"] = model.effective_question(question) if isinstance(model, GeminiEngine) else question
            reference = model.prior_example() if isinstance(model, GeminiEngine) else None
            if reference is not None:
                turn_index, display_index = reference
                cid = (prior_examples[turn_index][display_index]
                       if 0 <= turn_index < len(prior_examples)
                       and 0 <= display_index < len(prior_examples[turn_index]) else None)
                if cid is None:
                    return response("That prior example is unavailable. Please start a new search.")
                if isinstance(cid, tuple):
                    cid, prior_start, prior_end = cid
                    if not prior_start <= context.start <= context.end <= prior_end:
                        return response("That example isn't available for these dates. Please start a new search.")
                context.examples.add(cid)
                args["conversation_ids"] = [cid]
            elif isinstance(args.get("conversation_ids"), list):
                args["conversation_ids"] = [aliases.get(a, "") if isinstance(a, str) else ""
                                            for a in args["conversation_ids"]]
        key = (name, json.dumps(args, sort_keys=True))
        if key in seen:
            return response("I stopped a repeated request. Please narrow the question.")
        seen.add(key)
        calls.append(name)
        if trace is not None:
            step = dict(tool=name if name in ("execute_sql", "retrieve_conversations") else "unknown",
                        start=str(context.start), end=str(context.end))
            trace["steps"].append(step)
            if name == "execute_sql":
                step.update(query_shape(args.get("query")))
        started = monotonic()
        result = dispatch(context, name, args, sql_terms=sql_terms, expansions=expansions)
        row_count = len(result.get("rows", []))
        verified_lookup = (name == "execute_sql" and isinstance(model, GeminiEngine)
                           and bool(model.checked_products))
        if verified_lookup and "error" not in result:
            result = model.product_result(result)
        if trace is not None:
            step.update(ms=round((monotonic() - started) * 1000), truncated=bool(result.get("truncated")))
            if "error" in result:
                trace["reason"] = result["error"]
            elif name == "execute_sql":
                step["rows"] = row_count
                step["all_null"] = bool(result["rows"]) and all(
                    value is None for row in result["rows"] for value in row)
            else:
                step["examples"] = len(result.get("examples", []))
        if observe is not None:
            observe(name, result, monotonic() - started, bool(args.get("conversation_ids")))
        if "error" in result:
            reason = result["error"]
            logger.warning("Lookup failed tool=%s reason=%s", name if name in
                           ("execute_sql", "retrieve_conversations") else "unknown",
                           reason if reason in ("invalid_arguments", "query_rejected", "invalid_evidence",
                                                "analytics_unavailable", "retrieval_unavailable",
                                                "tool_unavailable") else "other")
            if reason in ("analytics_unavailable", "retrieval_unavailable", "tool_unavailable"):
                return response("The records lookup was interrupted. Please retry the same question.")
            if name == "execute_sql":
                return response("I couldn't verify the figures from the records. Retry the question or ask for one measure, "
                                "such as total net sales in August.")
            return response("I couldn't verify the conversation search. Try asking about one product or one topic.")
        scope = result.get("scope", scope)
        if name == "execute_sql":
            for i, column in enumerate(result.get("columns", ())):
                if column in ("canonical_name", "product_name", "item_name", "normalized_name"):
                    sql_terms.update(row[i] for row in result["rows"] if isinstance(row[i], str))
        if result.get("truncated"):
            warnings.append("The SQL result was truncated.")
        if (name == "execute_sql" and not verified_lookup and
                (result.get("rows") == [] or (result.get("rows") and all(
                    value is None for row in result["rows"] for value in row)))):
            if trace is not None:
                trace["reason"] = "empty_sql"
            return response("No records matched this lookup. I couldn't verify a zero total. "
                            "Try a more specific product name or a different date range.")
        if not sql_used and not references and result.get("examples") == []:
            if trace is not None:
                trace["reason"] = "empty_search"
            return response("No supporting evidence was found in the reviewed scope.")
        sql_used |= name == "execute_sql" and (bool(result.get("rows")) or verified_lookup)
        reply = dict(name=name, response=_evidence(result, references, aliases))
        if action.get("id"):
            reply["id"] = action["id"]
        # Preserve every model part, including Gemini thought signatures.
        history.extend([turn, {"role": "user", "parts": [{"functionResponse": reply}]}])


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse({"error": "invalid_question_or_dates"}, status_code=422)


@app.post("/ask")
def ask(request: Question):
    return run_question(request)


# Keep type checks independent of the constructor patched by offline endpoint tests.
GeminiEngine = Gemini


def run_question(request, *, prepare=None, observe=None, present=None, hosted=False, progress=None):
    trace = dict(event="demo_question", attempts=[], steps=[]) if hosted else None
    started = monotonic()
    result = None
    try:
        result = _run_question(request, prepare, observe, present, hosted, progress, trace)
        return result
    finally:
        if trace is not None:
            try:
                if isinstance(result, JSONResponse):
                    trace.update(status=result.status_code, outcome="error", reason=json.loads(result.body)["error"])
                trace["elapsed_ms"] = round((monotonic() - started) * 1000)
                # One request-scoped stdout record, including HTTP 200 abstentions.
                print(json.dumps(trace, separators=(",", ":")), flush=True)
            except Exception:
                logger.warning("Demo diagnostic unavailable")


def _run_question(request, prepare, observe, present, hosted, progress, trace):
    if request.start and request.end and request.start > request.end:
        return JSONResponse({"error": "invalid_dates"}, status_code=422)
    if personal_details(request.question):
        return JSONResponse({"error": "remove_personal_details"}, status_code=422)
    stage = "configuration"
    try:
        approved = setting("GEMINI_REVIEWED_BUILD")
        if not approved:
            return JSONResponse({"error": "reviewed_data_access_disabled"}, status_code=503)
        model = Gemini()
        if progress is not None:
            model.progress = progress
        if hosted:
            model.trace = trace
            selected_model = setting("DEMO_GENERATION_MODEL")
            if selected_model:
                if selected_model not in HOSTED_GENERATION_MODELS:
                    return JSONResponse({"error": "assistant_unavailable"}, status_code=503)
                model.model = selected_model
            model.quotas = None  # Hosted requests rely on Gemini’s provider limits.
        stage = "database"
        with connect() as db, connect("analytics") as analytics:
            stage = "snapshot"
            index = SearchIndex.load(db)
            if index.version != approved:
                return JSONResponse({"error": "unapproved_build"}, status_code=503)
            first = min(lo for lo, _ in index.days.values())
            last = max(hi for _, hi in index.days.values())
            if first < date(2026, 8, 1) or last > date(2026, 8, 31):
                return JSONResponse({"error": "unapproved_build"}, status_code=503)
            start, end = request.start or first, request.end or last
            if not first <= start <= end <= last:
                return JSONResponse({"error": "outside_available_dates"}, status_code=422)
            context = ToolContext(db=db, analytics_db=analytics, index=index, allowed=set(index.days),
                                  start=start, end=end, search_vectors=model.search_vectors,
                                  rerank=model.rerank)
            recent, prior = prepare(context) if prepare else ((), ())
            if trace is not None:
                trace["history_turns"] = len(recent)
            stage = "answer"
            result = answer(Question(question=request.question, start=start, end=end), context, model,
                            recent=recent, prior_examples=prior, observe=observe, trace=trace)
            stage = "presentation"
            return present(result, context) if present else result
    except QuotaExceeded as exc:
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else {}
        return JSONResponse({"error": exc.reason}, status_code=503 if exc.reason == "assistant_timeout" else 429,
                            headers=headers)
    except InvalidHistory:
        return JSONResponse({"error": "invalid_history_reference"}, status_code=422)
    except Exception as exc:
        if trace is not None:
            trace.update(failed_stage=model.stage if stage == "answer" and isinstance(model, GeminiEngine)
                         else stage, exception=type(exc).__name__)
        logger.error("Question failed stage=%s exception=%s",
                     model.stage if stage == "answer" and isinstance(model, GeminiEngine) else stage,
                     type(exc).__name__)
        if isinstance(exc, TemporaryProviderError):
            reason = "provider_unavailable"
        elif stage in ("database", "snapshot"):
            reason = "records_unavailable"
        elif stage == "answer" and isinstance(exc, (json.JSONDecodeError, KeyError, IndexError)):
            reason = "invalid_response"
        else:
            reason = "assistant_unavailable"
        return JSONResponse({"error": reason}, status_code=503)


class InvalidHistory(ValueError):
    """Invalid or inaccessible prior-turn evidence."""
