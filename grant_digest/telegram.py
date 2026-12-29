"""Build the digest and send it through a Telegram bot."""

from html import escape

import requests

from .models import Call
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


def build_messages(
    matches: list[tuple[Call, Verdict]], problems: list[str], usage: str = ""
) -> list[str]:
    if matches:
        header = f"<b>Convocatorias de la semana: {len(matches)}</b>"
    else:
        header = "<b>Esta semana no hay convocatorias nuevas que encajen.</b>"
    ranked = sorted(matches, key=lambda m: m[1].score, reverse=True)
    blocks = [header, *(format_match(c, v) for c, v in ranked)]
    if matches:
        blocks.append("Comprueba siempre las bases oficiales antes de solicitar.")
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


def send(token: str, chat_id: str, messages: list[str]) -> None:
    for message in messages:
        # The token is part of the URL, and requests puts URLs in its errors, so
        # errors are replaced ("from None") to keep it out of the public log.
        try:
            response = requests.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={
                    "chat_id": chat_id,
                    "text": message,
                    "parse_mode": "HTML",
                    "link_preview_options": {"is_disabled": True},
                },
                timeout=30,
            )
        except requests.RequestException as error:
            raise TelegramError(f"could not reach Telegram ({type(error).__name__})") from None
        if not response.ok:
            raise TelegramError(f"Telegram refused the message (HTTP {response.status_code})")
