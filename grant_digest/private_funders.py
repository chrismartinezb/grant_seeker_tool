"""Private funders that aren't searched for: a short, hand-kept list, checked by a person.

Claude scores them like any other call, from the facts below, which are also their "official rules"
(see rules.py). One that was sent is scored and offered again about a year later.
"""

from dataclasses import dataclass
from datetime import date, timedelta

from .models import Call
from .state import Entry

SOURCE = "PRIVADO"
PUBLIC_SOURCE = "ERASMUS+"
PREFIX = "private:"


@dataclass(frozen=True)
class Funder:
    """One entry of the hand-kept list of funders."""

    slug: str  # used to build the id under which the history remembers the funder
    name: str
    link: str
    amount: str
    who: str
    opens: str
    closes: str
    confirmed_open: bool  # False when the official page didn't confirm it is open right now
    checked: str  # ISO date this entry was last checked against the official page
    until: str = ""  # ISO date after which what `closes` says is out of date
    how: tuple[str, ...] = ()  # the steps to apply, as the official page gives them
    documents: tuple[str, ...] = ()
    limits: tuple[str, ...] = ()  # what the funder rules out, and what comes with the money
    public: bool = False  # public money, listed here because no portal that is searched has it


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
        opens="Sin fecha",
        closes="Ahora no aceptan solicitudes nuevas; no dicen cuándo vuelven a abrir",
        confirmed_open=False,
        checked="2026-12-29",
        how=(
            "Cuando vuelvan a abrir, escribir a charitypot@lush.es con un resumen breve del proyecto para recibir el formulario oficial",
            "Rellenar el formulario, con el presupuesto en euros y una línea por concepto dentro del propio formulario",
            "Enviarlo al menos 3 meses antes de necesitar el dinero: suelen decidir en 8-12 semanas",
        ),
        documents=(
            "Datos de la entidad: ingresos y gastos anuales, personal, trayectoria y misión",
            "Trayectoria de las personas clave, si la entidad es nueva",
            "Plan del proyecto con fechas, lugar y personas beneficiarias",
            "Cuenta bancaria a nombre de la entidad",
            "Dos referencias, una de ellas independiente y con correo de su organización",
        ),
        limits=(
            "Ingresos anuales de menos de 300.000 €",
            "No paga salarios ni vuelos, y rara vez cine, teatro o proyectos artísticos",
            "Una ayuda al año por grupo",
            "Cerrado por ahora: su página pide volver a intentarlo más adelante",
        ),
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
        how=(
            "Rellenar el formulario web de registro de interés, que todavía no es una solicitud",
            "Si encaja, invitan a solicitar en su plataforma ADAM (en Action, tras una llamada)",
            "Action: expresión de interés y, si pasa, solicitud completa; se decide en cinco rondas al año",
            "Reflex: solicitud sin fecha límite, con respuesta en unas tres semanas",
        ),
        limits=(
            "Pueden tardar hasta 3 meses en responder al registro de interés",
            "No financia proyectos principalmente artísticos o académicos, ni entidades con presupuesto anual de más de 150.000 €",
            "Da prioridad a grupos liderados por personas con experiencia directa en el problema",
        ),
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
        until="2026-12-31",
        confirmed_open=False,
        checked="2026-12-29",
        how=(
            "Comprobar los requisitos en su web",
            "Rellenar el formulario en línea, en inglés; no aceptan solicitudes por correo: https://thepollinationproject.smapply.us/prog/daily_grants_program",
            "Las solicitudes recibidas antes de fin de mes se revisan al mes siguiente; la decisión tarda 6-12 semanas",
        ),
        documents=(
            "Una persona de referencia que conozca bien el trabajo",
            "Al terminar: informe final y todos los recibos",
        ),
        limits=(
            "Sin personal contratado; permite servicios profesionales puntuales",
            "El proyecto ya debe haber empezado o estar planificado",
            "No paga el tiempo o los servicios de quien solicita ni de su familia",
        ),
    ),
    Funder(
        slug="patagonia-grants",
        name="Patagonia (International Grants)",
        link="https://eu.patagonia.com/lu/en/how-we-fund/",
        amount="Normalmente 10.000-15.000 $",
        who="Organizaciones que trabajan por el medio ambiente, con cuenta bancaria propia; España está "
        "entre los países admitidos",
        opens="",
        closes="Registro cerrado; las rondas de 2026 abrieron en julio y a finales de agosto",
        confirmed_open=False,
        checked="2026-12-29",
        how=(
            "Registrarse cuando se abra una ronda; en 2026 fueron del 13 al 24 de julio y del 31 de "
            "agosto al 11 de septiembre",
            "Si la organización cumple los requisitos, la invitan a presentar la solicitud",
        ),
        limits=(
            "Una propuesta por grupo y año fiscal (del 1 de mayo al 30 de abril)",
            "No financia campañas políticas, presión sobre leyes concretas, edificios ni vehículos",
        ),
    ),
    Funder(
        slug="eu-solidarity-projects",
        name="European Solidarity Corps: Solidarity Projects",
        link="https://youth.europa.eu/solidarity/organisations/solidarity-projects_en",
        amount="630 €/mes de gestión (hasta ~7.560 €), más coaching e inclusión",
        who="Grupo de 5 o más jóvenes de 18-30 años; una entidad puede solicitar en su nombre",
        opens="Convocatoria 2027 publicada",
        closes="18 de febrero de 2027, 12:00 (hora de Bruselas)",
        until="2027-02-18",
        public=True,
        confirmed_open=True,
        checked="2026-12-29",
        how=(
            "Formar un grupo de al menos 5 jóvenes y registrar a todos en el portal del Cuerpo Europeo de Solidaridad",
            "Preparar un proyecto de 2 a 12 meses que empiece entre el 1 de junio y el 31 de diciembre de 2027",
            "Presentar el formulario en línea: https://webgate.ec.europa.eu/app-forms/af-ui-opportunities/#/european-solidarity-corps",
        ),
        limits=(
            "No hacen falta socios en otros países ni sello de calidad",
            "Hay una segunda ronda hasta el 5 de octubre de 2027",
            "Dudas en la Comunidad de Madrid: erasmusplus.juventud@madrid.org",
        ),
    ),
    Funder(
        slug="erasmus-ka210",
        name="Erasmus+ KA210: Small-scale Partnerships",
        link="https://erasmus-plus.ec.europa.eu/erasmus-programme-guide",
        amount="30.000 € o 60.000 € (importe fijo)",
        who="Organizaciones (no grupos informales) de al menos 2 países distintos",
        opens="Convocatoria 2027 publicada",
        closes="9 de marzo de 2027, 12:00 (hora de Bruselas)",
        until="2027-03-09",
        public=True,
        confirmed_open=True,
        checked="2026-12-29",
        how=(
            "Encontrar al menos una organización socia de otro Estado miembro de la UE",
            "Elegir el sector (juventud, educación de personas adultas, escolar o FP) y un importe fijo de 30.000 o 60.000 €",
            "Describir las actividades y qué parte de la ayuda corresponde a cada una",
            "Presentar la solicitud a la Agencia Nacional del país de la entidad solicitante",
        ),
        documents=(
            "Formulario de adhesión y declaración responsable, firmado por las organizaciones participantes",
        ),
        limits=(
            "Puede presentarla cualquier organización participante de la UE, en nombre de las demás",
            "La guía espera cofinanciación, sin decir cuánta: «project budgets are expected to be "
            "co-financed with other funding sources». El coste total debe superar el importe fijo elegido",
            "La guía no pide una antigüedad mínima",
            "Duración de 6 a 24 meses",
            "Los proyectos de deporte van a la agencia europea EACEA, con cierre a las 17:00",
        ),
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
        until="2027-02-11",
        confirmed_open=True,
        checked="2026-12-29",
        how=(
            "Leer las bases en la página de la ayuda",
            "Registrarse con un correo y rellenar el formulario en línea, que se puede guardar y compartir: https://grants.journalismfund.eu/en/sustainable-media-democracy",
        ),
        documents=(
            "Información y documentos de la organización",
            "Información del proyecto",
            "Presupuesto detallado con su plantilla",
        ),
        limits=(
            "Hay una segunda ronda hasta el 10 de junio de 2027, 13:00 (hora de Bruselas)",
        ),
    ),
]


# A little under a year, so the digest of the same month next year includes it again.
REPEAT_AFTER = timedelta(days=335)
# A page confirmed open long ago may have closed since.
TRUSTED_FOR = timedelta(days=180)


def outdated(funder: Funder, today: date) -> bool:
    """Tell whether what is noted about the closing has expired."""
    return bool(funder.until) and today > date.fromisoformat(funder.until)


def status(funder: Funder, today: date) -> str:
    """Return whether to present the funder as open, in Spanish.

    It says "Abierto" only if that was confirmed recently and isn't
    outdated.
    """
    recent = today - date.fromisoformat(funder.checked) <= TRUSTED_FOR
    if funder.confirmed_open and recent and not outdated(funder, today):
        return "Abierto"
    return "Comprueba las fechas"


def due_again(sent: str, today: date) -> bool:
    """Tell whether a funder sent before should be sent again.

    It is counted from when it was sent, so a new calendar year alone
    doesn't repeat the list.
    """
    return bool(sent) and today - date.fromisoformat(sent) >= REPEAT_AFTER


def take_yearly_entries(entries: dict, funder_id: str) -> str:
    """Remove entries saved under the old one-id-per-year scheme.

    Return when the funder was last sent under them, or "", so that it
    isn't sent again.
    """
    old = [key for key in entries if key.startswith(f"{funder_id}:")]
    return max((entries.pop(key).sent for key in old), default="")


def by_id(call_id: str) -> Funder | None:
    """Return the funder with this call id, or None."""
    return next((f for f in FUNDERS if f"{PREFIX}{f.slug}" == call_id), None)


def facts(call_id: str) -> str:
    """Return everything noted about a funder, as text.

    Its details are written from it. Raise KeyError for an unknown id.
    """
    funder = by_id(call_id)
    if not funder:
        raise KeyError(call_id)
    lines = [
        funder.name,
        f"Importe: {funder.amount or 'sin confirmar'}",
        f"Quién puede solicitar: {funder.who or 'sin confirmar'}",
        f"Abre: {funder.opens or 'sin confirmar'}",
        f"Cierra: {funder.closes or 'sin confirmar'}",
        f"Confirmado que está abierto: {'sí' if funder.confirmed_open else 'no'}",
    ]
    for title, items in (
        ("Cómo solicitar", funder.how),
        ("Documentos", funder.documents),
        ("Límites", funder.limits),
    ):
        lines += [f"{title}:", *(f"- {item}" for item in items or ("sin confirmar",))]
    return "\n".join(lines)


def to_call(funder: Funder, today: date) -> Call:
    """Build a Call from a funder, with its status today."""
    if outdated(funder, today):
        deadline = "sin fecha confirmada"
    elif "Cerrado hasta" in funder.closes:  # `until` is then the day before it opens
        deadline = funder.closes
    else:
        deadline = funder.until or funder.closes or funder.opens or "sin fecha fija"
    call_id = f"{PREFIX}{funder.slug}"
    return Call(
        id=call_id,
        source=PUBLIC_SOURCE if funder.public else SOURCE,
        title=funder.name,
        link=funder.link,
        deadline=deadline,
        details=f"{status(funder, today)}\n{facts(call_id)}",
    )


def to_score(entries: dict[str, Entry], settings: str, today: date) -> list[Call]:
    """Return the funders to score.

    They are the new ones, those checked again by a person, those scored
    with other settings and those sent about a year ago. This also
    updates the ``sent`` dates in ``entries`` and removes old-style ids.
    """
    calls = []
    for funder in FUNDERS:
        call = to_call(funder, today)
        sent = take_yearly_entries(entries, call.id)
        entry = entries.get(call.id)
        if entry:
            entry.sent = entry.sent or sent
            again = due_again(entry.sent, today)
            if again:
                entry.sent = ""
            if entry.settings == settings and entry.checked >= funder.checked and not again:
                continue
        elif sent and not due_again(sent, today):
            continue
        calls.append(call)
    return calls
