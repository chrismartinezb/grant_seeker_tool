"""Recognise the next edition of a grant that was good but came too late to apply for."""

import re
import unicodedata
from datetime import date, timedelta
from difflib import SequenceMatcher

from .state import Entry

SIMILAR = 0.9  # between titles without dates; the portals number each edition differently
NO_DATE = timedelta(days=90)  # how long a call with a deadline given only as text counts as open
ASKED_FOR = re.compile(r"\bplazo\b.{0,3}(?:\by\b|[.,:]|$)|pr[oó]xima edici[oó]n", re.IGNORECASE)
DATES = re.compile(
    r"\d+|\b(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre"
    r"|diciembre|[ivxl]+)\b"
)


def wanted_again(reason: str) -> bool:
    """Tell whether the team wants the next edition of a grant.

    That is the case when their comment gives the deadline as a reason
    or asks for the next edition.
    """
    return bool(ASKED_FOR.search(reason))


def _undated(text: str) -> str:
    """Return the text without dates, accents or punctuation."""
    letters = unicodedata.normalize("NFD", text.casefold())
    bare = "".join(c for c in letters if not unicodedata.combining(c))
    return " ".join(re.sub(r"[\W_]+", " ", DATES.sub(" ", bare)).split())


def _over(entry: Entry, today: date) -> bool:
    """Tell whether a saved call has closed.

    A deadline given only as text counts as open for NO_DATE after the
    call was checked.
    """
    closes = entry.call.closes or date.fromisoformat(entry.checked) + NO_DATE
    return closes < today


def _same_grant(one: Entry, other: Entry) -> bool:
    """Tell whether two saved calls look like one recurring grant."""
    if one.source != other.source:
        return False
    if one.id.startswith("eu:") and _undated(one.id) == _undated(other.id):
        return True  # such as CREA-CROSS-2027-X and CREA-CROSS-2028-X
    titles = _undated(one.title), _undated(other.title)
    return all(titles) and SequenceMatcher(None, *titles, autojunk=False).ratio() >= SIMILAR


def earlier_edition(entry: Entry, saved: list[Entry], today: date) -> Entry | None:
    """Return the closed call that this one is a new edition of.

    Look among ``saved`` and return None if none matches.
    """
    return next(
        (old for old in saved if old.id != entry.id and _over(old, today) and _same_grant(entry, old)),
        None,
    )
