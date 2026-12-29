"""EU Funding & Tenders Portal."""

import json
import time
from datetime import date

import requests

from .models import Call

SEARCH_URL = "https://api.tech.ec.europa.eu/search-api/prod/rest/search"
PUBLIC_KEY = "SEDIA"  # the portal's own public identifier, not a secret
PUBLIC_PAGE = (
    "https://ec.europa.eu/info/funding-tenders/opportunities/portal/"
    "screen/opportunities/topic-details/{}"
)
SOURCE = "UE"

SEARCH_TEXT = "climate communication awareness citizens engagement"
MAX_PAGES = 3
PAGE_SIZE = 100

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


def search(text: str) -> list[dict]:
    query = {
        "bool": {
            "must": [
                {"terms": {"type": ["1"]}},  # grant topics
                {"terms": {"status": ["31094501", "31094502"]}},  # forthcoming, open
            ]
        }
    }
    results: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        response = requests.post(
            SEARCH_URL,
            params={
                "apiKey": PUBLIC_KEY,
                "text": text,
                "pageSize": PAGE_SIZE,
                "pageNumber": page,
            },
            files={
                "query": (None, json.dumps(query), "application/json"),
                "languages": (None, json.dumps(["en"]), "application/json"),
            },
            timeout=30,
        )
        response.raise_for_status()
        batch = response.json().get("results", [])
        results += batch
        if len(batch) < PAGE_SIZE:
            break
        time.sleep(0.3)
    return results


def _first(metadata: dict, key: str) -> str:
    value = metadata.get(key)
    if isinstance(value, list):
        value = value[0] if value else None
    return str(value or "")


def _keywords(metadata: dict) -> str:
    """The first entry is usually just the identifier again, so all are joined."""
    values = metadata.get("keywords") or []
    return ", ".join(values if isinstance(values, list) else [values])[:500]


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
    title = _first(metadata, "title")
    if title in ("", identifier):  # some topics only repeat their identifier
        title = _first(metadata, "callTitle") or identifier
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
            ]
        ),
    )


def fetch_open_calls(today: date, seen: set[str], text: str) -> list[Call]:
    calls: dict[str, Call] = {}
    for result in search(text):
        call = to_call(result, today)
        if call and call.id not in seen:
            calls.setdefault(call.id, call)
    return list(calls.values())
