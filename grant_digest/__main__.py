import argparse
import os
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path

import anthropic
import requests

from . import (
    bdns,
    discover,
    editions,
    eu,
    pages,
    private_funders,
    rules,
    scoring,
    telegram,
    timing,
)
from . import profile as profiles
from .feedback import Feedback
from .guide import SHARE_OF_BUDGET, Guides
from .models import Call
from .official import Reader
from .state import Entry, History
from .usage import Budget, LimitReached, limit_from_env

NEW_EDITION = "Parece una nueva edición"
MAX_PROPOSALS = 5  # a week; good calls beyond these wait for the next check
SHARE_TO_READ = 0.3  # of the limit, kept from the first scores to read official rules

SOURCES = {
    "BDNS": lambda today, seen, who: bdns.fetch_open_calls(today, seen, who.words, who.applicants),
    "UE": lambda today, seen, who: eu.fetch_open_calls(today, seen),
    "UE-TERCEROS": lambda today, seen, who: eu.fetch_pass_through_grants(today, seen),
}


def load_profile() -> str:
    """The real profile comes from a secret; the file is for trying the tool locally."""
    profile = os.environ.get("ORG_PROFILE", "").strip()
    if profile:
        return profile
    if os.environ.get("GITHUB_ACTIONS"):
        sys.exit("The ORG_PROFILE secret is missing.")
    return Path(os.environ.get("PROFILE_PATH", "profile.example.md")).read_text(encoding="utf-8")


def cannot_wait(entry: Entry, today: date) -> bool:
    return not entry.id.startswith(private_funders.PREFIX) and timing.cannot_wait(entry.call, today)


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

    secret = load_profile()
    try:
        who = profiles.read(secret)
    except ValueError as error:
        sys.exit(f"The profile can't be read: {error}.")
    # Not part of the fingerprint: new words find more calls, but change no score already given.
    words = profiles.split_words(os.environ.get("SEARCH_WORDS", ""))
    if words:
        who = replace(who, words=words)
    print(
        f"Profile: {len(who.words)} BDNS topic searches, {len(who.applicants)} kinds of applicant, "
        f"{len(who.unwanted)} title filters"
    )
    profile = who.text
    budget = Budget(limit_from_env())
    search_limit = discover.limit_from_env()
    client = anthropic.Anthropic()
    history = History(args.data)
    today = date.today()
    monthly = args.digest or timing.digest_is_due(history.last_digest, today)

    # From here on, log counts only: titles, scores and reasons must stay private.
    problems: list[str] = []
    current = scoring.fingerprint(token, secret)
    seen = history.checked_with(current)
    if history.entries and not seen:
        print("The profile or the scoring changed: every open call is checked again")
        when = "" if monthly else " Lo que encaje llegará en el próximo resumen mensual."
        problems.append(f"El perfil o la forma de evaluar ha cambiado: se revisa todo de nuevo.{when}")

    calls, failed = [], 0
    for name, fetch in SOURCES.items():
        try:
            found = fetch(today, seen, who)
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

    # Pages that can't be opened or read yet are mentioned in the monthly digest only.
    funders, watch = discover.Funders(args.data), pages.Watch(args.data)
    found = [c for c in watch.check(client, budget, funders.pages(), today) if c.id not in seen]
    print(f"{pages.SOURCE}: {len(found)} new open calls")
    calls += found
    if monthly:
        problems += watch.notes
    if not args.dry_run:
        watch.save()  # straight away, because reading the pages was paid for

    calls += private_funders.to_score(history.entries, current, today)

    # The profile's own fixed filters, which need no AI.
    wanted = []
    for call in calls:
        if why := who.discards(call):
            history.record(call, scoring.Verdict(score=0, reason=why), today, current)
        else:
            wanted.append(call)
    print(f"Discarded by the profile's filters: {len(calls) - len(wanted)}")
    calls = wanted

    # Shown to the model as examples for new calls. It isn't in the fingerprint, so a comment
    # never pays for old calls again.
    team = Feedback(args.data)
    team.load()
    examples = team.prompt()

    calls.sort(key=soonest_first)
    # Threads only compute verdicts; this thread is the only one writing to the history,
    # in the same order as `calls`, so the saved order doesn't depend on which call finished first.
    with budget.holding(SHARE_TO_READ + SHARE_OF_BUDGET):
        outcomes, stopped = scoring.score_all(client, budget, profile, calls, today, feedback=examples)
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

    if not args.dry_run:
        history.save()  # straight away, because the scores were paid for
    reader = Reader()
    with budget.holding(SHARE_OF_BUDGET):
        unread = rules.read_waiting(client, budget, profile, history, today, current, reader)
    if monthly and unread:
        problems.append(f"Quedan {unread} convocatorias prometedoras con las bases por leer.")
    if monthly:
        problems += rules.nearly(history, current, today)

    if not args.dry_run:
        history.save()  # before sending, so a failed send doesn't pay for the scores again
        team.add_new(
            [e for e in history.entries.values() if e.settings == current],
            today,
        )
        team.save()
    problems += team.problems

    # A new edition of a grant that came too late is always sent, and straight away.
    asked = {a.id for a in team.answers.values() if editions.wanted_again(a.reason)}
    watched = [e for e in history.entries.values() if e.too_late or e.id in asked]
    reopened = set()
    for entry in history.waiting(current, 0, today):
        old = editions.earlier_edition(entry, watched, today)
        if old and not entry.id.startswith(private_funders.PREFIX):
            reopened.add(entry.id)
            if not entry.reason.startswith(NEW_EDITION):
                entry.reason = f"{NEW_EDITION} de «{old.title[:120]}», que se guardó. {entry.reason}"

    due = [
        entry
        for entry in history.waiting(current, 0, today)
        if entry.id in reopened
        or (entry.score >= scoring.MIN_SCORE and (monthly or cannot_wait(entry, today)))
    ]
    # Best first, in case the limit is reached on the way.
    due.sort(key=lambda e: (e.id not in reopened, -e.score, soonest_first(e.call)))
    del due[MAX_PROPOSALS * (timing.weeks_covered(history.last_digest, today) if monthly else 1) :]
    guides = Guides(args.data)
    without = guides.write_missing(
        client, budget, profile, [e.call for e in due], today, current, reader
    )
    print(f"Details: {len(due) - without} of {len(due)} calls to send have them")
    if not args.dry_run:
        guides.save()  # before sending, for the same reason as the history

    usage = f"Uso de IA: {budget.calls} consultas, ${budget.spent:.2f} de ${budget.limit:.2f}"
    # Not in a dry run, which would pay for the search and then forget what it found.
    if monthly and not args.dry_run and funders.search_is_due(today):
        extra = Budget(search_limit)
        problems += funders.search(client, extra, profile, today)
        usage += f". Búsqueda de fundaciones: ${extra.spent:.2f} de ${extra.limit:.2f}"
        funders.save()  # before sending, for the same reason as the history
    suggestions = funders.unsent() if monthly else []
    print(usage)  # amounts only
    footer = "\n".join(filter(None, [team.summary(), usage]))
    messages = telegram.build_messages(
        [(entry.call, entry.verdict) for entry in due],
        problems,
        footer,
        monthly,
        {entry.id: guide for entry in due if (guide := guides.get(entry.id, current))},
        suggestions,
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
        for row in suggestions:
            row.sent = today.isoformat()
        funders.save()
        print("Digest sent" if monthly else "Notice sent")
    else:
        print("Nothing that can't wait for the monthly digest")
    if stopped and not checked and not due:
        sys.exit("No call could be scored.")


if __name__ == "__main__":
    main()
