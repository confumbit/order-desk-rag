"""Ranked examples over reviewed evidence."""
import hashlib
import re
from zoneinfo import ZoneInfo

from retrieval.search import SearchIndex

_STORE_TIME = ZoneInfo("Asia/Kolkata")


def _messages(context, index, cid):
    for message in index.citations(cid, allowed=context.allowed)["messages"]:
        stamp = message["sent_at"]
        if stamp.tzinfo is None:
            raise ValueError("Missing time zone")
        day = stamp.astimezone(_STORE_TIME).date()
        if (context.start and day < context.start) or (context.end and day > context.end):
            continue
        yield message


def _evidence(context, index, ids):
    """Attach mentions only when their entire evidence is visible in the result."""
    episodes = {}
    visible = {}
    for cid in ids:
        messages = [{**message, "sent_at": message["sent_at"].isoformat()}
                    for message in _messages(context, index, cid)]
        if not messages:
            continue
        visible[cid] = {m["message_id"] for m in messages}
        for message in messages:
            if message.get("reply_to_message_id") not in visible[cid]:
                message.pop("reply_to_message_id", None)
        episodes[cid] = dict(conversation_id=cid, version=index.version, messages=messages,
                             mentions=[], truncated=False)

    if episodes:
        rows = context.db.execute("""
            SELECT conversation_id, mention_id::text, evidence_message_ids,
                   raw_mention, normalized_name, item_code
            FROM public.medicine_mentions WHERE conversation_id = ANY(%s)
            ORDER BY conversation_id, mention_id""", (list(episodes),)).fetchall()
        for cid, mid, evidence, raw, name, code in rows:
            if evidence and visible[cid].issuperset(evidence):
                episodes[cid]["mentions"].append(dict(mention_id=mid, evidence_message_ids=evidence,
                                                      raw_phrase=raw, normalized_name=name, item_code=code))
    return list(episodes.values())


def _reranked(context, index, query, ids):
    """Send only in-range reviewed dialogue, without source IDs, ranks or annotations."""
    if len(ids) < 2 or context.rerank is None:
        return ids, None
    # Hide the retrieval order from the scorer, preserving it locally for ties.
    shuffled = sorted(ids, key=lambda cid: hashlib.sha256((query + cid).encode()).digest())
    chats = []
    visible = []
    for cid in shuffled:
        dialogue = []
        for message in _messages(context, index, cid):
            text = re.sub(r"https?://\S+|\S+@\S+|(?:\d[ .()-]*){10,}", "[hidden]", message["text"], flags=re.I)
            dialogue.append(["store" if message["is_from_me"] else "customer", text])
        if dialogue:
            visible.append(cid)
            chats.append([len(visible), dialogue])
    if len(visible) < len(ids):
        ids = [cid for cid in ids if cid in visible]
    if len(ids) < 2:
        return ids, None
    decision = context.rerank(query, chats)
    if decision is None:
        return ids, None
    scores, k = decision
    by_id = dict(zip(visible, scores, strict=True))
    return sorted(ids, key=lambda cid: -by_id[cid]), k


def retrieve_conversations(context, query, limit=None, conversation_ids=(), *, medicine_phrases=(), expansions=()):
    """Retrieve cited examples within the authorized conversation and date scope."""
    index = context.index or SearchIndex.load(context.db)
    eligible = index._scope(context.allowed & context.selected_chats, context.start, context.end)
    coverage = {}
    if conversation_ids:
        if not set(conversation_ids) <= context.examples & eligible:
            return {"error": "invalid_arguments"}
        ids = list(dict.fromkeys(conversation_ids))
    elif eligible and context.search_vectors is not None:
        vectors = context.search_vectors(query, expansions)
        candidates = index.candidates(context.db, vectors, allowed=eligible,
                                      start=context.start, end=context.end,
                                      medicine_phrases=medicine_phrases)
        ranked, k = _reranked(context, index, query, candidates)
        depth = min(k or 5, limit or 50)
        ids = ranked[:depth]
        coverage = dict(candidate_episodes=len(ranked), recommended_k=k)
    elif eligible:
        if context.embed is None:
            return {"error": "embedder_unavailable"}
        limit = limit or 5
        ranks = index.rank(context.db, query, context.embed(query), allowed=eligible,
                           start=context.start, end=context.end, depth=limit, medicine_phrases=medicine_phrases)
        ids = ranks["hybrid_sql"][:limit]
    else:
        ids = []

    episodes = _evidence(context, index, ids)
    scope = dict(start=context.start.isoformat() if context.start else None,
                 end=context.end.isoformat() if context.end else None,
                 mode="candidate",
                 eligible_episodes=len(eligible), retrieved_episodes=len(episodes),
                 evidence_truncated=False,
                 **coverage)
    context.examples.update(e["conversation_id"] for e in episodes)
    return dict(examples=episodes, scope=scope)
