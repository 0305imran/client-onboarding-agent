"""Deterministic PII / PCI detection.

This is a GUARDRAIL written in plain code on purpose: the LLM is never trusted
to decide what is sensitive. Detection uses column-name tokens and value
patterns, and a column flagged here is excluded no matter what the model says.

Known limits (be honest about them in interviews):
  * name-token rules can false-positive (e.g. a column called "store_name")
  * Luhn matches a random long numeric id about 1 time in 10
  * regexes only cover a few patterns (email, US-style phone, card numbers)
A production system would add dictionaries, ML classifiers and sampling at scale.
"""
import re

import pandas as pd

PII_NAME_TOKENS = {
    "email", "mail", "name", "phone", "mobile", "tel", "address", "addr",
    "ssn", "dob", "birthdate", "birthday",
}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
EMAIL_IN_TEXT_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
US_PHONE_RE = re.compile(r"^\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}$")


def tokenize(name: str) -> list[str]:
    """'ShopperID' -> ['shopper','id']; 'txn_id' -> ['txn','id']."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(name))
    return [t for t in re.split(r"[^A-Za-z0-9]+", spaced.lower()) if t]


def luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def looks_like_card_number(value) -> bool:
    s = re.sub(r"[ -]", "", str(value))
    return s.isdigit() and 13 <= len(s) <= 19 and luhn_ok(s)


def detect_pii(column_name: str, values: pd.Series) -> list[str]:
    """Return human-readable reasons this column is sensitive ([] if none)."""
    reasons = []
    hit = sorted(set(tokenize(column_name)) & PII_NAME_TOKENS)
    if hit:
        reasons.append(f"column name suggests personal data ({', '.join(hit)})")

    vals = values.dropna().astype(str).str.strip()
    vals = vals[vals != ""]
    if len(vals):
        if vals.map(lambda v: bool(EMAIL_IN_TEXT_RE.search(v))).any():
            reasons.append("values contain email addresses")
        if vals.map(lambda v: bool(US_PHONE_RE.match(v))).mean() >= 0.5:
            reasons.append("values look like phone numbers")
        if vals.map(looks_like_card_number).any():
            reasons.append("values look like payment card numbers (PCI)")
    return reasons


def mask_value(value, max_len: int = 20) -> str:
    """Replace letters/digits with a shape: 'Ab-1234' -> 'Aa-9999'."""
    out = []
    for ch in str(value)[:max_len]:
        if ch.isdigit():
            out.append("9")
        elif ch.isalpha():
            out.append("A" if ch.isupper() else "a")
        else:
            out.append(ch)
    return "".join(out)
