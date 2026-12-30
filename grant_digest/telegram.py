"""Build the digest and send it through a Telegram bot."""

import time
from html import escape

import requests

from .discover import Suggestion
from .guide import Guide, sections
from .models import Call
from .rules import shorten
from .scoring import MAX_SCORE, Verdict

MAX_REASON = 2000
MAX_LENGTH = 4096  # Telegram's limit for one message
PAUSE = 1.0  # seconds between messages; Telegram asks for no more than one a second per chat
NO_DETAILS = "Esta vez no se pudieron preparar los detalles: consulta el enlace."


class TelegramError(RuntimeError):
    """Telegram couldn't be reached or refused a request.

    Its message never holds the bot's token.
    """


def format_match(call: Call, verdict: Verdict) -> str:
    """Return the Telegram HTML summary of one scored call."""
    return (
        f"<b>{verdict.score}/{MAX_SCORE} · {escape(call.source)}</b>\n"
        f'<a href="{escape(call.link)}">{escape(call.title[:300])}</a>\n'
        f"Plazo: {escape(call.deadline[:200])}\n"
        f"{escape(shorten(verdict.reason, MAX_REASON))}"
    )


def format_suggestion(row: Suggestion) -> str:
    """Return the Telegram HTML for one suggested funder."""
    return (
        f"<b>{escape(row.name[:200])}</b>\n"
        f'<a href="{escape(row.link)}">{escape(row.link)}</a>\n'
        f"{escape(row.why[:500])}"
    )


def with_details(summary: str, guide: Guide | None) -> list[str]:
    """Return the blocks that show a call and its details.

    Use one block if it fits in a message; otherwise one per section, so
    none is cut in half.
    """
    if not guide:
        return [f"{summary}\n{NO_DETAILS}"]
    blocks = [summary]
    for heading, lines in sections(guide):
        blocks.append("\n".join([f"<b>{escape(heading)}</b>", *map(escape, lines)]))
    if guide.apply_link:
        blocks.append(f'<a href="{escape(guide.apply_link)}">Web para solicitarla</a>')
    whole = "\n\n".join(blocks)
    if len(whole) <= MAX_LENGTH:
        return [whole]
    # A section is only longer than a message when its text is full of characters to escape.
    return [part for block in blocks for part in ([block] if len(block) <= MAX_LENGTH else block.split("\n"))]


def build_messages(
    matches: list[tuple[Call, Verdict]],
    problems: list[str],
    usage: str = "",
    monthly: bool = True,
    guides: dict[str, Guide] | None = None,
    suggestions: list[Suggestion] | None = None,
) -> list[str]:
    """Lay out the digest or notice as Telegram messages.

    Each message is at most MAX_LENGTH characters. ``matches`` are
    ranked by score, followed by suggestions, problems and the usage
    line.
    """
    guides = guides or {}
    if monthly and matches:
        header = f"<b>Resumen del mes: {len(matches)} convocatorias nuevas</b>"
    elif monthly:
        header = "<b>Resumen del mes: no hay convocatorias nuevas que encajen.</b>"
    elif matches:
        header = f"<b>No esperan al resumen mensual: {len(matches)} convocatorias</b>"
    else:
        header = "<b>Aviso de la revisión semanal</b>"
    ranked = sorted(matches, key=lambda m: m[1].score, reverse=True)
    blocks = [header]
    for c, v in ranked:
        blocks += with_details(format_match(c, v), guides.get(c.id))
    if matches:
        blocks.append("Comprueba siempre las bases oficiales antes de solicitar.")
    if suggestions:
        blocks.append(f"<b>Fundaciones nuevas que se podrían vigilar: {len(suggestions)}</b>")
        blocks += map(format_suggestion, suggestions)
        blocks.append(
            "Para vigilar una, escribe «sí» en su fila de data/funders.csv, en la columna watch. "
            "Con «no», o en blanco, no se vigila."
        )
    blocks += [f"⚠️ {escape(p)}" for p in problems]
    if usage:
        blocks.append(f"<i>{escape(usage)}</i>")

    messages = [""]
    for block in blocks:
        joined = f"{messages[-1]}\n\n{block}" if messages[-1] else block
        if len(joined) <= MAX_LENGTH:
            messages[-1] = joined
        else:
            messages.append(block)
    return messages


def _request(token: str, method: str, payload: dict) -> dict:
    """Call one method of the Telegram bot API.

    Raise TelegramError on any failure, without the URL.
    """
    # The token is part of the URL, and requests puts URLs in its errors, so
    # errors are replaced ("from None") to keep it out of the public log.
    try:
        response = requests.post(
            f"https://api.telegram.org/bot{token}/{method}", json=payload, timeout=30
        )
    except requests.RequestException as error:
        raise TelegramError(f"could not reach Telegram ({type(error).__name__})") from None
    if not response.ok:
        raise TelegramError(f"Telegram refused {method} (HTTP {response.status_code})")
    return response.json()


def send(token: str, chat_id: str, messages: list[str]) -> None:
    """Send the messages in order, pausing between them."""
    for position, message in enumerate(messages):
        if position:
            time.sleep(PAUSE)
        _request(
            token,
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": message,
                "parse_mode": "HTML",
                "link_preview_options": {"is_disabled": True},
            },
        )
