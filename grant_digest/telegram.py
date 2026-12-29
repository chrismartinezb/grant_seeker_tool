"""Build the digest and send it through a Telegram bot."""

from html import escape

import requests

from .models import Call
from .private_funders import SOURCE as PRIVATE_SOURCE
from .scoring import Verdict

MAX_LENGTH = 4096  # Telegram's limit for one message


class TelegramError(RuntimeError):
    pass


def format_match(call: Call, verdict: Verdict) -> str:
    return (
        f"<b>{verdict.score}/10 · {escape(call.source)}</b>\n"
        f'<a href="{escape(call.link)}">{escape(call.title[:300])}</a>\n'
        f"Plazo: {escape(call.deadline[:200])}\n"
        f"{escape(verdict.reason[:500])}"
    )


def format_private(call: Call, verdict: Verdict) -> str:
    """Private funders aren't scored by the AI, so no score is shown."""
    return (
        f"<b>{escape(call.title[:300])}</b>\n"
        f'<a href="{escape(call.link)}">{escape(call.link)}</a>\n'
        f"Plazo: {escape(call.deadline[:200])}\n"
        f"{escape(verdict.reason[:500])}"
    )


def build_messages(
    matches: list[tuple[Call, Verdict]],
    problems: list[str],
    usage: str = "",
    monthly: bool = True,
) -> list[str]:
    ai_matches = [(c, v) for c, v in matches if c.source != PRIVATE_SOURCE]
    private_matches = [(c, v) for c, v in matches if c.source == PRIVATE_SOURCE]

    if monthly and ai_matches:
        header = f"<b>Resumen del mes: {len(ai_matches)} convocatorias nuevas</b>"
    elif monthly:
        header = "<b>Resumen del mes: no hay convocatorias nuevas que encajen.</b>"
    elif ai_matches:
        header = f"<b>No esperan al resumen mensual: {len(ai_matches)} convocatorias</b>"
    else:
        header = "<b>Aviso de la revisión semanal</b>"
    ranked = sorted(ai_matches, key=lambda m: m[1].score, reverse=True)
    blocks = [header, *(format_match(c, v) for c, v in ranked)]
    if ai_matches:
        blocks.append("Comprueba siempre las bases oficiales antes de solicitar.")
    if private_matches:
        blocks.append(f"<b>Fundaciones y becas privadas: {len(private_matches)}</b>")
        blocks += [format_private(c, v) for c, v in private_matches]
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
    for message in messages:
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


def pinned_message(token: str, chat_id: str) -> tuple[str, bool]:
    """The text pinned in the chat, and whether its author may change the settings.

    In a private chat that is the person the bot talks to. In a group it is an admin,
    because by default any member of a group can pin messages.
    """
    chat = _request(token, "getChat", {"chat_id": chat_id})["result"]
    message = chat.get("pinned_message") or {}
    text = message.get("text") or ""
    if not text:
        return "", False
    if (message.get("sender_chat") or {}).get("id") == chat["id"]:
        return text, True  # an admin posting anonymously, as the group itself
    author = (message.get("from") or {}).get("id")
    if author is None or message.get("sender_chat"):
        return text, False
    if chat["type"] == "private":
        return text, author == chat["id"]
    admins = _request(token, "getChatAdministrators", {"chat_id": chat_id})["result"]
    return text, author in {admin["user"]["id"] for admin in admins}
