"""Run one check of the funding calls and send what is due.

Run it with ``python -m grant_digest``. The steps are: read the
settings, collect calls, score their summaries, read the official rules
of the good ones, choose what is due and send it.
"""

import argparse
import os
import sys
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path

import anthropic
import requests

from . import (
    backup,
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
    """Return the text of the association's profile.

    The real profile comes from the ORG_PROFILE secret. The file named
    by PROFILE_PATH is for trying the tool locally. Exit if the secret
    is missing in GitHub Actions.
    """
    profile = os.environ.get("ORG_PROFILE", "").strip()
    if profile:
        return profile
    if os.environ.get("GITHUB_ACTIONS"):
        sys.exit("The ORG_PROFILE secret is missing.")
    return Path(os.environ.get("PROFILE_PATH", "profile.example.md")).read_text(encoding="utf-8")


def cannot_wait(entry: Entry, today: date) -> bool:
    """Tell whether a call must be sent before the monthly digest.

    Calls from the hand-kept list of private funders never are.
    """
    return not entry.id.startswith(private_funders.PREFIX) and timing.cannot_wait(entry.call, today)


def soonest_first(call: Call) -> str:
    """Return a sort key that puts the soonest deadline first.

    Deadlines given only as text come first, because they are often
    short.
    """
    return call.deadline if call.deadline[:4].isdigit() else ""


def parse_args() -> argparse.Namespace:
    """Read the command line options."""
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
    return parser.parse_args()


def read_profile(secret: str) -> profiles.Profile:
    """Parse the profile and apply the SEARCH_WORDS override.

    Print how many settings were found, never their content. Exit if the
    profile can't be read.
    """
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
    return who


@dataclass
class Run:
    """What every step of one check needs. Logs show counts only: the rest must stay private."""

    args: argparse.Namespace
    token: str
    chat_id: str
    who: profiles.Profile
    budget: Budget
    search_limit: float
    client: anthropic.Anthropic
    history: History
    today: date
    monthly: bool
    current: str  # fingerprint of the profile, model and prompts that scores are given with
    problems: list[str] = field(default_factory=list)  # said in the message


def start() -> Run:
    """Read the options, secrets and history.

    Exit early if something needed is missing, or on a dry run in GitHub
    Actions, whose logs are public.
    """
    args = parse_args()
    if args.dry_run and os.environ.get("GITHUB_ACTIONS"):
        sys.exit("--dry-run would print the results in a public log. Run it locally.")
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not args.dry_run and not (token and chat_id):
        sys.exit("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are required.")

    secret = load_profile()
    who = read_profile(secret)
    budget = Budget(limit_from_env())
    search_limit = discover.limit_from_env()
    client = anthropic.Anthropic()
    history = History(args.data)
    today = date.today()
    return Run(
        args=args,
        token=token,
        chat_id=chat_id,
        who=who,
        budget=budget,
        search_limit=search_limit,
        client=client,
        history=history,
        today=today,
        monthly=args.digest or timing.digest_is_due(history.last_digest, today),
        current=scoring.fingerprint(token, secret),
    )


def fetch_public(run: Run, seen: set[str]) -> list[Call]:
    """Return the open calls from the public portals.

    One portal failing doesn't stop the others: it is noted in
    ``run.problems``. Calls whose id is in ``seen`` are left out. If
    every portal fails, send the notice (unless on a dry run) and exit.
    """
    calls, failed = [], 0
    for name, fetch in SOURCES.items():
        try:
            found = fetch(run.today, seen, run.who)
        except (requests.RequestException, ValueError, KeyError) as error:
            print(f"{name}: failed ({type(error).__name__})")
            failed += 1
            run.problems.append(f"No se pudo consultar {name} esta semana.")
            continue
        print(f"{name}: {len(found)} new open calls")
        calls += found
    if failed == len(SOURCES):
        if not run.args.dry_run:
            telegram.send(
                run.token, run.chat_id, telegram.build_messages([], run.problems, monthly=False)
            )
        sys.exit("Every source failed.")
    return calls


def collect(run: Run, funders: discover.Funders) -> list[Call]:
    """Gather every call that needs a score.

    They come from the portals, the watched pages and the funder list.
    Calls that the profile's own filters discard are recorded with score
    0 and not returned.
    """
    seen = run.history.checked_with(run.current)
    if run.history.entries and not seen:
        print("The profile or the scoring changed: every open call is checked again")
        when = "" if run.monthly else " Lo que encaje llegará en el próximo resumen mensual."
        run.problems.append(
            f"El perfil o la forma de evaluar ha cambiado: se revisa todo de nuevo.{when}"
        )
    calls = fetch_public(run, seen)

    # Pages that can't be opened or read yet are mentioned in the monthly digest only.
    watch = pages.Watch(run.args.data)
    found = [
        c
        for c in watch.check(run.client, run.budget, funders.pages(), run.today)
        if c.id not in seen
    ]
    print(f"{pages.SOURCE}: {len(found)} new open calls")
    calls += found
    if run.monthly:
        run.problems += watch.notes
    if not run.args.dry_run:
        watch.save()  # straight away, because reading the pages was paid for

    calls += private_funders.to_score(run.history.entries, run.current, run.today)

    # The profile's own fixed filters, which need no AI.
    wanted = []
    for call in calls:
        if why := run.who.discards(call):
            verdict = scoring.Verdict(score=0, reason=why)
            run.history.record(call, verdict, run.today, run.current)
        else:
            wanted.append(call)
    print(f"Discarded by the profile's filters: {len(calls) - len(wanted)}")
    return wanted


def score(run: Run, calls: list[Call], examples: str) -> tuple[int, BaseException | None]:
    """Score the summaries of the calls and record them in the history.

    Sort ``calls`` in place, soonest deadline first. Return how many
    were scored and the error that stopped the rest, or None.
    """
    calls.sort(key=soonest_first)
    # Threads only compute verdicts; this thread is the only one writing to the history,
    # in the same order as `calls`, so the saved order doesn't depend on which call finished first.
    with run.budget.holding(SHARE_TO_READ + SHARE_OF_BUDGET):
        outcomes, stopped = scoring.score_all(
            run.client, run.budget, run.who.text, calls, run.today, feedback=examples
        )
    checked = unscored = left = 0
    for call, outcome in zip(calls, outcomes, strict=True):
        if outcome.verdict:
            run.history.record(call, outcome.verdict, run.today, run.current)
            checked += 1
        elif outcome.status == "unusable":
            unscored += 1
        else:  # "stopped": not reached, so it stays out of the saved list for next time
            left += 1
    if left:
        why = (
            f"se alcanzó el límite de gasto de ${run.budget.limit:.2f}"
            if isinstance(stopped, LimitReached)
            else "falló el servicio de IA"
        )
        run.problems.append(f"Quedan {left} convocatorias para la próxima vez: {why}.")
        print(f"Stopped early ({type(stopped).__name__}), {left} calls left for next time")
    if unscored:
        run.problems.append(f"{unscored} convocatorias sin evaluar; se reintentará.")
    print(f"Scored {checked} calls, {unscored} could not be scored")
    return checked, stopped


def read_rules(run: Run, reader: Reader) -> None:
    """Score again, from their official rules, the good calls.

    Only calls whose summary looked good are read. On the monthly run,
    also note what is left to read and which calls nearly made it.
    """
    with run.budget.holding(SHARE_OF_BUDGET):
        unread = rules.read_waiting(
            run.client, run.budget, run.who.text, run.history, run.today, run.current, reader
        )
    if run.monthly and unread:
        run.problems.append(f"Quedan {unread} convocatorias prometedoras con las bases por leer.")
    if run.monthly:
        run.problems += rules.nearly(run.history, run.current, run.today)


def choose_due(run: Run, team: Feedback) -> list[Entry]:
    """Return the calls to send now, best first.

    New editions of grants that came too late are always included. The
    list holds at most MAX_PROPOSALS calls for each week that it covers.
    """
    history, current, today = run.history, run.current, run.today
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
        or (entry.score >= scoring.MIN_SCORE and (run.monthly or cannot_wait(entry, today)))
    ]
    # Best first, in case the limit is reached on the way.
    due.sort(key=lambda e: (e.id not in reopened, -e.score, soonest_first(e.call)))
    weeks = timing.weeks_covered(history.last_digest, today) if run.monthly else 1
    del due[MAX_PROPOSALS * weeks :]
    return due


def explain_and_send(
    run: Run, due: list[Entry], team: Feedback, funders: discover.Funders, reader: Reader
) -> None:
    """Write the details of the due calls and send the message.

    On the monthly run, also search for new funders if that is due.
    Calls are marked as sent only after Telegram accepts the message. A
    dry run prints the message instead and saves nothing.
    """
    args, budget, history, today = run.args, run.budget, run.history, run.today
    guides = Guides(args.data)
    without = guides.write_missing(
        run.client, budget, run.who.text, [e.call for e in due], today, run.current, reader
    )
    print(f"Details: {len(due) - without} of {len(due)} calls to send have them")
    if not args.dry_run:
        guides.save()  # before sending, for the same reason as the history

    usage = f"Uso de IA: {budget.calls} consultas, ${budget.spent:.2f} de ${budget.limit:.2f}"
    backup_calls = budget.backup_calls
    # Not in a dry run, which would pay for the search and then forget what it found.
    if run.monthly and not args.dry_run and funders.search_is_due(today):
        extra = Budget(run.search_limit)
        run.problems += funders.search(run.client, extra, run.who.text, today)
        usage += f". Búsqueda de fundaciones: ${extra.spent:.2f} de ${extra.limit:.2f}"
        backup_calls += extra.backup_calls
        funders.save()  # before sending, for the same reason as the history
    if backup_calls:
        print(f"Claude failed: {backup_calls} requests answered by the backup")
        run.problems.append(
            f"Claude no respondió en {backup_calls} consultas y contestó el modelo de reserva "
            f"({backup.MODEL}), que suele proponer más de lo que debería: revisa con más cuidado."
        )
    suggestions = funders.unsent() if run.monthly else []
    print(usage)  # amounts only
    footer = "\n".join(filter(None, [team.summary(), usage]))
    messages = telegram.build_messages(
        [(entry.call, entry.verdict) for entry in due],
        run.problems,
        footer,
        run.monthly,
        {entry.id: guide for entry in due if (guide := guides.get(entry.id, run.current))},
        suggestions,
    )
    if args.dry_run:
        print("\n\n".join(messages))
        return
    if run.monthly or due or run.problems:
        telegram.send(run.token, run.chat_id, messages)
        for entry in due:
            entry.sent = today.isoformat()
        if run.monthly:
            history.last_digest = today
        history.save()
        for row in suggestions:
            row.sent = today.isoformat()
        funders.save()
        print("Digest sent" if run.monthly else "Notice sent")
    else:
        print("Nothing that can't wait for the monthly digest")


def main() -> None:
    """Run one complete check, from reading settings to sending.

    Scores are saved as soon as they are paid for. Exit with an error if
    no call could be scored and there is nothing to send.
    """
    run = start()
    funders = discover.Funders(run.args.data)
    calls = collect(run, funders)

    # Shown to the model as examples for new calls. It isn't in the fingerprint, so a comment
    # never pays for old calls again.
    team = Feedback(run.args.data)
    team.load()
    checked, stopped = score(run, calls, team.prompt())
    if not run.args.dry_run:
        run.history.save()  # straight away, because the scores were paid for

    reader = Reader()
    read_rules(run, reader)
    if not run.args.dry_run:
        run.history.save()  # before sending, so a failed send doesn't pay for the scores again
        team.add_new(
            [e for e in run.history.entries.values() if e.settings == run.current],
            run.today,
        )
        team.save()
    run.problems += team.problems

    due = choose_due(run, team)
    explain_and_send(run, due, team, funders, reader)
    if stopped and not checked and not due:
        sys.exit("No call could be scored.")


if __name__ == "__main__":
    main()
