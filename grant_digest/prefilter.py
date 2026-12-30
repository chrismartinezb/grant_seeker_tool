"""Calls an association can't apply for, recognised by title before any AI is used.

Only titles are read, and only clear words, because a call dropped here is never looked at again.
"""

import re

FOR_INDIVIDUALS = re.compile(
    r"scholarship|internship|traineeship|\btuition\b|recruitment cycle|\bstudents?\b"
    r"|master['’]?s? (thesis|programme|degree)"
    # Spanish titles often mention grants that the applicant hands out, so only an early "becas".
    r"|^.{0,60}\bbecas?\b",
    re.IGNORECASE,
)
COMPANIES = re.compile(r"\bm?SMEs?\b|\b[Ss]tart-?[Uu]ps?\b")
NON_PROFITS = re.compile(r"\bNGOs?\b|\bCSOs?\b|civil society|associations?\b|non-?profit", re.I)


def _headline(title: str) -> str:
    """Return the first line of a title, cut to 200 characters.

    Some EU "titles" carry the whole description, which mentions all
    sorts of people.
    """
    return title.strip().split("\n")[0][:200]


def for_individuals(title: str) -> bool:
    """Tell whether the title shows a call for individuals."""
    return bool(FOR_INDIVIDUALS.search(_headline(title)))


def for_companies(title: str) -> bool:
    """Tell whether the title shows a call only for companies."""
    headline = _headline(title)
    return bool(COMPANIES.search(headline)) and not NON_PROFITS.search(headline)
