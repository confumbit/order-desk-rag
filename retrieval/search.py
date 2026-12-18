"""Read-only August example retrieval. Scope must be supplied by the caller."""
from collections import defaultdict
from datetime import date, datetime
import json
import math
from zoneinfo import ZoneInfo

from .lexical import LexicalIndex, rrf
from .snapshot import chunk_id, load_snapshot


def _episodes(chunks, mapping):
    """Keep the first ranked chunk for each conversation."""
    return list(dict.fromkeys(mapping[chunk].episode for chunk in chunks))


def _prioritize(base, fallback, matched, depth):
    """Promote matched episodes in base order, then fill from the base ranking."""
    ordered = list(dict.fromkeys([*base, *fallback]))
    return ([e for e in ordered if e in matched] +
            [e for e in ordered if e not in matched])[:depth]


def fuse_queries(rankings):
    """Equal-weight episode RRF with the same tie break as the August benchmark."""
    scores = defaultdict(float)
    for ranking in rankings:
        for position, episode in enumerate(ranking[:50], 1):
            scores[episode] += 1 / (60 + position)
    return sorted(scores, key=lambda episode: (-scores[episode], episode))[:50]


class SearchIndex:
    """Immutable passage snapshot. Results are examples, never population counts."""

    def __init__(self, parts, version, model, messages, medicine=None):
        self.version = version
        self.model = model
        self.parts = {chunk_id(version, p.episode, p.position): p for p in parts}
        if len(self.parts) != len(parts) or not parts:
            raise ValueError('invalid passage keys')
        self.messages = messages
        self.medicine = medicine
        self.texts = {}
        self.days = {}
        for p in sorted(parts, key=lambda p: (p.episode, p.position)):
            self.texts[p.episode] = '\n'.join(filter(None, (self.texts.get(p.episode), p.text)))
            for mid in p.ids:
                stamp = messages[p.episode, mid][1]
                day = stamp.astimezone(ZoneInfo('Asia/Kolkata')).date()
                lo, hi = self.days.get(p.episode, (day, day))
                self.days[p.episode] = min(lo, day), max(hi, day)
        self.lexical = LexicalIndex({k: p.text for k, p in self.parts.items()})

    @classmethod
    def load(cls, db, *, version=None):
        """Load a published build, optionally pinned by the caller."""
        return cls(*load_snapshot(db, version))

    def _scope(self, allowed, start, end):
        for bound in (start, end):
            if bound is not None and (not isinstance(bound, date) or isinstance(bound, datetime)):
                raise ValueError('date bounds must be dates')
        if start and end and start > end:
            raise ValueError('inverted date range')
        scope = set(self.days)
        if allowed is not None:
            scope.intersection_update(allowed)
        return {episode for episode in scope
                if (start is None or self.days[episode][1] >= start)
                and (end is None or self.days[episode][0] <= end)}

    def medicine_matches(self, db, query, *, allowed, start=None, end=None, item_code=None, medicine_phrases=()):
        """Return all matching evidence rows in scope. An explicit code bypasses text resolution."""
        if allowed is None:
            raise ValueError('authorized episode scope is required')
        scope = self._scope(allowed, start, end)
        if not scope:
            return []
        if item_code is not None:
            if not isinstance(item_code, str) or not item_code.strip():
                raise ValueError('invalid item code')
            codes = {item_code}
            names = self.medicine.raw_for_code(item_code) if self.medicine else set()
        elif self.medicine is not None:
            codes, names = set(), set()
            for phrase in dict.fromkeys((query, *medicine_phrases)):
                resolved = self.medicine.resolve(phrase)
                codes.update(resolved['codes'])
                names.update(resolved['raw_names'])
        else:
            return []
        if not codes and not names:
            return []
        rows = db.execute("""SELECT m.mention_id,m.conversation_id,m.evidence_message_ids,
            m.raw_mention,m.item_code,p.canonical_name FROM public.medicine_mentions m
            LEFT JOIN public.products p ON p.code=m.item_code
            WHERE m.conversation_id=ANY(%s)
            AND (m.item_code=ANY(%s) OR m.normalized_name=ANY(%s))
            ORDER BY m.conversation_id,m.mention_id""",
            (sorted(scope), sorted(codes), sorted({name.casefold() for name in names}))).fetchall()
        keys = ('mention_id','conversation_id','evidence_message_ids','raw_mention','item_code','canonical_name')
        if item_code is not None:
            return [dict(zip(keys, row)) for row in rows if row[4] in (None, item_code)]
        return [dict(zip(keys, row)) for row in rows if not self.medicine.conflicts(query, row[3])]

    def _rank_passages(self, db, query, vector, scope, depth):
        values = [float(x) for x in vector]
        if len(values) != 768 or not all(math.isfinite(x) for x in values) or not any(values):
            raise ValueError('invalid query vector')
        # Materialization prevents an approximate index from changing recall.
        rows = db.execute("""WITH candidates AS MATERIALIZED (
            SELECT chunk_id,embedding FROM public.conversation_chunks
            WHERE conversation_id=ANY(%s) AND build_version=%s AND embedding_model=%s
        ) SELECT chunk_id FROM candidates
          ORDER BY embedding <=> %s::vector, chunk_id""",
          (sorted(scope), self.version, self.model, json.dumps(values))).fetchall()
        dense = [r[0] for r in rows]
        eligible = {k for k, p in self.parts.items() if p.episode in scope}
        if len(set(dense)) != len(dense) or set(dense) != eligible:
            raise ValueError('search build changed')
        lexical = self.lexical.rank(query, eligible)
        hybrid = rrf(dense[:depth], lexical[:depth])
        return _episodes(dense, self.parts), _episodes(lexical, self.parts), _episodes(hybrid, self.parts)

    def candidates(self, db, query_vectors, *, allowed, start, end, medicine_phrases=()):
        """Search variants independently. Only buyer text and verified terms drive SQL lookup."""
        scope = self._scope(allowed, start, end)
        if not scope:
            return []
        query, vector = query_vectors[0]
        dense, _, hybrid = self._rank_passages(db, query, vector, scope, 50)
        rankings = [hybrid]
        for phrase, vector in query_vectors[1:]:
            rankings.append(self._rank_passages(db, phrase, vector, scope, 50)[2])
        fused = fuse_queries(rankings)
        matches = self.medicine_matches(db, query, allowed=scope, medicine_phrases=medicine_phrases)
        matched = {r['conversation_id'] for r in matches}
        return _prioritize(fused, dense, matched, 50) if matched else fused

    def rank(self, db, query, vector, *, allowed=None, start=None, end=None, depth=50, medicine_phrases=()):
        """Inclusive store-local date bounds; allowed is the authorized episode set."""
        if not isinstance(depth, int) or depth < 1:
            raise ValueError('depth must be positive')
        scope = self._scope(allowed, start, end)
        if not scope:
            return dict(dense=[], lexical=[], hybrid=[], dense_sql=[], hybrid_sql=[])
        dense_episodes, lexical, hybrid_episodes = self._rank_passages(db, query, vector, scope, depth)
        result = dict(dense=dense_episodes[:depth], lexical=lexical[:depth],
                      hybrid=hybrid_episodes[:depth])
        matches = self.medicine_matches(db, query, allowed=scope, medicine_phrases=medicine_phrases)
        matched = {r['conversation_id'] for r in matches}
        if not matched:
            result['dense_sql'] = result['dense'].copy()
            result['hybrid_sql'] = result['hybrid'].copy()
            return result
        # The full dense order supplies episodes outside the truncated RRF window.
        result['dense_sql'] = _prioritize(dense_episodes, [], matched, depth)
        result['hybrid_sql'] = _prioritize(hybrid_episodes, dense_episodes, matched, depth)
        return result

    def citations(self, conversation_id, *, allowed):
        """Reviewed text and ordered source references for one authorized episode."""
        if conversation_id not in allowed:
            raise PermissionError("conversation outside authorized scope")
        parts = sorted((p for p in self.parts.values() if p.episode == conversation_id),
                       key=lambda p: p.position)
        seen = set()
        refs = []
        for p in parts:
            for i, mid in enumerate(p.ids):
                if mid not in seen:
                    direction, sent_at, sequence, *reply = self.messages[conversation_id, mid]
                    # Snapshot bodies retain exact boundaries even for multiline messages.
                    if hasattr(p, "bodies"):
                        text = p.bodies[i]
                    elif len(p.ids) == 1:
                        text = p.text.removeprefix("store: " if direction else "customer: ")
                    else:
                        raise ValueError("Missing reviewed message boundaries")
                    refs.append(dict(message_id=mid, is_from_me=direction,
                                     sent_at=sent_at, source_sequence=sequence, text=text))
                    if reply and reply[0]:
                        refs[-1]["reply_to_message_id"] = reply[0]
                    seen.add(mid)
        return dict(conversation_id=conversation_id, version=self.version,
                    messages=refs, passages=[p.text for p in parts])
