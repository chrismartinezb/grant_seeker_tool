"""Spain's national subsidies database (BDNS / infosubvenciones.es)."""

import time
from datetime import date, timedelta

import requests

from .models import Call

API = "https://www.infosubvenciones.es/bdnstrans/api"
PUBLIC_PAGE = "https://www.infosubvenciones.es/bdnstrans/GE/es/convocatorias/{}"
SOURCE = "BDNS"

LOOKBACK_DAYS = 60
BENEFICIARY_TYPES = "2,5"
REGIONS = "1,25,26,27"  # national + Madrid at each NUTS level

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


def search_ids(today: date, keywords: list[str]) -> list[str]:
    since = (today - timedelta(days=LOOKBACK_DAYS)).strftime("%d/%m/%Y")
    found: dict[str, None] = {}
    for keyword in keywords:
        response = requests.get(
            f"{API}/convocatorias/busqueda",
            params={
                "descripcion": keyword,
                "descripcionTipoBusqueda": 2,  # match any word
                "vpd": "GE",
                "pageSize": 100,
                "page": 0,
                "order": "fechaRecepcion",
                "direccion": "desc",
                "fechaDesde": since,
                "tiposBeneficiario": BENEFICIARY_TYPES,
                "regiones": REGIONS,
            },
            timeout=30,
        )
        response.raise_for_status()
        for item in response.json().get("content", []):
            found[str(item["numeroConvocatoria"])] = None
        time.sleep(0.2)
    return list(found)


def fetch_detail(number: str) -> dict:
    response = requests.get(
        f"{API}/convocatorias", params={"vpd": "GE", "numConv": number}, timeout=30
    )
    response.raise_for_status()
    return response.json()


def _parse_date(value: str | None) -> date | None:
    try:
        return date.fromisoformat((value or "")[:10])
    except ValueError:
        return None


def rejection_reason(detail: dict, today: date) -> str | None:
    """Why this call can't be applied for, or None if it should be scored."""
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
    if who and "JURÍDICA" not in who and "JURIDICA" not in who:
        return "legal entities not eligible"
    return None


def to_call(number: str, detail: dict) -> Call:
    def names(key: str) -> str:
        return ", ".join(x.get("descripcion") or "" for x in detail.get(key) or [])

    body = detail.get("organo") or {}
    end = _parse_date(detail.get("fechaFinSolicitud"))
    return Call(
        id=f"bdns:{number}",
        source=SOURCE,
        title=(detail.get("descripcion") or "").strip(),
        link=PUBLIC_PAGE.format(number),
        deadline=end.isoformat() if end else detail.get("textFin") or "sin fecha publicada",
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


def fetch_open_calls(today: date, seen: set[str], keywords: list[str]) -> list[Call]:
    calls = []
    for number in search_ids(today, keywords):
        if f"bdns:{number}" in seen:
            continue
        detail = fetch_detail(number)
        if rejection_reason(detail, today) is None:
            calls.append(to_call(number, detail))
        time.sleep(0.2)
    return calls
