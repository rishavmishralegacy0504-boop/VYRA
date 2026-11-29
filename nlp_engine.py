"""Hinglish & Indian-Retail Multi-Intent Voice NLP Engine for VYRA.

Runs 100% locally with zero external API keys required. Normalizes spoken Indian
numbers, phonetic retail vocabulary variants, and code-mixed Hinglish clauses into
structured business actions while guarding against ambiguous financial inputs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


# Spoken Indian number phrases -> integer values
SPOKEN_NUMBERS: Dict[str, int] = {
    "dedh sau": 150,
    "dhai sau": 250,
    "sadhe teen sau": 350,
    "saade teen sau": 350,
    "paanch sau": 500,
    "panch sau": 500,
    "ek hazaar": 1000,
    "do hazaar": 2000,
    "ek sau": 100,
    "do sau": 200,
    "teen sau": 300,
    "chaar sau": 400,
    "chhe sau": 600,
    "saat sau": 700,
    "aath sau": 800,
    "nau sau": 900,
    "pachas": 50,
    "pachaas": 50,
    "chalis": 40,
    "chaalis": 40,
    "tees": 30,
    "bees": 20,
    "pandra": 15,
    "pandrah": 15,
    "das": 10,
    "paanch": 5,
    "panch": 5,
    "chaar": 4,
    "teen": 3,
    "do": 2,
    "ek": 1,
}

# Phonetic & Hinglish retail item normalization dictionary
RETAIL_ITEM_ALIASES: Dict[str, str] = {
    "aata": "Aata (Wheat Flour)",
    "atta": "Aata (Wheat Flour)",
    "wheat flour": "Aata (Wheat Flour)",
    "gehu aata": "Aata (Wheat Flour)",
    "chai patti": "Chai Patti (Tea)",
    "chai": "Chai Patti (Tea)",
    "tea": "Chai Patti (Tea)",
    "tata namak": "Tata Namak (Salt)",
    "namak": "Tata Namak (Salt)",
    "salt": "Tata Namak (Salt)",
    "cheeni": "Cheeni (Sugar)",
    "chini": "Cheeni (Sugar)",
    "sugar": "Cheeni (Sugar)",
    "tel": "Mustard/Cooking Oil",
    "oil": "Mustard/Cooking Oil",
    "doodh": "Amul Doodh (Milk)",
    "milk": "Amul Doodh (Milk)",
    "amul doodh": "Amul Doodh (Milk)",
    "chawal": "Basmati Chawal (Rice)",
    "rice": "Basmati Chawal (Rice)",
    "daal": "Toor Daal",
    "dal": "Toor Daal",
    "biscuit": "Parle-G Biscuit",
    "parle g": "Parle-G Biscuit",
    "parle-g": "Parle-G Biscuit",
    "sabun": "Bath Soap",
    "soap": "Bath Soap",
    "maggi": "Maggi Noodles",
    "masala": "Garam Masala",
}

UNIT_ALIASES: Dict[str, str] = {
    "kilo": "kg",
    "kg": "kg",
    "kilogram": "kg",
    "packet": "packets",
    "packets": "packets",
    "pkt": "packets",
    "litre": "L",
    "liter": "L",
    "l": "L",
    "piece": "pcs",
    "pieces": "pcs",
    "pcs": "pcs",
    "box": "box",
    "dabba": "box",
}

STOPWORDS_FOR_NAME = {
    "ka",
    "ke",
    "ki",
    "ko",
    "bhaiya",
    "bhai",
    "ji",
    "aaj",
    "kal",
    "udhaar",
    "udhar",
    "likho",
    "likh",
    "rs",
    "rupay",
    "rupees",
    "rupee",
    "mein",
    "me",
    "se",
}


@dataclass
class ParsedAction:
    intent: str  # udhaar | cash_sale | expense | restock | daily_summary | approve_pending | unclear
    amount_inr: Optional[int] = None
    customer_query: Optional[str] = None
    items: List[str] = field(default_factory=list)
    restock_item: Optional[str] = None
    restock_qty: Optional[int] = None
    restock_unit: str = "packets"
    expense_label: Optional[str] = None
    raw_clause: str = ""
    confidence: float = 0.92


def normalize_spoken_numbers(text: str) -> str:
    """Replace spoken Indian number phrases with digits for easier extraction."""
    lowered = text.lower()
    for phrase in sorted(SPOKEN_NUMBERS.keys(), key=len, reverse=True):
        pattern = r"\b" + re.escape(phrase) + r"\b"
        lowered = re.sub(pattern, str(SPOKEN_NUMBERS[phrase]), lowered)
    return lowered


def extract_amount_inr(clause: str) -> Optional[int]:
    """Extract rupee amount from normalized Hinglish clause."""
    # Look for explicit currency markers first: ₹180, rs 180, 180 rupay
    currency_patterns = [
        r"(?:₹|rs\.?|inr)\s*(\d{1,6})",
        r"(\d{1,6})\s*(?:rupay|rupees|rupee|rs\.?|₹)",
    ]
    for pat in currency_patterns:
        m = re.search(pat, clause, flags=re.IGNORECASE)
        if m:
            return int(m.group(1))

    # Fallback: standalone number not immediately followed by a quantity unit
    for m in re.finditer(r"\b(\d{1,6})\b", clause):
        after = clause[m.end() : m.end() + 14].strip().lower()
        first_word = after.split()[0] if after.split() else ""
        if first_word in UNIT_ALIASES:
            continue
        return int(m.group(1))
    return None


def extract_items(clause: str) -> List[str]:
    """Extract normalized retail item strings like '2 kg Aata (Wheat Flour)'."""
    found: List[str] = []
    # Match "<qty> <unit>? <item>"
    item_keys = sorted(RETAIL_ITEM_ALIASES.keys(), key=len, reverse=True)
    for key in item_keys:
        pattern = (
            r"(?:(\d+)\s*(?:("
            + "|".join(re.escape(u) for u in UNIT_ALIASES.keys())
            + r")\s+)?)?\b"
            + re.escape(key)
            + r"\b"
        )
        m = re.search(pattern, clause, flags=re.IGNORECASE)
        if m:
            qty = m.group(1) or "1"
            raw_unit = (m.group(2) or "").lower()
            unit = UNIT_ALIASES.get(raw_unit, "")
            canonical = RETAIL_ITEM_ALIASES[key]
            label = f"{qty} {unit} {canonical}".strip() if unit else f"{qty} {canonical}"
            if label not in found and canonical not in " ".join(found):
                found.append(label)
    return found


def extract_customer_name(clause: str) -> Optional[str]:
    """Extract customer name from patterns like 'Ramesh bhaiya ka ...' or 'Sunita ji ka ...'."""
    # Pattern 1: "<Name> (bhaiya|ji)? ka/ko"
    m = re.search(
        r"\b([a-zA-Z]{2,20}(?:\s+[a-zA-Z]{2,20})?)\s+(?:bhaiya|bhai|ji|didi|sir|madam)?\s*(?:ka|ke|ki|ko)\b",
        clause,
        flags=re.IGNORECASE,
    )
    if m:
        candidate = m.group(1).strip()
        tokens = [t for t in candidate.split() if t.lower() not in STOPWORDS_FOR_NAME]
        if tokens:
            return " ".join(t.capitalize() for t in tokens)

    # Pattern 2: "udhaar <Name>"
    m2 = re.search(r"\budha+r\s+([a-zA-Z]{2,20}(?:\s+[a-zA-Z]{2,20})?)", clause, flags=re.IGNORECASE)
    if m2:
        tokens = [t for t in m2.group(1).split() if t.lower() not in STOPWORDS_FOR_NAME]
        if tokens:
            return " ".join(t.capitalize() for t in tokens)
    return None


def split_clauses(transcript: str) -> List[str]:
    """Split multi-intent transcripts on sentence boundaries or 'aur' between distinct intents."""
    raw_parts = re.split(r"[.!?;\n]+", transcript.strip())
    clauses: List[str] = []
    for part in raw_parts:
        part = part.strip()
        if not part:
            continue
        # If a single sentence contains both udhaar/sale/expense and restock/order, split it
        if re.search(r"\b(?:order|restock|mangwa|mangwana)\b", part, re.IGNORECASE) and re.search(
            r"\b(?:udha+r|cash|sale|kharcha|expense)\b", part, re.IGNORECASE
        ):
            sub = re.split(r"\b(?:aur|and)\b(?=\s+[^,]*\b(?:order|restock|mangwa))", part, flags=re.IGNORECASE)
            clauses.extend(s.strip() for s in sub if s.strip())
        else:
            clauses.append(part)
    return clauses


def parse_clause(clause: str) -> ParsedAction:
    """Classify and extract entities from a single Hinglish/English clause."""
    norm = normalize_spoken_numbers(clause)
    lower = norm.lower()

    # Check noise / too short / unintelligible
    alpha_tokens = re.findall(r"[a-zA-Z0-9]+", lower)
    if len(alpha_tokens) < 2:
        return ParsedAction(intent="unclear", raw_clause=clause, confidence=0.2)

    # 1. Approval intent
    if re.search(r"\b(?:haan|yes|approve|bhej\s*do|send\s*it|confirm)\b", lower) and len(alpha_tokens) <= 6:
        return ParsedAction(intent="approve_pending", raw_clause=clause, confidence=0.95)

    # 2. Daily summary intent
    if re.search(r"\b(?:hisaab|hisab|summary|baaki|baki|report|aaj\s+ka)\b", lower) and not re.search(
        r"\b(?:likho|add|kharcha|order)\b", lower
    ):
        return ParsedAction(intent="daily_summary", raw_clause=clause, confidence=0.96)

    # 3. Restock intent
    if re.search(r"\b(?:order|restock|mangwa|mangwana|khatam|stock)\b", lower):
        qty = 10
        unit = "packets"
        m_qty = re.search(
            r"(\d{1,4})\s*(packet|packets|pkt|kilo|kg|litre|liter|l|box|dabba|piece|pieces|pcs)?",
            lower,
        )
        if m_qty:
            qty = int(m_qty.group(1))
            if m_qty.group(2):
                unit = UNIT_ALIASES.get(m_qty.group(2).lower(), "packets")

        item_name = None
        for key in sorted(RETAIL_ITEM_ALIASES.keys(), key=len, reverse=True):
            if re.search(r"\b" + re.escape(key) + r"\b", lower):
                item_name = RETAIL_ITEM_ALIASES[key]
                break
        if not item_name:
            item_name = "General Kirana Stock"

        return ParsedAction(
            intent="restock",
            restock_item=item_name,
            restock_qty=qty,
            restock_unit=unit,
            raw_clause=clause,
            confidence=0.93,
        )

    # 4. Expense intent
    if re.search(r"\b(?:kharcha|expense|bill|bijli|rent|kiraya|nasta|chai\s*nasta)\b", lower):
        amount = extract_amount_inr(norm)
        label = "Shop Expense"
        if "bijli" in lower or "electricity" in lower:
            label = "Electricity Bill"
        elif "kiraya" in lower or "rent" in lower:
            label = "Shop Rent"
        elif "nasta" in lower or "tea" in lower:
            label = "Tea & Snacks"
        return ParsedAction(
            intent="expense",
            amount_inr=amount,
            expense_label=label,
            raw_clause=clause,
            confidence=0.91 if amount else 0.55,
        )

    # 5. Cash sale intent
    if re.search(r"\b(?:cash|nagad|bikri|sale)\b", lower) and not re.search(r"\budha+r\b", lower):
        amount = extract_amount_inr(norm)
        items = extract_items(norm)
        return ParsedAction(
            intent="cash_sale",
            amount_inr=amount,
            items=items,
            raw_clause=clause,
            confidence=0.92 if amount else 0.55,
        )

    # 6. Udhaar (credit sale) intent
    if re.search(r"\b(?:udha+r|credit|khata|likho)\b", lower):
        amount = extract_amount_inr(norm)
        customer = extract_customer_name(clause)
        items = extract_items(norm)
        return ParsedAction(
            intent="udhaar",
            amount_inr=amount,
            customer_query=customer,
            items=items,
            raw_clause=clause,
            confidence=0.94 if (amount and customer) else 0.5,
        )

    return ParsedAction(intent="unclear", raw_clause=clause, confidence=0.3)


def analyze_transcript(transcript: str) -> List[ParsedAction]:
    """Parse a full voice transcript into one or more structured actions."""
    clauses = split_clauses(transcript)
    if not clauses:
        return [ParsedAction(intent="unclear", raw_clause=transcript, confidence=0.1)]
    return [parse_clause(c) for c in clauses]
