"""Synthetic retrieval probes. No source records or annotations are used here."""

import re
from collections.abc import Callable

Predicate = Callable[[str], bool]


def _lines(passage: str, speaker: str | None = None) -> list[str]:
    """Return dialogue content, optionally restricted to one speaker."""
    messages: list[tuple[str, str]] = []
    for line in passage.splitlines():
        match = re.match(r"^\s*(pharmacy|staff|shop|store|customer)\s*:\s*(.*)$", line, re.I)
        if match:
            role = "customer" if match[1].lower() == "customer" else "pharmacy"
            messages.append((role, match[2]))
        elif messages:
            role, content = messages[-1]
            messages[-1] = (role, content + "\n" + line)
    return [re.sub(r"\[content unavailable\]", "", content, flags=re.I)
            for role, content in messages if speaker is None or role == speaker]


def _evidence(pattern: str, speaker: str | None = None) -> Predicate:
    compiled = re.compile(pattern, re.I)

    def matches(passage: str) -> bool:
        return any(compiled.search(line) is not None for line in _lines(passage, speaker))

    return matches


def _medicine(name: str) -> Predicate:
    return _evidence(r"\b(?:" + name + r")\b")


def _strength(name: str, strength: str) -> Predicate:
    # Require the medicine and strength in the same message.
    return _evidence(
        r"\b(?:" + name + r")\s*(?:tablets?\s*)?[-:/]?\s*(?:"
        + strength + r")\s*(?:mg|milligrams?)\b"
    )


def _brand_strength(name: str, strength: str) -> Predicate:
    # Brand shorthand often omits the mg suffix in dialogue.
    return _evidence(r"\b(?:" + name + r")\s*" + strength +
                     r"(?:\s*mg)?\b")


def cases() -> list[tuple[str, str, Predicate]]:
    """Return fixed probes and independent dialogue evidence predicates."""
    medicines = [
        ("Which conversations mention paracetamol?", r"paracetamol|pcm"),
        ("Find chats about cetirizine.", r"cetirizine"),
        ("Dolo gurinchi messages chupinchandi", r"dolo(?:\s*650)?"),
        ("Which chats discuss amoxicillin?", r"amoxicillin|amoxycillin"),
        ("Azithromycin ke baare mein baat hui?", r"azithromycin|azithromycine"),
        ("Show discussions of metformin.", r"metformin"),
        ("Insulin gurinchi chats em unnayi?", r"insulin"),
        ("Find messages mentioning pantoprazole.", r"pantoprazole"),
        ("Any chats about omeprazole?", r"omeprazole"),
        ("Ibuprofen wali baat dikhao", r"ibuprofen"),
        ("Show conversations mentioning amlodipine.", r"amlodipine"),
        ("Losartan gurinchi messages", r"losartan"),
    ]
    strengths = [
        ("Find paracetamol 500 mg discussions.", r"paracetamol|pcm", "500"),
        ("Paracetamol 650 mg wale chats", r"paracetamol|pcm", "650"),
        ("Which chats mention cetirizine 10 mg?", r"cetirizine", "10"),
        ("Amoxicillin 500 mg gurinchi chats", r"amoxicillin|amoxycillin", "500"),
        ("Show azithromycin 250 mg messages.", r"azithromycin|azithromycine", "250"),
        ("Find metformin 500 mg mentions.", r"metformin", "500"),
        ("Metformin 1000 mg ki baat hui?", r"metformin", "1000"),
        ("Pantoprazole 40 mg messages please.", r"pantoprazole", "40"),
        ("Omeprazole 20 mg gurinchi", r"omeprazole", "20"),
        ("Find ibuprofen 400 mg chats.", r"ibuprofen", "400"),
        ("Amlodipine 5 mg wale messages", r"amlodipine", "5"),
        ("Which conversations mention losartan 50 mg?", r"losartan", "50"),
    ]
    operational = [
        ("Find staff reports that an item is out of stock.",
         r"\b(?:out of stock|not in stock|stock (?:is )?nahi hai|stock (?:ledu|ledhu))\b", "pharmacy"),
        ("Which chats have staff saying a medicine is unavailable?",
         r"\b(?:not available|unavailable|available nahi hai|available (?:ledu|ledhu))\b", "pharmacy"),
        ("Find customers asking for home delivery.",
         r"\b(?:home delivery|deliver to (?:my|our) (?:home|house)|ghar (?:pe|par) (?:bhej|delivery))\b", "customer"),
        ("Show customers asking when delivery will arrive.",
         r"\b(?:when (?:will|can) (?:it|the order) (?:arrive|reach)|delivery (?:when|kab)|delivery eppudu)\b", "customer"),
        ("Find staff asking for a prescription.",
         r"\b(?:send (?:the |a |your )?prescription|need (?:a |the |your )?prescription|prescription (?:bhejo|pampandi))\b", "pharmacy"),
        ("Which customers ask for the price?",
         r"\b(?:what(?:'s| is) the (?:price|cost)|how much (?:is|does)|price (?:kya|entha)|entha (?:price|cost))\b", "customer"),
        ("Find customers explicitly placing an order.",
         r"\b(?:please (?:order|book|send)|I (?:want to|would like to) order|order (?:karo|cheyyandi))\b", "customer"),
        ("Show staff offering an alternative.",
         r"\b(?:can (?:offer|give) (?:an? )?alternative|alternative (?:is )?available|another option (?:is )?available)\b", "pharmacy"),
        ("Find customers requesting cancellation.",
         r"\b(?:cancel (?:my |the )?order|please cancel|order cancel (?:karo|cheyyandi))\b", "customer"),
        ("Which chats mention a delayed delivery from staff?",
         r"\b(?:delivery (?:is )?delayed|delivery will be late|delivery mein delay)\b", "pharmacy"),
        ("Find customers asking for a bill.",
         r"\b(?:send (?:me )?(?:the |a )?bill|need (?:the |a )?bill|bill (?:bhejo|pampandi))\b", "customer"),
        ("Show staff confirming an order.",
         r"\b(?:order (?:is |has been )?confirmed|confirmed your order|order (?:confirm|confirm chesam))\b", "pharmacy"),
    ]
    return (
        [("medicine", query, _medicine(name)) for query, name in medicines]
        + [("strength", query, _strength(name, strength)) for query, name, strength in strengths]
        + [("operational", query, _evidence(pattern, role)) for query, pattern, role in operational]
        + [("strength", query, _brand_strength(name, strength)) for query, name, strength in [
            ("Dolo 650 ki baat hui?", "dolo", "650"),
            ("Find Ecosprin 75 chats.", "ecosprin", "75"),
            ("Show Ecosprin 150 discussions.", "ecosprin", "150"),
            ("Telma 40 gurinchi messages", "telma", "40"),
            ("Which chats mention Telma 20?", "telma", "20"),
            ("Pan 40 wale chats", "pan", "40"),
        ]]
        + [("operational", query, _evidence(pattern, role)) for query, pattern, role in [
            ("Find customers saying payment is complete.",
             r"\b(?:paid|payment (?:done|completed|complete|sent)|paisa (?:bheja|pampinchanu))\b", "customer"),
            ("Show customers asking for a discount.",
             r"\b(?:any discount|discount (?:please|mile|hai|istara)|can (?:you|i) (?:get|give) (?:a )?discount)\b", "customer"),
            ("Find store messages quoting MRP.",
             r"\bmrp\s*(?:is|:|=)?\s*(?:rs\.?\s*|₹\s*)?\d", "pharmacy"),
            ("Show store messages mentioning an invoice.",
             r"\binvoice\b", "pharmacy"),
            ("Find customers saying the request is urgent.",
             r"\b(?:urgent|urgently|urgently needed|jaldi chahiye|urgent ga)\b", "customer"),
            ("Find customers asking for pickup or collection.",
             r"\b(?:can I (?:pick ?up|collect)|pickup (?:please|possible)|pick ?up kar|collect kar)\b", "customer"),
        ]]
    )


def metrics(ranked: list[str], relevant: set[str]) -> dict[str, float | None]:
    """Evaluate unique episodes at fixed cutoffs. Empty gold has undefined recall."""
    unique = list(dict.fromkeys(ranked))
    top = unique[:5]
    hits = sum(item in relevant for item in top)
    first = next((rank for rank, item in enumerate(top, 1) if item in relevant), None)
    return {
        **{f"recall@{cutoff}": sum(item in relevant for item in unique[:cutoff]) / len(relevant)
           if relevant else None for cutoff in (5, 10, 20, 50)},
        "hit@5": float(bool(hits)),
        "mrr@5": 1 / first if first else 0.0,
        "precision@5": hits / 5,
    }
