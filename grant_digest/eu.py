"""EU Funding & Tenders Portal."""

import html
import json
import re
import time
from datetime import date

import requests

from . import prefilter
from .models import Call

SEARCH_URL = "https://api.tech.ec.europa.eu/search-api/prod/rest/search"
PUBLIC_KEY = "SEDIA"  # the portal's own public identifier, not a secret
PUBLIC_PAGE = (
    "https://ec.europa.eu/info/funding-tenders/opportunities/portal/"
    "screen/opportunities/topic-details/{}"
)
SOURCE = "UE"

PAGE_SIZE = 100
MAX_SAFETY_PAGES = 30  # every page is read; this only guards against a runaway loop
# Matches everything: searching by topic words hid most of the open calls.
ANY_TEXT = "***"

# Horizon Europe topics are almost always large research consortia the association could only
# join as a minor partner. Set to False to see them again.
DROP_HORIZON = True

# A separate search for small grants that EU-funded projects pass on themselves (type "8"),
# rather than the Commission's own calls (type "1").
PASS_THROUGH_TYPE = "8"

HTML_TAG = re.compile(r"<[^>]+>")
DETAIL_LENGTH = 1500
DESCRIPTION_LENGTH = 3000  # about half of the official descriptions are shorter than 2,400

PROGRAMMES = {
    "43108390": "Horizon Europe",
    "43152860": "Digital Europe",
    "43252405": "LIFE",
    "43251814": "Creative Europe",
    "43251589": "CERV",
    "43353764": "Erasmus+",
    "44181033": "EDF",
    "43637601": "PPPA",
}


def _search(type_code: str, text: str, max_pages: int) -> list[dict]:
    query = {
        "bool": {
            "must": [
                {"terms": {"type": [type_code]}},
                {"terms": {"status": ["31094501", "31094502"]}},  # forthcoming, open
            ]
        }
    }
    results: list[dict] = []
    for page in range(1, max_pages + 1):
        params: dict[str, str | int] = {
            "apiKey": PUBLIC_KEY,
            "text": text,
            "pageSize": PAGE_SIZE,
            "pageNumber": page,
        }
        response = requests.post(
            SEARCH_URL,
            params=params,
            files={
                "query": (None, json.dumps(query), "application/json"),
                "languages": (None, json.dumps(["en"]), "application/json"),
            },
            timeout=30,
        )
        response.raise_for_status()
        batch = response.json().get("results", [])
        results += batch
        if len(batch) < PAGE_SIZE:  # the last page, or an empty one
            break
        time.sleep(0.3)
    return results


def search() -> list[dict]:
    return _search("1", ANY_TEXT, MAX_SAFETY_PAGES)  # "1" is grant topics


def _first(metadata: dict, key: str) -> str:
    value = metadata.get(key)
    if isinstance(value, list):
        value = value[0] if value else None
    return str(value or "")


def _keywords(metadata: dict) -> str:
    """The first entry is usually just the identifier again, so all are joined."""
    values = metadata.get("keywords") or []
    return ", ".join(values if isinstance(values, list) else [values])[:500]


def _description(metadata: dict) -> str:
    """The official text, which is HTML. Says so when it is missing or cut, so that the model
    doesn't take silence for an answer."""
    text = html.unescape(HTML_TAG.sub(" ", _first(metadata, "descriptionByte")))
    text = " ".join(text.split())
    if not text:
        return "not provided by the portal"
    if len(text) <= DESCRIPTION_LENGTH:
        return text
    return f"{text[:DESCRIPTION_LENGTH].rsplit(' ', 1)[0]} [cut here, the official text is longer]"


def next_deadline(metadata: dict, today: date) -> str | None:
    """The next cut-off still ahead. A call can have several."""
    dates = metadata.get("deadlineDate") or []
    if isinstance(dates, str):
        dates = [dates]
    ahead = sorted(d[:10] for d in dates if d[:10] >= today.isoformat())
    return ahead[0] if ahead else None


def to_call(result: dict, today: date) -> Call | None:
    metadata = result.get("metadata") or {}
    identifier = _first(metadata, "identifier")
    deadline = next_deadline(metadata, today)
    if not identifier or not deadline:
        return None
    if DROP_HORIZON and "HORIZON" in _first(metadata, "typesOfAction").upper():
        return None
    title = _first(metadata, "title")
    if title in ("", identifier):  # some topics only repeat their identifier
        title = _first(metadata, "callTitle") or identifier
    if prefilter.for_individuals(title):
        return None
    programme = _first(metadata, "frameworkProgramme")
    return Call(
        id=f"eu:{identifier}",
        source=SOURCE,
        title=title,
        link=PUBLIC_PAGE.format(identifier.lower()),
        deadline=deadline,
        details="\n".join(
            [
                f"Identifier: {identifier}",
                f"Programme: {PROGRAMMES.get(programme, programme)}",
                f"Type of action: {_first(metadata, 'typesOfAction')}",
                f"Keywords: {_keywords(metadata)}",
                f"Description: {_description(metadata)}",
            ]
        ),
    )


def fetch_open_calls(today: date, seen: set[str]) -> list[Call]:
    calls: dict[str, Call] = {}
    for result in search():
        call = to_call(result, today)
        if call and call.id not in seen:
            calls.setdefault(call.id, call)
    return list(calls.values())


def _plain_text(metadata: dict, key: str) -> str:
    without_tags = HTML_TAG.sub(" ", _first(metadata, key))
    return " ".join(without_tags.split())[:DETAIL_LENGTH]


def search_pass_through() -> list[dict]:
    return _search(PASS_THROUGH_TYPE, ANY_TEXT, MAX_SAFETY_PAGES)


def to_pass_through_call(result: dict, today: date) -> Call | None:
    metadata = result.get("metadata") or {}
    reference = _first(metadata, "REFERENCE")  # identifier is shared by several calls
    deadline = next_deadline(metadata, today)
    if not reference or not deadline:
        return None
    title = _first(metadata, "callTitle") or reference
    if prefilter.for_individuals(title) or prefilter.for_companies(title):
        return None
    return Call(
        id=f"eu:{reference}",
        source=SOURCE,
        title=title,
        link=result.get("url") or _first(metadata, "url"),
        deadline=deadline,
        details="\n".join(
            [
                f"Budget (EUR): {_first(metadata, 'budget') or 'unknown'}",
                f"Description: {_plain_text(metadata, 'description')}",
                f"Who can apply: {_plain_text(metadata, 'beneficiaryAdministration')}",
                f"Destination: {_plain_text(metadata, 'destinationDetails')}",
                f"Further information: {_plain_text(metadata, 'furtherInformation')}",
            ]
        ),
    )


def fetch_pass_through_grants(today: date, seen: set[str]) -> list[Call]:
    calls: dict[str, Call] = {}
    for result in search_pass_through():
        call = to_pass_through_call(result, today)
        if call and call.id not in seen:
            calls.setdefault(call.id, call)
    return list(calls.values())
