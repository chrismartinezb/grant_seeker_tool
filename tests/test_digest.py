import sys
from datetime import date

import pytest
import requests

from grant_digest import __main__ as cli
from grant_digest import bdns, eu, scoring, telegram, timing
from grant_digest.models import Call
from grant_digest.scoring import Verdict
from grant_digest.state import History

TODAY = date(2026, 12, 29)
OPEN = {
    "abierto": True,
    "tipoConvocatoria": "Concurrencia competitiva - canónica",
    "fechaFinSolicitud": "2027-01-31",
    "tiposBeneficiarios": [{"descripcion": "PERSONAS JURÍDICAS QUE NO DESARROLLAN ACTIVIDAD"}],
}


def call(n=1, title="Clima", deadline="2027-06-30"):
    return Call(f"eu:{n}", "UE", title, "https://example.org/a?b=1&c=2", deadline)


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
    path, sent = tmp_path / "private", []

    def broken(today, seen, terms):
        raise requests.ConnectionError

    monkeypatch.setattr(sys, "argv", ["grant_digest", "--data", str(path)])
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


def on(monkeypatch, year, month, day):
    """Run as if today were this date."""

    class Today(date):
        @classmethod
        def today(cls):
            return date(year, month, day)

    monkeypatch.setattr(cli, "date", Today)


def only(monkeypatch, *calls):
    """Make one healthy source that offers these calls, all of them a good fit."""
    monkeypatch.setattr(
        cli, "SOURCES", {"UE": lambda today, seen, terms: [c for c in calls if c.id not in seen]}
    )
    monkeypatch.setattr(scoring, "score_call", lambda *_: Verdict(score=9, reason="encaja"))


def test_run_reports_failures_and_keeps_a_dated_history(run, capsys):
    path, sent, monkeypatch = run
    on(monkeypatch, 2027, 1, 4)
    cli.main()
    assert "PRIVATE" in sent[0] and "BDNS" in sent[0]
    entries = History(path).entries
    assert set(entries) == {"eu:1", "eu:2"}  # the unscored call is retried
    assert (entries["eu:1"].score, entries["eu:1"].reason) == (9, "encaja")
    assert (entries["eu:1"].checked, entries["eu:1"].sent) == ("2027-01-04", "2027-01-04")
    assert entries["eu:2"].sent == ""
    assert "PRIVATE" not in capsys.readouterr().out  # logs show counts only


def test_a_weekly_run_only_sends_what_cannot_wait(run):
    path, sent, monkeypatch = run
    only(monkeypatch)
    on(monkeypatch, 2027, 1, 4)
    cli.main()
    assert "Resumen del mes" in sent[0]
    sent.clear()

    on(monkeypatch, 2027, 1, 11)
    cli.main()
    assert not sent  # nothing new, so no message

    only(monkeypatch, call(1, "SOON", "2027-01-25"), call(2, "LATER"), call(3, "TEXT", "20 días hábiles"))
    on(monkeypatch, 2027, 1, 18)
    cli.main()
    assert "SOON" in sent[0] and "TEXT" in sent[0] and "LATER" not in sent[0]
    sent.clear()

    on(monkeypatch, 2027, 2, 1)
    cli.main()
    assert "Resumen del mes" in sent[0]
    assert "LATER" in sent[0] and "SOON" not in sent[0] and "TEXT" not in sent[0]
    assert History(path).last_digest == date(2027, 2, 1)


def test_the_digest_leaves_out_calls_that_closed_meanwhile(run):
    _, sent, monkeypatch = run
    on(monkeypatch, 2027, 1, 4)
    only(monkeypatch, call(1, "CLOSED", "2027-01-20"), call(2, "OPEN"))

    def fail(*_):
        raise telegram.TelegramError("no")

    with monkeypatch.context() as broken:
        broken.setattr(telegram, "send", fail)
        with pytest.raises(telegram.TelegramError):
            cli.main()
    on(monkeypatch, 2027, 1, 25)
    cli.main()
    assert "Resumen del mes" in sent[0]  # the failed digest is made up
    assert "OPEN" in sent[0] and "CLOSED" not in sent[0]


def test_failed_send_keeps_the_scores_and_sends_next_time(run):
    path, sent, monkeypatch = run

    def fail(*_):
        raise telegram.TelegramError("no")

    with monkeypatch.context() as broken:
        broken.setattr(telegram, "send", fail)
        with pytest.raises(telegram.TelegramError):
            cli.main()
    assert History(path).entries["eu:1"].sent == ""
    assert History(path).last_digest is None
    cli.main()
    assert "encaja" in sent[0]


@pytest.mark.parametrize(
    "last, today, due",
    [
        (None, date(2027, 1, 11), True),
        (date(2027, 1, 4), date(2027, 1, 25), False),
        (date(2027, 1, 4), date(2027, 2, 1), True),
        (date(2026, 1, 5), date(2027, 1, 4), True),
    ],
)
def test_one_digest_a_month(last, today, due):
    assert timing.digest_is_due(last, today) == due


def test_time_to_apply_is_counted_from_the_next_digest():
    today = date(2027, 1, 11)
    assert timing.next_digest(today) == date(2027, 2, 1)
    assert timing.cannot_wait(call(deadline="2027-02-07"), today)
    assert not timing.cannot_wait(call(deadline="2027-02-08"), today)


def test_titles_cannot_become_spreadsheet_formulas(tmp_path):
    history = History(tmp_path)
    history.record(call(1, '=HYPERLINK("x")'), Verdict(score=7, reason="a,\n\"b\""), TODAY, "s")
    history.save()
    again = History(tmp_path)
    assert again.entries["eu:1"].title.startswith("'=")
    assert again.entries["eu:1"].reason == 'a,\n"b"'
    before = (tmp_path / "history.csv").read_text()
    again.save()
    assert (tmp_path / "history.csv").read_text() == before


def test_dry_run_is_refused_in_github_actions(run):
    _, sent, monkeypatch = run
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setattr(sys, "argv", ["grant_digest", "--dry-run"])
    with pytest.raises(SystemExit):
        cli.main()
    assert not sent
