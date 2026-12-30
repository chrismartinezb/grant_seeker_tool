"""Remember every call that was checked: when, with what result, and whether it was sent.

The history holds scores and reasons, which are private, so it must never be saved in a public
repository or its artifacts. It is a CSV so that people can open and search it.
"""

import csv
from dataclasses import astuple, dataclass, fields
from datetime import date
from pathlib import Path
from typing import Any

from .models import Call
from .scoring import MAX_UNREAD, Verdict

FORMULA = ("=", "+", "-", "@", "\t")  # a spreadsheet would run a title that starts like this


@dataclass
class Entry:
    """One checked call, as saved in the history."""

    id: str
    source: str
    title: str
    link: str
    deadline: str
    score: int
    reason: str
    checked: str  # ISO date
    sent: str  # ISO date, or empty
    settings: str  # fingerprint of the profile, search, model and prompt it was scored with
    promise: int = 0  # what the summary alone scored; decides whose official rules are read
    rules_read: str = ""  # ISO date the official rules were read, or empty
    too_late: str = ""  # "yes" if it was good but there was no time, to watch for the next edition

    @property
    def call(self) -> Call:
        """The saved call, without its details or budget."""
        return Call(self.id, self.source, self.title, self.link, self.deadline)

    @property
    def verdict(self) -> Verdict:
        """The saved score and reason."""
        return Verdict(score=self.score, reason=self.reason)


def plain(value: object) -> str:
    """Return the value as text that no spreadsheet will run."""
    text = str(value)
    return f"'{text}" if text.startswith(FORMULA) else text


class History:
    """Every call checked so far and the date of the last digest."""

    def __init__(self, folder: Path) -> None:
        """Load the history from ``folder``, if there is one."""
        self._calls = folder / "history.csv"
        self._digest = folder / "last_digest.txt"
        self.entries: dict[str, Entry] = {}
        self.last_digest: date | None = None
        if self._calls.exists():
            with self._calls.open(encoding="utf-8", newline="") as file:
                for row in csv.DictReader(file):
                    numbers = {"score": int(row["score"]), "promise": int(row.get("promise") or 0)}
                    values: dict[str, Any] = row | numbers
                    entry = Entry(**values)
                    self.entries[entry.id] = entry
        if self._digest.exists():
            self.last_digest = date.fromisoformat(self._digest.read_text(encoding="utf-8").strip())

    def checked_with(self, settings: str) -> set[str]:
        """Return the ids of calls scored with these settings."""
        return {e.id for e in self.entries.values() if e.settings == settings}

    def record(self, call: Call, verdict: Verdict, today: date, settings: str) -> None:
        """Save what the summary scored.

        The call can't be proposed until its official rules are read, so
        the saved score is capped. The date it was sent is kept.
        """
        before = self.entries.get(call.id)
        self.entries[call.id] = Entry(
            call.id, call.source, call.title, call.link, call.deadline,
            min(verdict.score, MAX_UNREAD), verdict.reason,
            checked=today.isoformat(),
            sent=before.sent if before else "",  # a new search doesn't send a call twice
            settings=settings,
            promise=0 if verdict.too_late else verdict.score,
            too_late="yes" if verdict.too_late else "",
        )  # fmt: skip

    def waiting(self, settings: str, minimum: int, today: date) -> list[Entry]:
        """Return the calls that could still be sent.

        These were scored with the current settings at ``minimum`` or
        more, are not sent yet and are not known to be closed.
        """
        return [
            e
            for e in self.entries.values()
            if e.settings == settings
            and e.score >= minimum
            and not e.sent
            and (e.call.closes is None or e.call.closes >= today)
        ]

    def save(self) -> None:
        """Write the history and the date of the last digest."""
        self._calls.parent.mkdir(parents=True, exist_ok=True)
        rows = sorted(self.entries.values(), key=lambda e: (e.checked, e.score), reverse=True)
        with self._calls.open("w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file, lineterminator="\n")
            writer.writerow(field.name for field in fields(Entry))
            writer.writerows([plain(value) for value in astuple(row)] for row in rows)
        if self.last_digest:
            self._digest.write_text(f"{self.last_digest}\n", encoding="utf-8")
