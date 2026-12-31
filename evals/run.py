"""Measure how well a model picks the calls worth sending.

    python -m evals.run --models claude-sonnet-5 claude-haiku-5-5
    python -m evals.run --models            # keyword baseline only, no API key needed

Add --judge to have a second model grade the written reasons.

Everything here is public or made up, so the output may appear in public logs.
"""

import argparse
import csv
import json
import math
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from statistics import median

import anthropic
from pydantic import ValidationError

from evals import judge
from grant_digest import scoring
from grant_digest.models import Call
from grant_digest.usage import PRICES, Budget, LimitReached, cost_of

HERE = Path(__file__).parent
PROFILE = HERE.parent / "profile.example.md"

BASELINE_WORDS = re.compile(
    r"clima|ambiental|sostenib|sensibiliz|divulga|comunicaci"
    r"|environment|sustainab|awareness|engagement|communicat|disinformation",
    re.IGNORECASE,
)


@dataclass
class Result:
    """How one model, or the baseline, did on the labelled calls."""

    name: str
    sent: list[list[bool]]  # one list of decisions per run
    cost: float | None = None  # USD per 100 calls
    seconds: list[float] = field(default_factory=list)
    unusable: int = 0
    reasons: dict[str, str] = field(default_factory=dict)  # by call id, first run only


def load_cases() -> list[dict]:
    """Return the labelled calls of calls.jsonl."""
    lines = (HERE / "calls.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def to_call(case: dict) -> Call:
    """Build a Call from a labelled case."""
    return Call(**{k: case[k] for k in ("id", "source", "title", "link", "deadline", "details")})


def run_baseline(cases: list[dict]) -> Result:
    """Choose calls by keywords in their title, without a model."""
    return Result("Keyword baseline", [[bool(BASELINE_WORDS.search(c["title"])) for c in cases]])


def run_model(
    client: anthropic.Anthropic, budget: Budget, model: str, cases: list[dict], runs: int
) -> Result:
    """Score every labelled call with a model, ``runs`` times."""
    profile = PROFILE.read_text(encoding="utf-8")

    def decide(case: dict) -> tuple[bool | None, float, float, str]:
        """Score one case.

        Return whether to send it (None if unusable), its cost in USD,
        the seconds taken and the reason.
        """
        started = time.perf_counter()
        try:
            reply = scoring.ask(
                client, budget, profile, to_call(case), date.fromisoformat(case["today"]), model
            )
        except ValidationError:
            return None, 0.0, time.perf_counter() - started, ""
        took = time.perf_counter() - started
        cost = cost_of(model, reply.usage)
        if reply.stop_reason != "end_turn" or reply.parsed_output is None:
            return None, cost, took, ""
        verdict = reply.parsed_output
        return verdict.score >= scoring.WORTH_READING, cost, took, verdict.reason

    with ThreadPoolExecutor(max_workers=4) as pool:
        replies = list(pool.map(decide, cases * runs))
    size = len(cases)
    return Result(
        name=model,
        # An unusable reply would not reach Telegram that week, so it counts as not sent.
        sent=[[r[0] is True for r in replies[i * size : (i + 1) * size]] for i in range(runs)],
        cost=100 * sum(r[1] for r in replies) / len(replies),
        seconds=[r[2] for r in replies],
        unusable=sum(r[0] is None for r in replies),
        reasons={c["id"]: r[3] for c, r in zip(cases, replies, strict=False) if r[3]},
    )


def majority(sent: list[list[bool]]) -> list[bool]:
    """Return the decision that most runs made for each call."""
    return [sum(votes) * 2 > len(votes) for votes in zip(*sent, strict=True)]


def interval(hits: int, total: int) -> str:
    """Format a share with its 95% Wilson interval.

    The interval matters because the set of calls is small.
    """
    if not total:
        return "n/a"
    z, p = 1.96, hits / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total**2)) / (1 + z * z / total)
    return f"{p:.0%} ({max(0, centre - half):.0%} to {min(1, centre + half):.0%})"


def report(results: list[Result], cases: list[dict]) -> str:
    """Return the comparison table and each system's mistakes."""
    wanted = [c["should_send"] for c in cases]
    lines = [
        f"{len(cases)} calls, {sum(wanted)} of them worth sending. 95% intervals in brackets.",
        "",
        "| System | Precision | Recall | Same answer every run | Cost per 100 calls | Median time |",
        "|---|---|---|---|---|---|",
    ]
    mistakes = []
    for result in results:
        final = majority(result.sent)
        hits = sum(s and w for s, w in zip(final, wanted, strict=True))
        stable = sum(len(set(votes)) == 1 for votes in zip(*result.sent, strict=True))
        lines.append(
            f"| {result.name} | {interval(hits, sum(final))} | {interval(hits, sum(wanted))} "
            f"| {f'{stable / len(cases):.0%}' if len(result.sent) > 1 else 'n/a'} "
            f"| {'none' if result.cost is None else f'${result.cost:.2f}'} "
            f"| {f'{median(result.seconds):.1f} s' if result.seconds else 'instant'} |"
        )
        mistakes += ["", f"**{result.name}** mistakes:", ""]
        wrong = [(c, s) for c, s, w in zip(cases, final, wanted, strict=True) if s != w]
        mistakes += [
            f"- {'sent, but should not be' if s else 'missed'}: {c['title'][:110]} ({c['why']})"
            for c, s in wrong
        ] or ["- none"]
        if result.unusable:
            mistakes.append(f"- {result.unusable} unusable replies, counted as not sent")
    return "\n".join(lines + mistakes)


def save_for_people(path: Path, graded: dict[str, list[judge.Graded]], cases: list[dict]) -> None:
    """Write a sheet for a person to grade.

    Hide the last two columns, the judge's grades, before grading.
    """
    by_id = {c["id"]: c for c in cases}
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=judge.SHEET_COLUMNS)
        writer.writeheader()
        for model, items in graded.items():
            for item in items:
                if item.grade is None:
                    continue
                case = by_id[item.id]
                writer.writerow(
                    {
                        "model": model,
                        "title": case["title"],
                        "details": case["details"],
                        "reason": item.reason,
                        "your_grounded (yes/no)": "",
                        "your_useful (yes/no)": "",
                        "judge_grounded": "yes" if item.grade.grounded else "no",
                        "judge_useful": "yes" if item.grade.useful else "no",
                    }
                )


def evaluate(args: argparse.Namespace, budget: Budget) -> None:
    """Run the evaluation that the options ask for and print it."""
    cases = load_cases()
    results = [run_baseline(cases)]
    if args.models:
        client = anthropic.Anthropic()
        results += [run_model(client, budget, model, cases, args.runs) for model in args.models]
    print(report(results, cases))

    if args.judge:
        profile = PROFILE.read_text(encoding="utf-8")
        by_id = {c["id"]: (to_call(c), c["today"]) for c in cases}
        checks = judge.load_checks()
        check_grades = judge.grade_all(
            client, budget, profile, [(c["id"], c["reason"]) for c in checks], by_id
        )
        graded = {
            r.name: judge.grade_all(client, budget, profile, list(r.reasons.items()), by_id)
            for r in results
            if r.reasons
        }
        print("\n" + judge.report(checks, check_grades, graded, interval))
        if args.sheet:
            save_for_people(args.sheet, graded, cases)


def main() -> None:
    """Parse the options and run the evaluation within its budget."""
    parser = argparse.ArgumentParser(prog="evals.run")
    parser.add_argument("--models", nargs="*", default=[scoring.MODEL], choices=sorted(PRICES))
    parser.add_argument("--runs", type=int, default=3, help="repeats per model")
    parser.add_argument("--max-usd", type=float, default=4.0, help="stop before spending more")
    parser.add_argument("--judge", action="store_true", help="grade the written reasons too")
    parser.add_argument("--sheet", type=Path, help="with --judge, save a CSV for a person to grade")
    args = parser.parse_args()
    if args.judge and not args.models:
        parser.error("--judge needs at least one model")

    budget = Budget(args.max_usd, fallback=False)  # never mix models in one result
    try:
        evaluate(args, budget)
    except LimitReached as error:
        # A partly finished comparison would mislead, so that part is not reported.
        sys.exit(f"Stopped at {error}. The unfinished part is not reported; raise --max-usd to finish.")
    finally:
        print(f"\nUsed {budget.calls} paid calls, about ${budget.spent:.2f}.")


if __name__ == "__main__":
    main()
