"""Compares what a tender demands with the facts on record about the company.

Claude reads the tender and says which requirement goes with which fact.
This file does the comparing: amounts, dates and held or not held.
"""

import re
from datetime import date

AMOUNT = re.compile(r"£\s?(\d[\d,]*(?:\.\d+)?)\s*(million|billion|thousand|bn|m|k)?\b", re.IGNORECASE)
SIZES = {"k": 1_000, "thousand": 1_000, "m": 1_000_000, "million": 1_000_000,
         "bn": 1_000_000_000, "billion": 1_000_000_000}


def amounts_in(text):
    """Every amount of money written in the text, in pounds. '£5 million' gives 5000000."""
    found = []
    for number, size in AMOUNT.findall(text):
        found.append(round(float(number.replace(",", "")) * SIZES.get(size.lower(), 1), 2))
    return found


def pounds(amount):
    return f"£{amount:,.0f}"


def judge(fact, quote, amount, needed_until):
    """Decide one requirement. Returns (outcome, detail)."""
    if fact is None:
        return "NO_RECORD", "Nothing on record for this. A person must supply it."
    if not fact["held"]:
        return "FAILS", f'On record as not held. {fact.get("detail", "")}'.strip()

    if amount is not None:
        written = amounts_in(quote)
        if written and amount not in written:
            return "CHECK", (f"The amount sent ({pounds(amount)}) is not in the quoted wording, "
                             f"which says {', '.join(pounds(value) for value in written)}.")
        if fact.get("amount") is None:
            return "CHECK", "The fact on record has no amount to compare."
        if fact["amount"] < amount:
            return "FAILS", (f'On record: {pounds(fact["amount"])}. The tender needs {pounds(amount)}. '
                             f'Short by {pounds(amount - fact["amount"])}.')

    if needed_until is not None and fact.get("expires"):
        expires = date.fromisoformat(fact["expires"])
        if expires < needed_until:
            return "EXPIRES", (f"On record until {expires:%d %B %Y}. "
                               f"The tender needs it on {needed_until:%d %B %Y}.")

    detail = "On record"
    if amount is not None:
        detail += f': {pounds(fact["amount"])} against {pounds(amount)} needed'
    if fact.get("expires"):
        detail += f', valid until {date.fromisoformat(fact["expires"]):%d %B %Y}'
    return "MEETS", detail + "."
