import argparse
import os
import sys
from datetime import date
from pathlib import Path

import anthropic
import requests

from . import bdns, eu, scoring, state, telegram

MIN_SCORE = 6
SOURCES = {"BDNS": bdns.fetch_open_calls, "UE": eu.fetch_open_calls}


def load_profile() -> str:
    """The real profile comes from a secret; the file is for trying the tool locally."""
    profile = os.environ.get("ORG_PROFILE", "").strip()
    if profile:
        return profile
    if os.environ.get("GITHUB_ACTIONS"):
        sys.exit("The ORG_PROFILE secret is missing.")
    return Path(os.environ.get("PROFILE_PATH", "profile.example.md")).read_text(encoding="utf-8")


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

    matches, checked, unscored = [], set(), 0
    for call in calls:
        verdict = scoring.score_call(client, profile, call, today)
        if verdict is None:
            unscored += 1
            continue
        checked.add(call.id)
        if verdict.score >= MIN_SCORE:
            matches.append((call, verdict))
    if unscored:
        problems.append(f"{unscored} convocatorias sin evaluar; se reintentará.")
    print(f"Scored {len(checked)} calls, {unscored} could not be scored")

    messages = telegram.build_messages(matches, problems)
    if args.dry_run:
        print("\n\n".join(messages))
        return
    telegram.send(token, chat_id, messages)
    # Saved only after sending, so a failed send is repeated next time.
    state.save(args.state, seen | checked)
    print("Digest sent")


if __name__ == "__main__":
    main()
