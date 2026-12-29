import argparse
import os
import sys
from datetime import date
from pathlib import Path

import anthropic
import requests

from . import bdns, eu, scoring, state, telegram
from .models import Call
from .usage import Budget, LimitReached, limit_from_env

SOURCES = {"BDNS": bdns.fetch_open_calls, "UE": eu.fetch_open_calls}


def load_profile() -> str:
    """The real profile comes from a secret; the file is for trying the tool locally."""
    profile = os.environ.get("ORG_PROFILE", "").strip()
    if profile:
        return profile
    if os.environ.get("GITHUB_ACTIONS"):
        sys.exit("The ORG_PROFILE secret is missing.")
    return Path(os.environ.get("PROFILE_PATH", "profile.example.md")).read_text(encoding="utf-8")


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
    seen = state.load(args.state)
    today = date.today()

    # From here on, log counts only: titles, scores and reasons must stay private.
    calls, problems = [], []
    for name, fetch in SOURCES.items():
        try:
            found = fetch(today, seen)
        except (requests.RequestException, ValueError, KeyError) as error:
            print(f"{name}: failed ({type(error).__name__})")
            problems.append(f"No se pudo consultar {name} esta semana.")
            continue
        print(f"{name}: {len(found)} new open calls")
        calls += found
    if len(problems) == len(SOURCES):
        if not args.dry_run:
            telegram.send(token, chat_id, telegram.build_messages([], problems))
        sys.exit("Every source failed.")

    matches, checked, unscored, stopped = [], set(), 0, None
    calls.sort(key=soonest_first)
    for position, call in enumerate(calls):
        try:
            verdict = scoring.score_call(client, budget, profile, call, today)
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
    messages = telegram.build_messages(matches, problems, usage)
    if args.dry_run:
        print("\n\n".join(messages))
        return
    telegram.send(token, chat_id, messages)
    # Saved only after sending, so a failed send is repeated next time.
    state.save(args.state, seen | checked)
    print("Digest sent")
    if stopped and not checked:
        sys.exit("No call could be scored.")


if __name__ == "__main__":
    main()
