"""Spain's national subsidies database (BDNS / infosubvenciones.es)."""

import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import requests

from . import prefilter
from .models import Call

API = "https://www.infosubvenciones.es/bdnstrans/api"
PUBLIC_PAGE = "https://www.infosubvenciones.es/bdnstrans/GE/es/convocatorias/{}"
SOURCE = "BDNS"

LOOKBACK_DAYS = 60
# Who applies, in the words used in the profile, and the portal's codes for each. The portal has
# one code for small companies and the self-employed together.
ASSOCIATION = "asociación"
APPLICANTS = {ASSOCIATION: "2", "empresa": "3", "persona": "1,3"}
UNSPECIFIED = "5"
KIND_NAMES = {
    ASSOCIATION: ("JURÍDICA", "JURIDICA"),
    "empresa": ("PYME",),
    "persona": ("PERSONAS FÍSICAS", "PERSONAS FISICAS"),
}
REGIONS = "1,25,26,27"  # national + Madrid at each NUTS level
MAX_WORKERS = 4
ATTEMPTS = 6
RATE_LIMIT_WAIT = 2.0  # seconds, doubled after each 429: 62 in all before giving up

# Always searched in addition to the active topics, so broader local calls for associations
# and volunteering aren't missed just because they don't mention climate or communication.
# "Exact phrase" (type 1) is used for the two-word phrases so they don't match on either word alone.
FIXED_SEARCHES = [
    ("asociacionismo", 2),
    ("voluntariado", 2),
    ("educacion ambiental", 1),
    ("cultura cientifica", 1),
]

BOCM_DATE = re.compile(r"/(\d{4})/(\d{2})/(\d{2})/")

KEYWORDS = [
    "comunicacion ambiental",
    "comunicacion cambio climatico",
    "sensibilizacion cambio climatico",
    "sensibilizacion ambiental",
    "divulgacion medioambiental",
    "divulgacion cientifica clima",
    "concienciacion medio ambiente",
    "campaña sostenibilidad",
    "campaña sensibilizacion medio ambiente",
    "campaña concienciacion climatica",
    "contenidos digitales sostenibilidad",
    "redes sociales medio ambiente",
    "audiovisual cambio climatico",
    "periodismo ambiental",
    "medios comunicacion sostenibilidad",
    "voluntariado ambiental difusion",
    "participacion ciudadana medio ambiente",
    "transicion ecologica ciudadania",
]


def _get(url: str, params: dict) -> dict:
    """Get JSON from a URL, with a timeout and retries.

    A single bad request shouldn't fail the whole source. BDNS answers
    429 when several threads ask at once, and can keep doing so for a
    while, so a rate limit is waited out for longer each time.
    """
    for attempt in range(ATTEMPTS):
        try:
            response = requests.get(url, params=params, timeout=30)
            response.raise_for_status()
            return response.json()
        except requests.RequestException as error:
            rate_limited = error.response is not None and error.response.status_code == 429
            if attempt == ATTEMPTS - 1 or (attempt and not rate_limited):
                raise
            time.sleep(RATE_LIMIT_WAIT * 2**attempt if rate_limited else 0.5)
    raise AssertionError("unreachable: the last attempt raises")


def beneficiary_codes(applicants: tuple[str, ...]) -> str:
    """Return the portal's beneficiary codes for these applicants.

    The code for an unspecified beneficiary is always included. The
    result is comma-separated, as the search API expects.
    """
    codes = {code for kind in applicants for code in APPLICANTS[kind].split(",")}
    return ",".join(sorted(codes | {UNSPECIFIED}))


def search_ids(
    today: date, keywords: list[str], applicants: tuple[str, ...] = (ASSOCIATION,)
) -> list[str]:
    """Return the numbers of recent calls that match any search.

    Search each keyword and each of FIXED_SEARCHES, for calls received
    in the last LOOKBACK_DAYS. Each number appears once, in the order
    found.
    """
    since = (today - timedelta(days=LOOKBACK_DAYS)).strftime("%d/%m/%Y")
    queries = [(keyword, 2) for keyword in keywords] + FIXED_SEARCHES

    def fetch(query: tuple[str, int]) -> dict:
        """Run one search, given as a phrase and a search type."""
        phrase, kind = query
        return _get(
            f"{API}/convocatorias/busqueda",
            {
                "descripcion": phrase,
                "descripcionTipoBusqueda": kind,
                "vpd": "GE",
                "pageSize": 100,
                "page": 0,
                "order": "fechaRecepcion",
                "direccion": "desc",
                "fechaDesde": since,
                "tiposBeneficiario": beneficiary_codes(applicants),
                "regiones": REGIONS,
            },
        )

    found: dict[str, None] = {}
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        for page in pool.map(fetch, queries):
            for item in page.get("content", []):
                found[str(item["numeroConvocatoria"])] = None
    return list(found)


def fetch_detail(number: str) -> dict:
    """Return everything the portal says about one call."""
    return _get(f"{API}/convocatorias", {"vpd": "GE", "numConv": number})


def bulletin_date(detail: dict) -> str | None:
    """Return the publication date found in a BOCM link.

    Return None if the call has no such link.
    """
    for notice in detail.get("anuncios") or []:
        if "BOCM" in (notice.get("desDiarioOficial") or ""):
            found = BOCM_DATE.search(notice.get("url") or "")
            if found:
                return "-".join(found.groups())
    return None


def _parse_date(value: str | None) -> date | None:
    """Return the date at the start of an ISO string, or None."""
    try:
        return date.fromisoformat((value or "")[:10])
    except ValueError:
        return None


def rejection_reason(
    detail: dict, today: date, applicants: tuple[str, ...] = (ASSOCIATION,)
) -> str | None:
    """Tell why this call can't be applied for.

    Return None if it should be scored.
    """
    kind = (detail.get("tipoConvocatoria") or "").lower()
    if any(word in kind for word in ("directa", "nominativa", "instrumental")):
        return "not competitive"

    # "abierto" is false for some calls whose end date is only given as text
    # ("20 días hábiles desde la publicación"), so it can't be the only test.
    end = _parse_date(detail.get("fechaFinSolicitud"))
    if end:
        if end < today:
            return "closed"
    elif not detail.get("abierto") and not detail.get("textFin"):
        return "closed"

    who = " ".join(
        b.get("descripcion") or "" for b in detail.get("tiposBeneficiarios") or []
    ).upper()
    if who and not any(name in who for kind in applicants for name in KIND_NAMES[kind]):
        return "applicant not eligible"
    if "persona" not in applicants and prefilter.for_individuals(detail.get("descripcion") or ""):
        return "for individuals"
    return None


def to_call(number: str, detail: dict) -> Call:
    """Build a Call from the portal's details of one call.

    If the deadline is only given as text, add the date of its BOCM
    notice when there is one.
    """
    def names(key: str) -> str:
        """Join the descriptions of the items listed under ``key``."""
        return ", ".join(x.get("descripcion") or "" for x in detail.get(key) or [])

    body = detail.get("organo") or {}
    end = _parse_date(detail.get("fechaFinSolicitud"))
    text_end = detail.get("textFin") or "sin fecha publicada"
    if not end:
        published = bulletin_date(detail)
        if published:
            text_end = f"{text_end} (BOCM: {published})"
    return Call(
        id=f"bdns:{number}",
        source=SOURCE,
        title=(detail.get("descripcion") or "").strip(),
        link=PUBLIC_PAGE.format(number),
        deadline=end.isoformat() if end else text_end,
        budget=detail.get("presupuestoTotal") or None,
        details="\n".join(
            [
                f"Funding body: {body.get('nivel3') or body.get('nivel2') or ''}",
                f"Sector: {names('sectores')}",
                f"Eligible applicants: {names('tiposBeneficiarios')}",
                f"Published: {detail.get('fechaRecepcion') or 'unknown'}",
                f"Total budget (EUR): {detail.get('presupuestoTotal') or 'unknown'}",
            ]
        ),
    )


def fetch_open_calls(
    today: date,
    seen: set[str],
    keywords: list[str],
    applicants: tuple[str, ...] = (ASSOCIATION,),
) -> list[Call]:
    """Return the new calls that the applicants could apply for.

    Calls whose id is in ``seen`` are skipped before their details are
    downloaded.
    """
    numbers = [n for n in search_ids(today, keywords, applicants) if f"bdns:{n}" not in seen]
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        details = pool.map(fetch_detail, numbers)
        return [
            to_call(number, detail)
            for number, detail in zip(numbers, details, strict=True)
            if rejection_reason(detail, today, applicants) is None
        ]
