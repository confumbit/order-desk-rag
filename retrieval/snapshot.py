"""Read the published snapshot without opening private import files."""
from collections import defaultdict
from dataclasses import dataclass
import hashlib
import json
import re

from .medicine import MedicineResolver
from .query import MODEL


def chunk_id(version, episode, position):
    return hashlib.sha256(json.dumps([version, episode, position]).encode()).hexdigest()


@dataclass(frozen=True)
class Passage:
    episode: str
    position: int
    ids: tuple[str, ...]
    text: str
    content_hash: str
    bodies: tuple[str, ...]


# The published v5 messages use display aliases. The embedded passages use
# placeholders. Only accept a reconstruction matching the stored passage hash.
ALIASES = ("Alex", "Sam", "Jamie", "Taylor", "Jordan", "Casey", "Morgan", "Robin",
           "Ashley", "Chris", "Drew", "Charlie", "Cameron", "Blair", "Jesse", "Riley")
POINT = re.compile(r"\[Delivery point [A-F0-9]{8}, ([^\]\n]*Bengaluru)\]")


def _placeholders(episode, mid, text):
    start = int.from_bytes(hashlib.sha256(f"{episode}|{mid}".encode()).digest()[:4], "big")
    pieces = []
    while True:
        before, match, after = text.partition(ALIASES[(start + len(pieces)) % len(ALIASES)])
        pieces.append(before)
        if not match:
            return "[Name]".join(pieces)
        text = after


def _render(episode, ids, lines, digest):
    for restore in (False, True):
        output = []
        bodies = []
        for mid in ids:
            speaker, text = lines[episode, mid]
            if restore:
                text = _placeholders(episode, mid, text)
            output.append(f"{speaker}: {text}")
            bodies.append(text)
        passage = "\n".join(output)
        if hashlib.sha256(passage.encode()).hexdigest() == digest:
            return passage, tuple(bodies)
    raise ValueError("Published passage does not match reviewed content hash")


def reconstruct(chunks, messages, version):
    metadata, lines = {}, {}
    ordered = defaultdict(list)
    for episode, mid, sent, text, stamp, seq, *reply in messages:
        if (episode, mid) in lines:
            raise ValueError("Duplicate message")
        metadata[episode, mid] = (sent, stamp, seq, *reply)
        lines[episode, mid] = ("store" if sent else "customer", POINT.sub(r"[Location: \1]", text))
        ordered[episode].append(mid)
    parts, covered = [], set()
    positions = defaultdict(int)
    for key, episode, pos, ids, model, digest, valid in chunks:
        if (key != chunk_id(version, episode, pos) or pos != positions[episode]
                or model != MODEL or not valid or not ids or len(set(ids)) != len(ids)):
            raise ValueError("Invalid published chunk metadata or vector")
        positions[episode] += 1
        source = ordered[episode]
        if ids[0] not in source:
            raise ValueError("Missing source message")
        start = source.index(ids[0])
        if source[start:start + len(ids)] != list(ids):
            raise ValueError("Chunk evidence out of sequence")
        text, bodies = _render(episode, ids, lines, digest)
        parts.append(Passage(episode, pos, tuple(ids), text, digest, bodies))
        covered.update((episode, mid) for mid in ids)
    if not parts or covered != set(metadata):
        raise ValueError("Incomplete published message coverage")
    return parts, metadata


def load_snapshot(db, version=None):
    with db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        if version is None:
            versions = db.execute("SELECT DISTINCT build_version FROM public.conversation_chunks").fetchall()
            if len(versions) != 1:
                raise ValueError("Expected one published build or an explicit version")
            version = versions[0][0]
        chunks = db.execute("""SELECT chunk_id,conversation_id,chunk_index,message_ids,
            embedding_model,content_hash,vector_dims(embedding)=768 AND vector_norm(embedding)>0
            FROM public.conversation_chunks WHERE build_version=%s
            ORDER BY conversation_id,chunk_index""", (version,)).fetchall()
        episodes = {row[1] for row in chunks}
        if not episodes or episodes != {r[0] for r in db.execute(
                "SELECT conversation_id FROM public.conversations").fetchall()}:
            raise ValueError("Incomplete published conversation coverage")
        messages = db.execute("""SELECT conversation_id,message_id,is_from_me,content,sent_at,source_sequence,reply_to_id
            FROM public.messages ORDER BY conversation_id,source_sequence""").fetchall()
        parts, metadata = reconstruct(chunks, messages, version)
        products = db.execute("SELECT code,canonical_name,product_name FROM public.products").fetchall()
        mentions = db.execute("""SELECT conversation_id,evidence_message_ids,raw_mention
            FROM public.medicine_mentions""").fetchall()
        for episode, ids, phrase in mentions:
            if not phrase or not ids or any((episode, mid) not in metadata for mid in ids):
                raise ValueError("Invalid medicine evidence")
        resolver = MedicineResolver(products, [r[2] for r in mentions])
    return parts, version, MODEL, metadata, resolver
