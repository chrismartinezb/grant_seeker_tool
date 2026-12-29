"""Private funders that aren't searched for: a short, hand-kept list, checked by a person.

No scraping and no AI scoring here. Each one is shown once a year, in its own section of the
monthly digest, using the same history as everything else (see state.py) so there is no second
store of what has already been shown.
"""

from dataclasses import dataclass
from datetime import date

from .models import Call
from .scoring import Verdict

SOURCE = "PRIVADO"


@dataclass(frozen=True)
class Funder:
    slug: str  # used to build one id per year, so each funder is remembered once a year
    name: str
    link: str
    amount: str
    who: str
    opens: str
    closes: str
    confirmed_open: bool  # False when the official page didn't confirm it is open right now
    checked: str  # ISO date this entry was last checked against the official page


# Checked by hand against each funder's own page in December 2026. A field is left empty rather
# than guessed when the page didn't clearly state it.
FUNDERS: list[Funder] = [
    Funder(
        slug="lush-charity-pot",
        name="Lush Charity Pot (España)",
        link="https://weare.lush.com/es/charity-pot-funding-guidelines/",
        amount="100-10.000 € por proyecto (media 2.000-4.000 €)",
        who="Asociaciones de base sin ánimo de lucro de medio ambiente, protección animal o "
        "derechos humanos, gestionadas mayoritariamente por voluntariado",
        opens="Continuo",
        closes="",  # la propia web indica que ahora mismo no acepta solicitudes
        confirmed_open=False,
        checked="2026-12-29",
    ),
    Funder(
        slug="guerrilla-foundation",
        name="Guerrilla Foundation",
        link="https://guerrillafoundation.org/grantmaking/application-process/",
        amount="Action: 10.000-30.000 €; Reflex: 2.000-10.000 €",
        who="Grupos y movimientos activistas de base en Europa, presupuesto anual bajo "
        "150.000 €, sin acceso a financiación institucional",
        opens="Continuo",
        closes="",
        confirmed_open=True,
        checked="2026-12-29",
    ),
    Funder(
        slug="pollination-project",
        name="The Pollination Project",
        link="https://thepollinationproject.org/apply/",
        amount="Proyecto bajo 10.000 $, organización bajo 50.000 $ (importe de la subvención "
        "no confirmado en la web oficial)",
        who="Personas, grupos informales o entidades de cualquier país, lideradas por "
        "voluntariado, primera vez que solicitan",
        opens="1 de enero de 2027",
        closes="Cerrado hasta el 1 de enero de 2027",
        confirmed_open=False,
        checked="2026-12-29",
    ),
    Funder(
        slug="patagonia-grants",
        name="Patagonia (Corporate & International Grants)",
        link="https://www.patagonia.com/how-we-fund/corporate-grant.html",
        amount="",  # la web oficial estaba caída (mantenimiento) en la fecha de revisión
        who="",
        opens="",
        closes="",
        confirmed_open=False,
        checked="2026-12-29",
    ),
    Funder(
        slug="eu-solidarity-projects",
        name="European Solidarity Corps: Solidarity Projects",
        link="https://youth.europa.eu/solidarity/organisations/solidarity-projects_en",
        amount="630 €/mes de gestión (hasta ~7.560 €), más coaching e inclusión",
        who="Grupo de 5 o más jóvenes de 18-30 años; una entidad puede solicitar en su nombre",
        opens="Convocatoria 2027 publicada",
        closes="18 de febrero de 2027, 12:00 (hora de Bruselas)",
        confirmed_open=True,
        checked="2026-12-29",
    ),
    Funder(
        slug="erasmus-ka210",
        name="Erasmus+ KA210: Small-scale Partnerships",
        link="https://erasmus-plus.ec.europa.eu/erasmus-programme-guide",
        amount="30.000 € o 60.000 € (importe fijo)",
        who="Organizaciones (no grupos informales) de al menos 2 países distintos",
        opens="Convocatoria 2027 publicada",
        closes="9 de marzo de 2027, 12:00 (hora de Bruselas)",
        confirmed_open=True,
        checked="2026-12-29",
    ),
    Funder(
        slug="journalismfund-smd",
        name="Journalismfund Europe: Sustainable Media for Democracy",
        link="https://www.journalismfund.eu/sustainable-media-democracy",
        amount="812.500 € por ronda entre ~45 proyectos; importe individual no confirmado",
        who="Medios de comunicación con sede en la UE27, Islandia, Noruega, Liechtenstein o los "
        "Balcanes Occidentales; pensado para medios de noticias, no para ONG en general",
        opens="Convocatoria abierta",
        closes="11 de febrero de 2027, 13:00 CET",
        confirmed_open=True,
        checked="2026-12-29",
    ),
]


def status(funder: Funder) -> str:
    return "Abierto" if funder.confirmed_open else "Comprueba las fechas"


def to_entry(funder: Funder, today: date) -> tuple[Call, Verdict]:
    """A Call/Verdict pair shaped like a scored one, so the history can remember it the same way."""
    call = Call(
        id=f"private:{funder.slug}:{today.year}",
        source=SOURCE,
        title=funder.name,
        link=funder.link,
        deadline=funder.closes or funder.opens or "sin fecha fija",
    )
    reason = " · ".join(part for part in (status(funder), funder.amount, funder.who) if part)
    return call, Verdict(score=10, reason=reason)
