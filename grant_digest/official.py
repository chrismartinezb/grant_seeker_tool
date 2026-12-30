"""Get the full official text of a call, which is where it says how to apply.

Scoring only sees each portal's summary. This reads the rest, and only for calls about to be sent.
"""

import html
import io
import json
import re
from collections import Counter
from dataclasses import dataclass

import pypdf
import requests

from . import bdns, eu, private_funders, webpage

MAX_LENGTH = 100_000  # characters; later pages are mostly annexes and blank forms
MAX_PAGES = 150
MAX_REPEATS = 5  # of the same line in one PDF
MAX_FILE_BYTES = 20_000_000
DOCUMENT_URL = f"{bdns.API}/convocatorias/documentos"
LINK = re.compile(r'<a\s[^>]*?href="(https?://[^"]+)"[^>]*>(.*?)</a>', re.IGNORECASE | re.DOTALL)
# The EU document with who can apply, how much and how. It is a link that comes from the portal's own
# text, so only this exact place on the Commission's site is followed.
CALL_DOCUMENT = re.compile(
    r"https://ec\.europa\.eu/info/funding-tenders/opportunities/docs/[\w./-]*call-(?:fiche|doc)[\w.-]*\.pdf",
    re.IGNORECASE,
)
ZERO_AMOUNT = re.compile(r'"(?:min|max)Contribution": 0, ')  # means that it isn't given
BLOCK_END = re.compile(r"</(?:p|li|div|h\d|tr)>|<br\s*/?>", re.IGNORECASE)

# What the EU portal shows on a call's page: its own calls first, then the pass-through grants.
EU_FIELDS = {
    "descriptionByte": "Description",
    "topicConditions": "Conditions",
    "budgetOverview": "Budget overview",
    "sepTemplate": "Submission",
    "supportInfo": "Support",
    "description": "Description",
    "beneficiaryAdministration": "Who can apply",
    "destinationDetails": "Details",
    "furtherInformation": "Further information",
    "budget": "Total budget (EUR)",
    "duration": "Duration",
}


@dataclass(frozen=True)
class Official:
    """The official text of a call, as far as it could be read."""

    text: str = ""
    apply_link: str = ""  # the funder's own online office, when the portal gives it
    whole: bool = True  # False when some of the official text could not be read


def _cut(text: str) -> tuple[str, bool]:
    """Cut the text to MAX_LENGTH and tell whether all of it fit."""
    return text[:MAX_LENGTH], len(text) <= MAX_LENGTH


def _tidy(text: str) -> str:
    """Collapse extra spaces and drop empty lines."""
    lines = (" ".join(line.split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def _without_page_stamps(text: str) -> str:
    """Drop the lines that a PDF repeats on many pages.

    These are signature stamps, headers and footers.
    """
    lines = text.splitlines()
    times = Counter(lines)
    return "\n".join(line for line in lines if times[line] <= MAX_REPEATS)


def _html_text(value: str) -> str:
    """Turn HTML into plain text that keeps where each link goes.

    That is often the way to apply.
    """
    value = LINK.sub(r"\2 (\1)", value)
    value = eu.HTML_TAG.sub(" ", BLOCK_END.sub("\n", value))
    return _tidy(html.unescape(value))


def web_link(value: object) -> str:
    """Return the value if it is a plain web address, else ""."""
    link = str(value or "").strip()
    return link if re.fullmatch(r"https?://[^\s\"<>]+", link) else ""


def _pdf_text(url: str, params: dict | None = None) -> tuple[str, bool]:
    """Return the text of one PDF and whether it is all of it.

    A scan has no text. A file that is too big, broken or not a PDF
    gives ("", False).
    """
    with requests.get(url, params=params, timeout=60, stream=True, allow_redirects=False) as response:
        response.raise_for_status()
        content = bytearray()
        for chunk in response.iter_content(65_536):
            content += chunk
            if len(content) > MAX_FILE_BYTES:
                return "", False
    if not content.startswith(b"%PDF"):
        return "", False
    try:
        pages = pypdf.PdfReader(io.BytesIO(bytes(content))).pages
        text = _tidy("\n".join(page.extract_text() for page in pages[:MAX_PAGES]))
        return _without_page_stamps(text), bool(text) and len(pages) <= MAX_PAGES
    except Exception:  # a broken PDF can fail in many ways, and must not stop the digest
        return "", False


def _main_text_first(document: dict) -> int:
    """Return a sort key: Spanish text first, annexes last."""
    kind = (document.get("descripcion") or "").casefold()  # chosen from a list by the funder
    if "castellano" in kind or "español" in kind:
        return 0
    return 2 if "anexo" in kind else 1


def from_bdns(number: str) -> Official:
    """Return the official text of a BDNS call.

    It joins the portal's summary, its notices and its PDF documents.
    """
    detail = bdns.fetch_detail(number)
    call = bdns.to_call(number, detail)
    parts = [
        f"Title: {call.title}\nDeadline: {call.deadline}\n{call.details}\n"
        f"Opens: {detail.get('fechaInicioSolicitud') or detail.get('textInicio') or 'unknown'}\n"
        f"Closes: {detail.get('fechaFinSolicitud') or ''} {detail.get('textFin') or ''}"
    ]
    parts += [_html_text(a.get("texto") or "") for a in detail.get("anuncios") or []]
    whole, read_any = True, False
    for document in sorted(detail.get("documentos") or [], key=_main_text_first):
        if sum(map(len, parts)) >= MAX_LENGTH:
            whole = False
            break
        try:
            text, complete = _pdf_text(DOCUMENT_URL, {"idDocumento": document["id"]})
        except requests.RequestException:
            text, complete = "", False
        whole = whole and complete
        read_any = read_any or bool(text)
        parts.append(f"Document: {document.get('nombreFic')}\n{text}" if text else "")
    text, fits = _cut("\n\n".join(filter(None, parts)))
    return Official(text, web_link(detail.get("sedeElectronica")), whole and fits and read_any)


def _eu_text(metadata: dict) -> str:
    """Join the fields that the EU portal shows about a call."""
    parts: list[str] = []
    for key, label in EU_FIELDS.items():
        value = eu._first(metadata, key)
        if not value:
            continue
        if key == "budgetOverview":
            try:
                budget = json.dumps(json.loads(value).get("budgetTopicActionMap"), ensure_ascii=False)
                value = ZERO_AMOUNT.sub("", budget)
            except (ValueError, AttributeError):
                continue
        else:
            value = _html_text(value)
        if not any(value in part for part in parts):  # some fields repeat another one
            parts.append(f"{label}:\n{value}")
    return "\n\n".join(parts)


def _eu_call_document(conditions: str) -> tuple[str, bool]:
    """Read the call document linked from a topic's conditions.

    Return its text and whether it is all of it, or ("", False) if there
    is no such link or it can't be read.
    """
    link = CALL_DOCUMENT.search(conditions)
    if not link or ".." in link[0]:
        return "", False
    try:
        return _pdf_text(link[0])
    except requests.RequestException:
        return "", False


class Reader:
    """Read official texts, from whichever source a call has.

    The EU portal is searched once for all the calls of a run.
    """

    def __init__(self) -> None:
        """Start with nothing read."""
        self._eu: dict[str, dict] | None = None
        self._texts: dict[str, Official] = {}  # read twice: to score a call and to explain it

    def _eu_calls(self) -> dict[str, dict]:
        """Return the metadata of every EU call, searching once."""
        if self._eu is None:
            found: dict[str, dict] = {}
            for result in eu.search():
                metadata = result.get("metadata") or {}
                found.setdefault(f"eu:{eu._first(metadata, 'identifier')}", metadata)
            for result in eu.search_pass_through():
                metadata = result.get("metadata") or {}
                found.setdefault(f"eu:{eu._first(metadata, 'REFERENCE')}", metadata)
            self._eu = found
        return self._eu

    def read(self, call_id: str, link: str = "") -> Official:
        """Return the official text of a call, reading it once.

        ``link`` is needed only for calls found on watched pages. Raise
        RequestException, ValueError or KeyError if the source can't be
        read.
        """
        if call_id not in self._texts:
            self._texts[call_id] = self._read(call_id, link)
        return self._texts[call_id]

    def _read(self, call_id: str, link: str) -> Official:
        """Read the official text from the source named in the id."""
        source, _, number = call_id.partition(":")
        if source == "bdns":
            return from_bdns(number)
        if source == "private":
            return Official(private_funders.facts(call_id))
        # The rules are often in another page or a PDF, so the page alone is never whole.
        if source in ("web", "publicweb"):
            return Official(webpage.fetch(link)[:MAX_LENGTH], whole=False)
        metadata = self._eu_calls()[call_id]
        dates = ", ".join(d[:10] for d in metadata.get("deadlineDate") or [])
        body = _eu_text(metadata)
        whole = bool(body)
        if "COMPETITIVE_CALL" not in call_id:  # the Commission's own calls keep the rules in a PDF
            document, whole = _eu_call_document(eu._first(metadata, "topicConditions"))
            body = f"{body}\n\nCall document:\n{document}" if document else body
        text, fits = _cut(f"Deadlines: {dates}\n\n{body}")
        return Official(text, whole=whole and fits)
