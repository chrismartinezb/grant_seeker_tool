"""Data shared by every source of funding calls."""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Call:
    """One funding call, in the same shape whichever portal it came from."""

    id: str  # prefixed with the source, e.g. "bdns:123456"
    source: str
    title: str
    link: str
    deadline: str  # text for people: an ISO date, or the portal's own wording
    details: str = ""  # extra facts that help the scoring
    budget: float | None = None  # EUR for the whole call, when the portal gives it

    @property
    def closes(self) -> date | None:
        """The deadline as a date, or None when the portal only gives it as text."""
        try:
            return date.fromisoformat(self.deadline)
        except ValueError:
            return None
