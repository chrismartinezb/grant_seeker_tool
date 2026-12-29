"""Read the optional search settings at the end of the association's profile.

They live there so that one secret holds everything private about what to look for.
"""

import re
import unicodedata
from dataclasses import dataclass

from . import bdns

SECTION = re.compile(
    r"^#*[ \t]*(palabras de b[uú]squeda|tipos de solicitante)[ \t]*(?::|$)",
    re.IGNORECASE | re.MULTILINE,
)
MAX_WORDS = 40  # each one is a separate, free search


@dataclass(frozen=True)
class Profile:
    text: str  # everything that Claude reads
    words: tuple[str, ...] = tuple(bdns.KEYWORDS)
    applicants: tuple[str, ...] = (bdns.ASSOCIATION,)


def split_words(text: str) -> tuple[str, ...]:
    """One search per line or between commas, as line breaks can get lost when text is pasted."""
    words = [word.strip(" \t-•*")[:80] for word in re.split(r"[\n,;]", text)]
    return tuple(word for word in words if word)[:MAX_WORDS]


def read(text: str) -> Profile:
    """Take the two sections out. Without them, the whole profile is description."""
    text = unicodedata.normalize("NFC", text)
    headings = list(SECTION.finditer(text))
    if not headings:
        return Profile(text)
    found = {}
    for heading, following in zip(headings, [*headings[1:], None]):
        body = text[heading.end() : following.start() if following else None]
        found[heading[1].lower().split()[0]] = body.strip()
    kinds = found.get("tipos", "").lower()
    applicants = tuple(kind for kind in bdns.APPLICANTS if kind in kinds)
    if kinds and not applicants:
        raise ValueError("no known kind of applicant")
    return Profile(
        text[: headings[0].start()].strip(),
        split_words(found.get("palabras", "")) or tuple(bdns.KEYWORDS),
        applicants or (bdns.ASSOCIATION,),
    )
