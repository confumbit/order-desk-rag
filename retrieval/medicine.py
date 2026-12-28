"""Deterministic catalogue and observed-phrase medicine matching."""

from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
import re
import unicodedata


_FORMS = frozenset(
    "tablet tablets tab tabs capsule capsules cap caps syrup suspension injection "
    "injections inj cream ointment gel drops solution inhaler sachet sachets "
    "strip strips pack packs bottle bottles box boxes pcs pieces count".split()
)
_WORDS = frozenset(
    "a an the is are was were do does did can could would should will what which "
    "who when where why how of for to in on at from by with and or this that these "
    "those it its i we you they he she me us my our your their have has had any "
    "need want about available availability price cost stock please show find tell "
    "give versus vs hai hain chahiye kaavali kavali undi unnaya ekkada "
    "shortage shortages unavailable sold sales sell selling order orders ordered "
    "request requests requested inquiry inquiries details medicine medicines "
    "report reported most often frequently packs units quantity quantities last month "
    "week weeks days months yesterday today recent recently all top high highest "
    "ranked ranking come comes message messages gurinchi chupinchandi cheppandi "
    "kaisa kaisa dikhao batao milta milti".split()
)
_PACK = frozenset("strip strips pack packs bottle bottles box boxes pcs pieces count".split())
_FORM_GROUPS = {
    "tablet": "tablet tablets tab tabs", "capsule": "capsule capsules cap caps",
    "syrup": "syrup", "suspension": "suspension", "injection": "injection injections inj",
    "cream": "cream", "ointment": "ointment", "gel": "gel", "drops": "drops",
    "solution": "solution", "inhaler": "inhaler", "sachet": "sachet sachets",
}
_FORM_KIND = {word: kind for kind, words in _FORM_GROUPS.items() for word in words.split()}
_UNITS = {
    "mg": ("mass", Decimal("1")), "mcg": ("mass", Decimal(".001")),
    "μg": ("mass", Decimal(".001")), "g": ("mass", Decimal("1000")),
    "kg": ("mass", Decimal("1000000")), "ml": ("volume", Decimal("1")),
    "l": ("volume", Decimal("1000")), "iu": ("iu", Decimal("1")),
}
_JOINED = re.compile(r"(\d+(?:\.\d+)?)(mg|mcg|μg|kg|g|ml|l|iu)")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_BRAND_STRENGTH = re.compile(r"(.+?)(\d+(?:\.\d+)?)(mg|mcg|μg|kg|g|ml|l|iu)?")


def _tokens(text: str) -> tuple[str, ...]:
    text = unicodedata.normalize("NFKC", text).casefold()
    # Catalogue suffixes such as 15's describe pack size.
    text = re.sub(r"\b\d+\s*['’]s\b", " ", text)
    tokens: list[str] = []
    current: list[str] = []

    def flush() -> None:
        if current:
            token = "".join(current)
            current.clear()
            match = _JOINED.fullmatch(token)
            tokens.extend(match.groups() if match else (token,))

    for i, char in enumerate(text):
        if unicodedata.category(char)[0] in "LNM":
            current.append(char)
        elif (char == "." and current and current[-1].isdigit()
              and i + 1 < len(text) and text[i + 1].isdigit()):
            current.append(char)
        else:
            flush()
    flush()
    return tuple(tokens)


@dataclass(frozen=True)
class _Name:
    stem: tuple[str, ...]
    strength: tuple[tuple[Decimal, str | None], ...]
    form: str | None = None


def _strength(tokens: tuple[str, ...]) -> tuple[tuple[Decimal, str | None], ...]:
    result = []
    for i, token in enumerate(tokens):
        if not _NUMBER.fullmatch(token):
            continue
        following = tokens[i + 1] if i + 1 < len(tokens) else ""
        if following in _PACK or following in {"tablets", "capsules", "tabs", "caps"}:
            continue
        amount = Decimal(token)
        unit = _UNITS.get(following)
        result.append((amount * unit[1], unit[0]) if unit else (amount, None))
    return tuple(result)


def _parse(tokens: tuple[str, ...]) -> _Name:
    start = 0
    while start < len(tokens) and tokens[start] in _FORMS | _WORDS:
        start += 1
    end = start
    while (end < len(tokens) and tokens[end] not in _FORMS
           and (tokens[end] not in _WORDS or (tokens[end] == "a" and end > start
                and (end + 1 == len(tokens) or _NUMBER.fullmatch(tokens[end + 1]))))
           and not _NUMBER.fullmatch(tokens[end]) and tokens[end] not in _UNITS):
        end += 1
    tail = tokens[end:]
    # Stop at a form or question boundary after the name.
    limit = next((i for i, t in enumerate(tail) if t in _FORMS | _WORDS), len(tail))
    form = next((_FORM_KIND[t] for t in tail if t in _FORM_KIND), None)
    return _Name(tokens[start:end], _strength(tail[:limit + 1]), form)


def _compatible(a: tuple, b: tuple) -> bool:
    if len(a) != len(b):
        return False
    return all(x == y and (u is None or v is None or u == v)
               for (x, u), (y, v) in zip(a, b))


def _one_edit(a: str, b: str) -> bool:
    """One insertion, deletion, substitution or adjacent transposition."""
    if len(a) > len(b):
        a, b = b, a
    if len(b) - len(a) > 1:
        return False
    i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), len(a))
    if len(a) != len(b):
        return a[i:] == b[i + 1:]
    return i < len(a) and (a[i + 1:] == b[i + 1:] or
                           a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:])


class MedicineResolver:
    """Match names supplied by the caller. No external catalogue is consulted."""

    def __init__(self, products: list[tuple[str, str, str]], raw_names: list[str]):
        self.catalogue = {str(c): canonical or product for c, canonical, product in products}
        self._products: list[tuple[str, _Name]] = []
        self._raw: list[tuple[str, _Name]] = []
        self._exact_raw: dict[str, set[str]] = {}
        for raw in raw_names:
            key = " ".join(unicodedata.normalize("NFKC", raw).casefold().split())
            if key:
                self._exact_raw.setdefault(key, set()).add(raw)
        for code, canonical, product in products:
            for name in (canonical, product):
                parsed = _parse(_tokens(name or ""))
                if parsed.stem and not (len(parsed.stem) == 1 and len(parsed.stem[0]) == 1):
                    self._products.append((str(code), parsed))
        for raw in raw_names:
            parsed = _parse(_tokens(raw))
            if parsed.stem and not (len(parsed.stem) == 1 and len(parsed.stem[0]) == 1):
                self._raw.append((raw, parsed))
        # Split attached strengths only when another supplied name verifies the brand
        # and strength. Preserve genuine alphanumeric brands such as B12.
        self._supported: dict[str, set[Decimal]] = {}
        for _, name in self._products + self._raw:
            if len(name.stem) == 1 and name.strength:
                self._supported.setdefault(name.stem[0], set()).add(name.strength[0][0])

        def normalize(name: _Name) -> _Name:
            if len(name.stem) == 1 and not name.strength:
                split = self._split_attached(name.stem[0])
                if split:
                    brand, amount, unit = split
                    strength = _strength((amount, unit)) if unit else _strength((amount,))
                    return _Name((brand,), strength, name.form)
            return name

        self._products = [(code, normalize(name)) for code, name in self._products]
        self._raw = [(raw, normalize(name)) for raw, name in self._raw]
        self._brands = {name.stem[0] for _, name in self._products}
        self._observed = {name.stem[0] for _, name in self._raw}
        self._by_length = {}
        for brand in self._brands | self._observed:
            if brand.isalpha() and len(brand) >= 3:
                self._by_length.setdefault(len(brand), set()).add(brand)
        self._correction = lru_cache(maxsize=len(self._observed) + 512)(self._correct_brand)
        self._stems = {n.stem for _, n in self._products + self._raw}
        self._forms_by_code: dict[str, set[str]] = {}
        for code, name in self._products:
            if name.form:
                self._forms_by_code.setdefault(code, set()).add(name.form)
        self._by_first: dict[str, list[tuple[str, ...]]] = {}
        for stem in sorted(self._stems, key=lambda s: (-len(s), s)):
            self._by_first.setdefault(stem[0], []).append(stem)
        self._query_mentions = lru_cache(maxsize=256)(self._parse_query)

    def _correct_brand(self, token: str, amount: Decimal | None = None) -> str:
        # Never replace one known catalogue brand with a different brand.
        if token in self._brands or len(token) < 4 or not token.isalpha():
            return token
        near = {b for n in range(len(token)-1, len(token)+2)
                for b in self._by_length.get(n, ())
                if (b[:1] == token[:1] or b[-1:] == token[-1:]) and _one_edit(token, b)}
        matches = near & self._brands
        if not matches and token not in self._observed:
            matches = near
        if len(matches) > 1 and amount is not None:
            matches = {b for b in matches if amount in self._supported.get(b, ())}
        return next(iter(matches)) if len(matches) == 1 else token

    def _split_attached(self, token: str) -> tuple[str, str, str | None] | None:
        match = _BRAND_STRENGTH.fullmatch(token)
        if not match or match[1] not in self._supported:
            return None
        brand, amount, unit = match.groups()
        strength = _strength((amount, unit)) if unit else _strength((amount,))
        if strength and strength[0][0] in self._supported[brand]:
            return brand, amount, unit
        return None

    def _normalized_tokens(self, query: str) -> tuple[str, ...]:
        tokens = []
        for token in _tokens(query):
            joined = self._split_attached(token)
            if joined:
                tokens.extend(part for part in joined if part)
            else:
                tokens.append(token)
        return tuple(tokens)

    def _parse_query(self, query: str) -> tuple[_Name, ...]:
        original = self._normalized_tokens(query)
        tokens = list(original)
        for i, word in enumerate(tokens):
            # Avoid interpreting ordinary prose as a misspelled medicine.
            if word in _WORDS or word in _FORMS or word in _UNITS:
                continue
            following = tokens[i+1:i+3]
            amount = next((Decimal(t) for t in following if _NUMBER.fullmatch(t)), None)
            if (len(tokens) == 1 or amount is not None or following and following[0] in _FORMS
                    or i and tokens[i-1] in {"about", "find", "show", "mentioning"}):
                tokens[i] = self._correction(word, amount)
        mentions = self._mentions(original)
        if tuple(tokens) != original:
            mentions.extend(self._mentions(tuple(tokens)))
        return tuple(dict.fromkeys(mentions))

    def _raw_stem(self, name: _Name) -> tuple[str, ...]:
        amount = name.strength[0][0] if name.strength else None
        return (self._correction(name.stem[0], amount), *name.stem[1:])

    def raw_for_code(self, code: str) -> set[str]:
        """Include unresolved spellings only when the supplied product fits."""
        products = [p for c, p in self._products if c == code]
        return {raw for raw, name in self._raw for p in products
                if self._raw_stem(name) == p.stem and _compatible(name.strength, p.strength)
                and (not name.form or not p.form or name.form == p.form)}

    def _stem_at(self, tokens: tuple[str, ...], i: int) -> tuple[str, ...] | None:
        if i >= len(tokens):
            return None
        return next((s for s in self._by_first.get(tokens[i], ())
                     if tokens[i:i + len(s)] == s), None)

    def _mentions(self, tokens: tuple[str, ...]) -> list[_Name]:
        mentions = []
        i = 0
        while i < len(tokens):
            stem = self._stem_at(tokens, i)
            if stem is None:
                i += 1
                continue
            end = i + len(stem)
            tail_end = end
            while (tail_end < len(tokens) and tokens[tail_end] not in _FORMS | _WORDS
                   and tail_end - end < 6):
                if self._stem_at(tokens, tail_end):
                    break
                tail_end += 1
            tail = tokens[end:tail_end]
            # An unrecognized variant before an explicit strength must not resolve as plain.
            numeric = next((j for j, t in enumerate(tail) if _NUMBER.fullmatch(t)), None)
            if numeric is None or numeric > 0:
                variant = tail if numeric is None else tail[:numeric]
                if all(t not in _UNITS for t in variant):
                    stem = stem + variant
            form = tokens[tail_end:tail_end + 1]
            # In "Dolo 650 tablets" 650 is a known strength, not a pack count.
            known = (len(tail) == 1 and _NUMBER.fullmatch(tail[0])
                     and Decimal(tail[0]) in self._supported.get(stem[0], ()))
            mentions.append(_Name(stem, _strength(tail if known else tail + form),
                                  _FORM_KIND.get(form[0]) if form else None))
            i = max(end, tail_end)
        return mentions

    def sales_candidates(self, phrase: str, *, source: str = "", family=False) -> set[str]:
        """Use literal catalogue stems for sales, never fuzzy corrections or chat aliases."""
        tokens = self._normalized_tokens(re.sub(r"['’]s\b", "", phrase, flags=re.I))
        name = _parse(tokens)
        if not name.stem:
            return set()
        # Suggestions supply brand names only. Strength and form come from the buyer.
        original = self._normalized_tokens(source) if source else tokens
        strength = _strength(tuple(t for t in original if t not in _FORM_KIND))
        forms = {_FORM_KIND[t] for t in original if t in _FORM_KIND}
        matches = set()
        for code, product in self._products:
            if (product.stem[:1] if family else product.stem) != name.stem:
                continue
            if forms and forms != {product.form}:
                continue
            if strength:
                # Some catalogue entries put the strength after the dosage form.
                label = self._normalized_tokens(self.catalogue[code])
                amounts = _strength(tuple(t for t in label if t not in _FORM_KIND))
                if not _compatible(strength, product.strength or amounts):
                    continue
            matches.add(code)
        return matches

    def resolve(self, query: str) -> dict:
        mentions = self._query_mentions(query)
        codes: set[str] = set()
        raw: set[str] = set()
        for mention in mentions:
            for entries, target in ((self._products, codes), (self._raw, raw)):
                for key, name in entries:
                    # A bare brand includes all its variants. An explicit strength
                    # or variant requires the exact stem.
                    broad = len(mention.stem) == 1 and not mention.strength
                    if (name.stem[:1] if broad else name.stem) != mention.stem:
                        if target is codes:
                            continue
                        stem = self._raw_stem(name)
                        if (stem[:1] if broad else stem) != mention.stem:
                            continue
                    if mention.strength and not _compatible(mention.strength, name.strength):
                        continue
                    if mention.form:
                        forms = self._forms_by_code.get(key, set()) if target is codes else {name.form}
                        if mention.form not in forms:
                            continue
                    target.add(key)
        key = " ".join(unicodedata.normalize("NFKC", query).casefold().split())
        exact = self._exact_raw.get(key, set())
        raw.update(exact)
        return {"codes": codes, "raw_names": raw, "recognized": bool(mentions or exact)}

    def conflicts(self, query: str, raw_phrase: str) -> bool:
        """Reject explicit incompatible strengths or known variants of the same brand."""
        def normalized_phrase(text: str) -> str:
            return " ".join(unicodedata.normalize("NFKC", text).casefold().split())

        if normalized_phrase(query) == normalized_phrase(raw_phrase):
            return False
        raw = _parse(self._normalized_tokens(raw_phrase))
        if not raw.stem:
            return False
        stem = self._raw_stem(raw)
        relevant = [m for m in self._query_mentions(query) if m.stem[0] in (raw.stem[0], stem[0])]
        if not relevant:
            return False
        def compatible(mention: _Name) -> bool:
            if len(mention.stem) > 1 or mention.strength:
                if mention.stem not in (raw.stem, stem):
                    return False
            if mention.form and raw.form and mention.form != raw.form:
                return False
            return (not mention.strength or not raw.strength
                    or _compatible(mention.strength, raw.strength))
        return not any(compatible(m) for m in relevant)
