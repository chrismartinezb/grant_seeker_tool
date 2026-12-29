from dataclasses import dataclass


@dataclass(frozen=True)
class Call:
    """One funding call, in the same shape whichever portal it came from."""

    id: str  # prefixed with the source, e.g. "bdns:123456"
    source: str
    title: str
    link: str
    deadline: str  # text for people: an ISO date, or the portal's own wording
    details: str = ""  # extra facts that help the scoring
