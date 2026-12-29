"""Remember which calls were already checked, so nobody is told twice.

Only public call ids and a keyed fingerprint of the settings are stored: no scores, reasons,
profile or topics. That matters because artifacts of a public repository can be downloaded by
anyone.
"""

import json
from pathlib import Path


def load(path: Path) -> tuple[set[str], str]:
    """The checked call ids, and the fingerprint of the settings they were checked with."""
    if not path.exists():
        return set(), ""
    saved = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(saved, list):  # saved before settings could change
        saved = {"seen": saved}
    return {str(item) for item in saved["seen"]}, saved.get("settings", "")


def save(path: Path, seen: set[str], settings: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"settings": settings, "seen": sorted(seen)}, indent=0), encoding="utf-8")
