"""Remember which calls were already checked, so nobody is told twice.

Only public call ids are stored: no scores, reasons or profile. That matters because
artifacts of a public repository can be downloaded by anyone.
"""

import json
from pathlib import Path


def load(path: Path) -> set[str]:
    if not path.exists():
        return set()
    return {str(item) for item in json.loads(path.read_text(encoding="utf-8"))}


def save(path: Path, seen: set[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(sorted(seen), indent=0), encoding="utf-8")
