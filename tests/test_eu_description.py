"""Test the EU description and what changes the fingerprint."""

import re
from datetime import date
from types import SimpleNamespace

import pytest

from grant_digest import eu, scoring
from grant_digest.models import Call
from grant_digest.usage import Budget
from tests.test_digest import run  # noqa: F401

TODAY = date(2026, 12, 29)


def details(description):
    """Return the details of a call with this raw description."""
    metadata = {
        "identifier": ["LIFE-2027-X"],
        "title": ["A call"],
        "deadlineDate": ["2027-03-01T00:00"],
        "descriptionByte": description,
    }
    return eu.to_call({"metadata": metadata}, TODAY).details


def test_the_official_description_reaches_the_model_as_plain_text():
    """Check that HTML and entities are removed."""
    text = details(["<p class='x'>Expected&nbsp;Impact:</p><ul><li>Climate &amp; media</li></ul>"])
    assert "Description: Expected Impact: Climate & media" in text


@pytest.mark.parametrize("missing", [None, [], [""], ["<p> </p>"]])
def test_a_missing_description_is_said_to_be_missing(missing):
    """Check the text used when there is no description."""
    assert "Description: not provided by the portal" in details(missing)


def test_a_long_description_is_cut_at_a_word_and_says_so():
    """Check how a long description is cut."""
    description = details([f"<p>{'climate ' * 1000}</p>"]).split("Description: ")[1]
    assert re.fullmatch(r"(climate )+\[cut here, the official text is longer\]", description)
    assert len(description) < eu.DESCRIPTION_LENGTH + 50


@pytest.mark.parametrize(
    "name, value",
    [("MODEL", "other"), ("EFFORT", "high"), ("INPUT_VERSION", 99), ("INSTRUCTIONS", "other")],
)
def test_a_change_in_how_calls_are_scored_changes_the_fingerprint(monkeypatch, name, value):
    """Check that new settings make calls be scored again."""
    before = scoring.fingerprint("key", "profile")
    assert before == scoring.fingerprint("key", "profile")
    monkeypatch.setattr(scoring, name, value)
    assert before != scoring.fingerprint("key", "profile")


def test_effort_is_sent_with_every_request():
    """Check that the effort is set in the request."""
    sent = {}

    def parse(**request):
        sent.update(request)
        usage = SimpleNamespace(input_tokens=1, output_tokens=1)
        return SimpleNamespace(usage=usage)

    client = SimpleNamespace(messages=SimpleNamespace(parse=parse))
    call = Call("1", "UE", "t", "l", "2027-01-01", "d")
    scoring.ask(client, Budget(1.0), "p", call, TODAY)
    assert sent["output_config"] == {"effort": "medium"}
