"""Read the optional settings at the end of the association's profile.

They live there so that one secret holds everything private about what to look for. Calls that break
one of these settings are discarded without paying for the AI.
"""

import re
import unicodedata
from dataclasses import dataclass

from . import bdns
from .models import Call

SECTION = re.compile(
    r"^#*[ \t]*(palabras de b[uú]squeda|tipos de solicitante|descartar si el t[ií]tulo dice"
    r"|importe m[ií]nimo)[ \t]*(?::|$)",
    re.IGNORECASE | re.MULTILINE,
)
MAX_WORDS = 40  # each one is a separate, free search


@dataclass(frozen=True)
class Profile:
    """The association's description and its search settings."""

    text: str  # everything that Claude reads
    words: tuple[str, ...] = tuple(bdns.KEYWORDS)
    applicants: tuple[str, ...] = (bdns.ASSOCIATION,)
    unwanted: tuple[str, ...] = ()  # words in a title that rule the call out
    minimum: float = 0  # EUR; a whole call with less money than this is of no use

    def discards(self, call: Call) -> str:
        """Tell why a call needs no AI to be ruled out.

        Return the reason in Spanish, or "" if the call isn't ruled out.
        """
        title = _bare(call.title)
        for words in self.unwanted:
            if _bare(words) in title:
                return f"TEMA: el perfil descarta siempre «{words}»."
        if call.budget and call.budget < self.minimum:
            return f"IMPORTE: toda la convocatoria reparte {call.budget:.0f} €, menos del mínimo del perfil."
        return ""


def _bare(text: str) -> str:
    """Return the text without case, accents or extra spaces."""
    letters = unicodedata.normalize("NFD", text.casefold())
    return " ".join("".join(c for c in letters if not unicodedata.combining(c)).split())


def split_words(text: str) -> tuple[str, ...]:
    """Split search words written one per line or between commas.

    Line breaks can get lost when text is pasted. At most MAX_WORDS are
    kept.
    """
    words = [word.strip(" \t-•*")[:80] for word in re.split(r"[\n,;]", text)]
    return tuple(word for word in words if word)[:MAX_WORDS]


def read(text: str) -> Profile:
    """Take the settings out of the profile's text.

    Without them, the whole profile is description. Raise ValueError if
    a setting can't be understood.
    """
    text = unicodedata.normalize("NFC", text)
    headings = list(SECTION.finditer(text))
    if not headings:
        return Profile(text)
    found = {}
    for heading, following in zip(headings, [*headings[1:], None], strict=True):
        body = text[heading.end() : following.start() if following else None]
        found[heading[1].lower().split()[0]] = body.strip()
    kinds = found.get("tipos", "").lower()
    applicants = tuple(kind for kind in bdns.APPLICANTS if kind in kinds)
    if kinds and not applicants:
        raise ValueError("no known kind of applicant")
    amount = re.sub(r"[.\s€]|EUR", "", found.get("importe", ""))  # 3.000 € is 3000
    if amount and not amount.isdigit():
        raise ValueError("the minimum amount is not a whole number")
    return Profile(
        text[: headings[0].start()].strip(),
        split_words(found.get("palabras", "")) or tuple(bdns.KEYWORDS),
        applicants or (bdns.ASSOCIATION,),
        split_words(found.get("descartar", "")),
        float(amount or 0),
    )
