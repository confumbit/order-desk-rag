"""Two tool declarations and one dispatcher. No model calls at import time."""

from dataclasses import dataclass, field
from datetime import date
from typing import Callable

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from retrieval.search import SearchIndex
from .conversations import retrieve_conversations
from .quota import QuotaExceeded
from .sql import execute_sql, sql_description


@dataclass(frozen=True, kw_only=True)
class ToolContext:
    """Trusted host inputs. Construct a new context for each question."""

    db: object | None = None
    analytics_db: object | None = None
    allowed: frozenset[str]
    index: SearchIndex | None = None
    start: date | None = None
    end: date | None = None
    embed: Callable | None = None
    search_vectors: Callable | None = None
    rerank: Callable | None = None
    # Never carry evidence into a new question, including dataclasses.replace().
    examples: set[str] = field(default_factory=set, init=False, repr=False, compare=False)
    selected_chats: set[str] = field(default_factory=set, init=False, repr=False, compare=False)

    def __post_init__(self):
        if not isinstance(self.allowed, (set, frozenset)) or not all(
                isinstance(k, str) and k for k in self.allowed):
            raise ValueError("An explicit set of allowed conversations is required")
        object.__setattr__(self, "allowed", frozenset(self.allowed))
        self.selected_chats.update(self.allowed)
        if any(d is not None and type(d) is not date for d in (self.start, self.end)):
            raise ValueError("Use calendar dates")
        if self.start and self.end and self.start > self.end:
            raise ValueError("Invalid date range")


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class SQL(Arguments):
    query: str = Field(min_length=1, max_length=4000)


class Search(Arguments):
    query: str = Field(min_length=1, max_length=1000, description="Copy the original buyer question")
    medicine_phrases: list[str] = Field(default_factory=list, max_length=5,
                                       description="Medicine phrases copied verbatim from the buyer question or product names in the preceding SQL result")
    limit: int | None = Field(default=None, ge=1, le=50, description=(
        "Omit unless the buyer explicitly requests a number of examples. "
        "This caps the number chosen after reading the candidates."))
    conversation_ids: list[str] = Field(default_factory=list, max_length=10,
                                         description="Use only chat aliases returned in earlier examples")

_TOOLS = {"execute_sql": SQL, "retrieve_conversations": Search}


def declarations(*, follow_up=False):
    """Expose only the tools and relations available at this stage."""
    descriptions = {"execute_sql": sql_description(),
                    "retrieve_conversations": "Find cited WhatsApp examples and dialogue in the current scope. "
                    "Use for reasons, reactions and follow-ups. SQL-selected chats are applied automatically. "
                    "Only returned chat aliases may be reopened. Examples cannot establish totals."}
    search = Search.model_json_schema()
    if not follow_up:
        search["properties"].pop("conversation_ids")
    return [{"functionDeclarations": [
        {"name": name, "description": description,
         "parametersJsonSchema": search if name == "retrieve_conversations" else SQL.model_json_schema()}
        for name, description in descriptions.items()
    ]}]


def dispatch(context: ToolContext, name: str, arguments: dict, *, sql_terms=(), expansions=()) -> dict:
    """Accept only model arguments. Never return DB errors, prompts or tracebacks."""
    if not isinstance(name, str) or name not in _TOOLS:
        return {"error": "unknown_tool"}
    try:
        args = _TOOLS[name].model_validate(arguments)
    except ValidationError:
        return {"error": "invalid_arguments"}
    if name == "retrieve_conversations" and any(
            not phrase or (phrase not in args.query and phrase not in sql_terms)
            for phrase in args.medicine_phrases):
        return {"error": "invalid_arguments"}
    try:
        if name == "execute_sql":
            if context.analytics_db is None:
                return {"error": "analytics_unavailable"}
            return execute_sql(context.analytics_db, args.query, allowed=context.allowed,
                               start=context.start, end=context.end, selected_chats=context.selected_chats)
        if context.db is None:
            return {"error": "retrieval_unavailable"}
        return retrieve_conversations(context, args.query, args.limit, args.conversation_ids,
                                      medicine_phrases=args.medicine_phrases, expansions=expansions)
    except QuotaExceeded:
        raise
    except ValueError:
        return {"error": "query_rejected" if name == "execute_sql" else "invalid_evidence"}
    except Exception:
        return {"error": "tool_unavailable"}
