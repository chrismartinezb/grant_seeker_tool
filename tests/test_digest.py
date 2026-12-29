import sys
from datetime import date

import pytest
import requests

from grant_digest import __main__ as cli
from grant_digest import bdns, eu, scoring, state, telegram
from grant_digest.models import Call
from grant_digest.scoring import Verdict

TODAY = date(2026, 12, 29)
OPEN = {
    "abierto": True,
    "tipoConvocatoria": "Concurrencia competitiva - canónica",
    "fechaFinSolicitud": "2027-01-31",
    "tiposBeneficiarios": [{"descripcion": "PERSONAS JURÍDICAS QUE NO DESARROLLAN ACTIVIDAD"}],
}


def call(n=1, title="Clima"):
    return Call(f"eu:{n}", "UE", title, "https://example.org/a?b=1&c=2", "2027-01-31")


@pytest.mark.parametrize(
    "change, reason",
    [
        ({}, None),
        ({"abierto": False}, None),  # the end date wins over the flag
        ({"fechaFinSolicitud": "2026-12-28"}, "closed"),
        ({"fechaFinSolicitud": None, "abierto": False, "textFin": "20 días hábiles"}, None),
        ({"fechaFinSolicitud": None, "abierto": False}, "closed"),
        ({"tipoConvocatoria": "Concesión directa - nominativa"}, "not competitive"),
        ({"tiposBeneficiarios": [{"descripcion": "PERSONAS FÍSICAS"}]}, "legal entities not eligible"),
        ({"tiposBeneficiarios": None}, None),
    ],
)
def test_bdns_filter(change, reason):
    assert bdns.rejection_reason(OPEN | change, TODAY) == reason


def test_eu_uses_next_deadline_and_drops_past_calls():
    def result(*dates):
        return {"metadata": {"identifier": ["LIFE-X"], "title": ["T"], "deadlineDate": list(dates)}}

    found = eu.to_call(result("2027-09-01T00:00", "2026-01-01T00:00", "2027-03-01T00:00"), TODAY)
    assert found.deadline == "2027-03-01"
    assert found.link.endswith("/life-x")
    assert eu.to_call(result("2026-01-01T00:00"), TODAY) is None


def test_eu_falls_back_to_the_call_title():
    metadata = {"identifier": ["X"], "title": ["X"], "callTitle": ["Real title"], "deadlineDate": ["2027-01-01"]}
    assert eu.to_call({"metadata": metadata}, TODAY).title == "Real title"


def test_messages_are_escaped_ranked_and_split():
    matches = [(call(n, "<b>&" + "x" * 290), Verdict(score=6 + n % 3, reason="r" * 400)) for n in range(20)]
    messages = telegram.build_messages(matches, [])
    assert len(messages) > 1
    assert all(len(m) <= telegram.MAX_LENGTH for m in messages)
    assert "&lt;b&gt;&amp;x" in messages[0]
    assert messages[0].index("8/10") < messages[0].index("https://")


def test_telegram_errors_never_contain_the_token(monkeypatch):
    def fail(url, **_):
        raise requests.ConnectionError(f"failed: {url}")

    monkeypatch.setattr(requests, "post", fail)
    with pytest.raises(telegram.TelegramError) as error:
        telegram.send("123:SECRET", "1", ["hi"])
    assert "SECRET" not in str(error.value)
    assert error.value.__suppress_context__


@pytest.fixture
def run(monkeypatch, tmp_path):
    """Run the whole program with fake portals, scoring and Telegram."""
    path, sent = tmp_path / "seen.json", []

    def broken(today, seen, terms):
        raise requests.ConnectionError

    monkeypatch.setattr(sys, "argv", ["grant_digest", "--state", str(path)])
    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "ORG_PROFILE", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(name, "x")
    monkeypatch.setattr(
        cli, "SOURCES",
        {"BDNS": broken, "UE": lambda today, seen, terms: [c for c in (call(1, "PRIVATE"), call(2), call(3)) if c.id not in seen]},
    )
    verdicts = {"eu:1": Verdict(score=9, reason="encaja"), "eu:2": Verdict(score=1, reason="no"), "eu:3": None}
    monkeypatch.setattr(scoring, "score_call", lambda client, budget, profile, c, *_: verdicts[c.id])
    monkeypatch.setattr(telegram, "send", lambda token, chat, messages: sent.extend(messages))
    monkeypatch.setattr(telegram, "pinned_message", lambda token, chat: ("", False))
    return path, sent, monkeypatch


def test_run_reports_failures_and_remembers_scored_calls(run, capsys):
    path, sent, _ = run
    cli.main()
    assert "PRIVATE" in sent[0] and "BDNS" in sent[0]
    assert state.load(path)[0] == {"eu:1", "eu:2"}  # the unscored call is retried
    assert "PRIVATE" not in capsys.readouterr().out  # logs are public


def test_failed_send_does_not_mark_calls_as_seen(run):
    path, _, monkeypatch = run

    def fail(*_):
        raise telegram.TelegramError("no")

    monkeypatch.setattr(telegram, "send", fail)
    with pytest.raises(telegram.TelegramError):
        cli.main()
    assert not path.exists()


def test_dry_run_is_refused_in_github_actions(run):
    _, sent, monkeypatch = run
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setattr(sys, "argv", ["grant_digest", "--dry-run"])
    with pytest.raises(SystemExit):
        cli.main()
    assert not sent
