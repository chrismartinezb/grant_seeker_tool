import argparse
import os
import sys
from datetime import date
from pathlib import Path

import anthropic
import requests

from . import bdns, eu, scoring, settings, state, telegram
from .models import Call
from .usage import Budget, LimitReached, limit_from_env

SOURCES = {
    "BDNS": lambda today, seen, terms: bdns.fetch_open_calls(today, seen, terms.bdns),
    "UE": lambda today, seen, terms: eu.fetch_open_calls(today, seen, terms.eu),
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


def describe_search(wanted: settings.Settings, terms: settings.SearchTerms) -> str:
    if not wanted.looking_for:
        return "Búsqueda: temas por defecto" + (" y descripción fijada" if wanted.about else "")
    words = ", ".join(terms.bdns)
    return f"Búsqueda según el mensaje fijado: {wanted.looking_for[:300]}\nPalabras: {words[:900]}"


def soonest_first(call: Call) -> str:
    """Deadlines given only as text come first, because they are often short."""
    return call.deadline if call.deadline[:4].isdigit() else ""


def main() -> None:
    parser = argparse.ArgumentParser(prog="grant_digest", description="Send the weekly grant digest.")
    parser.add_argument(
        "--dry-run", action="store_true", help="print the digest instead of sending it"
    )
    parser.add_argument("--state", type=Path, default=Path("data/seen.json"))
    args = parser.parse_args()

    if args.dry_run and os.environ.get("GITHUB_ACTIONS"):
        sys.exit("--dry-run would print the results in a public log. Run it locally.")
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not args.dry_run and not (token and chat_id):
        sys.exit("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are required.")

    profile = load_profile()
    budget = Budget(limit_from_env())
    client = anthropic.Anthropic()
    seen, checked_with = state.load(args.state)
    today = date.today()

    # From here on, log counts only: titles, scores, reasons and settings must stay private.
    wanted, problems = read_settings(token, chat_id)
    current = settings.fingerprint(token, profile, wanted)
    # A list from an older version has no fingerprint, and was made with nothing pinned.
    changed = checked_with != current if checked_with else wanted != settings.Settings()
    if seen and changed:
        print("The settings changed: every open call is checked again")
        problems.append("La búsqueda ha cambiado: puede repetirse alguna convocatoria ya enviada.")
        seen = set()
    try:
        terms = settings.search_terms(client, budget, wanted.looking_for)
    except (LimitReached, anthropic.APIError, ValueError) as error:
        # Searching for the old topics instead would send grants nobody asked for.
        if not args.dry_run:
            problems.append("No se pudo preparar la búsqueda; se reintentará la próxima vez.")
            telegram.send(token, chat_id, telegram.build_messages([], problems))
        sys.exit(f"Could not prepare the search ({type(error).__name__}).")
    profile = settings.merge_profile(profile, wanted)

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
            telegram.send(token, chat_id, telegram.build_messages([], problems))
        sys.exit("Every source failed.")

    matches, checked, unscored, stopped = [], set(), 0, None
    calls.sort(key=soonest_first)
    for position, call in enumerate(calls):
        try:
            verdict = scoring.score_call(
                client, budget, profile, call, today, wanted.looking_for
            )
        except (LimitReached, anthropic.APIError) as error:
            # Calls not reached stay out of the saved list, so the next run scores them.
            stopped, left = error, len(calls) - position
            why = (
                f"se alcanzó el límite de gasto de ${budget.limit:.2f}"
                if isinstance(error, LimitReached)
                else "falló el servicio de IA"
            )
            problems.append(f"Quedan {left} convocatorias para la próxima vez: {why}.")
            print(f"Stopped early ({type(error).__name__}), {left} calls left for next time")
            break
        if verdict is None:
            unscored += 1
            continue
        checked.add(call.id)
        if verdict.score >= scoring.MIN_SCORE:
            matches.append((call, verdict))
    if unscored:
        problems.append(f"{unscored} convocatorias sin evaluar; se reintentará.")
    print(f"Scored {len(checked)} calls, {unscored} could not be scored")

    usage = f"Uso de IA: {budget.calls} consultas, ${budget.spent:.2f} de ${budget.limit:.2f}"
    footer = f"{describe_search(wanted, terms)}\n{usage}"
    messages = telegram.build_messages(matches, problems, footer)
    if args.dry_run:
        print("\n\n".join(messages))
        return
    telegram.send(token, chat_id, messages)
    # Saved only after sending, so a failed send is repeated next time.
    state.save(args.state, seen | checked, current)
    print("Digest sent")
    if stopped and not checked:
        sys.exit("No call could be scored.")


if __name__ == "__main__":
    main()
