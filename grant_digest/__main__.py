import argparse
import os
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path

import anthropic
import requests

from . import bdns, editions, eu, private_funders, scoring, settings, telegram, timing
from .feedback import Feedback
from .guide import SHARE_OF_BUDGET, Guides
from .models import Call
from .state import Entry, History
from .usage import Budget, LimitReached, limit_from_env

NEW_EDITION = "Parece una nueva edición"

SOURCES = {
    "BDNS": lambda today, seen, terms: bdns.fetch_open_calls(today, seen, terms.bdns, terms.applicants),
    "UE": lambda today, seen, terms: eu.fetch_open_calls(today, seen),
    "UE-TERCEROS": lambda today, seen, terms: eu.fetch_pass_through_grants(today, seen),
}


def load_profile() -> str:
    """The real profile comes from a secret; the file is for trying the tool locally."""
    profile = os.environ.get("ORG_PROFILE", "").strip()
    if profile:
        return profile
    if os.environ.get("GITHUB_ACTIONS"):
        sys.exit("The ORG_PROFILE secret is missing.")
    return Path(os.environ.get("PROFILE_PATH", "profile.example.md")).read_text(encoding="utf-8")


def read_settings(token: str, chat_id: str) -> tuple[settings.Settings, list[str]]:
    """What the team pinned in the chat, if anything, and problems to report."""
    if not (token and chat_id):  # trying the tool locally without a bot
        return settings.Settings(), []
    text, allowed = telegram.pinned_message(token, chat_id)
    wanted = settings.parse(text)
    if wanted and not allowed:
        return settings.Settings(), [
            "Se ignoró el mensaje fijado: solo puede cambiar la búsqueda un administrador."
        ]
    return wanted or settings.Settings(), []


def describe_search(wanted: settings.Settings, terms: settings.Search, pinned: bool = True) -> str:
    if not wanted.looking_for:
        return "Búsqueda: temas por defecto" + (" y descripción fijada" if wanted.about else "")
    words = ", ".join(terms.bdns)
    where = f"el mensaje fijado: {wanted.looking_for[:300]}" if pinned else "el perfil guardado"
    return f"Búsqueda según {where}\nPalabras: {words[:900]}"


def cannot_wait(entry: Entry, today: date) -> bool:
    return entry.source != private_funders.SOURCE and timing.cannot_wait(entry.call, today)


def soonest_first(call: Call) -> str:
    """Deadlines given only as text come first, because they are often short."""
    return call.deadline if call.deadline[:4].isdigit() else ""


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="grant_digest", description="Check for grants and send what is due."
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="print the digest instead of sending it"
    )
    parser.add_argument(
        "--digest", action="store_true", help="send the monthly digest now, even if it isn't due"
    )
    parser.add_argument(
        "--data", type=Path, default=Path("data"), help="folder of the history, which is private"
    )
    args = parser.parse_args()

    if args.dry_run and os.environ.get("GITHUB_ACTIONS"):
        sys.exit("--dry-run would print the results in a public log. Run it locally.")
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not args.dry_run and not (token and chat_id):
        sys.exit("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are required.")

    profile = load_profile()
    try:
        saved = settings.read_profile(profile)
    except ValueError as error:
        sys.exit(f"The profile can't be read: {error}.")
    budget = Budget(limit_from_env())
    client = anthropic.Anthropic()
    history = History(args.data)
    today = date.today()
    monthly = args.digest or timing.digest_is_due(history.last_digest, today)

    # From here on, log counts only: titles, scores, reasons and settings must stay private.
    wanted, problems = read_settings(token, chat_id)
    current = settings.fingerprint(token, profile, wanted)
    pinned = bool(wanted.looking_for)
    if not pinned:
        wanted = replace(wanted, looking_for=saved.looking_for)
    seen = history.checked_with(current)
    if history.entries and not seen:
        print("The settings or the scoring changed: every open call is checked again")
        when = "" if monthly else " Lo que encaje llegará en el próximo resumen mensual."
        problems.append(f"La búsqueda o la forma de evaluar ha cambiado: se revisa todo de nuevo.{when}")
    try:
        words = list(saved.words) if saved.words and not pinned else None
        terms = settings.Search(
            words or settings.search_terms(client, budget, wanted.looking_for).bdns, saved.applicants
        )
    except (LimitReached, anthropic.APIError, ValueError) as error:
        # Searching for the old topics instead would send grants nobody asked for.
        if not args.dry_run:
            problems.append("No se pudo preparar la búsqueda; se reintentará la próxima vez.")
            telegram.send(token, chat_id, telegram.build_messages([], problems, monthly=False))
        sys.exit(f"Could not prepare the search ({type(error).__name__}).")
    profile = settings.merge_profile(saved.text, wanted)

    calls, failed = [], 0
    for name, fetch in SOURCES.items():
        try:
            found = fetch(today, seen, terms)
        except (requests.RequestException, ValueError, KeyError) as error:
            print(f"{name}: failed ({type(error).__name__})")
            failed += 1
            problems.append(f"No se pudo consultar {name} esta semana.")
            continue
        print(f"{name}: {len(found)} new open calls")
        calls += found
    if failed == len(SOURCES):
        if not args.dry_run:
            telegram.send(token, chat_id, telegram.build_messages([], problems, monthly=False))
        sys.exit("Every source failed.")

    # Shown to the model as examples for new calls. It isn't in the fingerprint, so a comment
    # never pays for old calls again.
    team = Feedback(args.data)
    team.load()
    examples = team.prompt()

    def judge(some: list[Call]) -> tuple[list[scoring.Outcome], BaseException | None]:
        return scoring.score_all(
            client, budget, profile, some, today, wanted.looking_for, feedback=examples
        )

    calls.sort(key=soonest_first)
    # Threads only compute verdicts; this thread is the only one writing to the history,
    # in the same order as `calls`, so the saved order doesn't depend on which call finished first.
    with budget.holding(SHARE_OF_BUDGET):
        outcomes, stopped = judge(calls)
    checked = unscored = left = 0
    for call, outcome in zip(calls, outcomes, strict=True):
        if outcome.status == "scored":
            history.record(call, outcome.verdict, today, current)
            checked += 1
        elif outcome.status == "unusable":
            unscored += 1
        else:  # "stopped": not reached, so it stays out of the saved list for next time
            left += 1
    if left:
        why = (
            f"se alcanzó el límite de gasto de ${budget.limit:.2f}"
            if isinstance(stopped, LimitReached)
            else "falló el servicio de IA"
        )
        problems.append(f"Quedan {left} convocatorias para la próxima vez: {why}.")
        print(f"Stopped early ({type(stopped).__name__}), {left} calls left for next time")
    if unscored:
        problems.append(f"{unscored} convocatorias sin evaluar; se reintentará.")
    print(f"Scored {checked} calls, {unscored} could not be scored")

    if monthly:
        # No AI and no network here: a fixed list, re-recorded so it survives a settings change.
        for funder in private_funders.FUNDERS:
            call, verdict = private_funders.to_entry(funder, today)
            sent = private_funders.take_yearly_entries(history.entries, call.id)
            history.record(call, verdict, today, current)
            entry = history.entries[call.id]
            entry.sent = entry.sent or sent
            if private_funders.due_again(entry.sent, today):
                entry.sent = ""

    if not args.dry_run:
        history.save()  # before sending, so a failed send doesn't pay for the scores again
        team.add_new(
            [e for e in history.entries.values() if e.settings == current],
            today,
            judge=lambda some: judge(some)[0],
        )
        team.save()
    problems += team.problems

    # A new edition of a grant that came too late is always sent, and straight away.
    asked = {a.id for a in team.answers.values() if editions.wanted_again(a.reason)}
    watched = [e for e in history.entries.values() if e.too_late or e.id in asked]
    reopened = set()
    for entry in history.waiting(current, 0, today):
        old = editions.earlier_edition(entry, watched, today)
        if old and entry.source != private_funders.SOURCE:
            reopened.add(entry.id)
            if not entry.reason.startswith(NEW_EDITION):
                entry.reason = f"{NEW_EDITION} de «{old.title[:120]}», que se guardó. {entry.reason}"

    due = [
        entry
        for entry in history.waiting(current, 0, today)
        if entry.id in reopened
        or (entry.score >= scoring.MIN_SCORE and (monthly or cannot_wait(entry, today)))
    ]
    # Best first and private funders last, in case the limit is reached on the way.
    due.sort(key=lambda e: (e.source == private_funders.SOURCE, -e.score))
    guides = Guides(args.data)
    without = guides.write_missing(
        client, budget, profile, [e.call for e in due], today, current, wanted.looking_for
    )
    print(f"Details: {len(due) - without} of {len(due)} calls to send have them")
    if not args.dry_run:
        guides.save()  # before sending, for the same reason as the history

    usage = f"Uso de IA: {budget.calls} consultas, ${budget.spent:.2f} de ${budget.limit:.2f}"
    footer = "\n".join(filter(None, [describe_search(wanted, terms, pinned), team.summary(), usage]))
    messages = telegram.build_messages(
        [(entry.call, entry.verdict) for entry in due],
        problems,
        footer,
        monthly,
        {entry.id: guide for entry in due if (guide := guides.get(entry.id, current))},
    )
    if args.dry_run:
        print("\n\n".join(messages))
        return
    if monthly or due or problems:
        telegram.send(token, chat_id, messages)
        for entry in due:
            entry.sent = today.isoformat()
        if monthly:
            history.last_digest = today
        history.save()
        print("Digest sent" if monthly else "Notice sent")
    else:
        print("Nothing that can't wait for the monthly digest")
    if stopped and not checked and not due:
        sys.exit("No call could be scored.")


if __name__ == "__main__":
    main()
