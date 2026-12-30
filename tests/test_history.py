"""Test what the history remembers across changes."""

from grant_digest import __main__ as cli
from grant_digest import private_funders
from grant_digest.state import History
from tests.test_digest import on, only, run  # noqa: F401  (run is a fixture)


def test_a_change_checks_every_call_again_once(run, capsys):  # noqa: F811
    """Check that a new profile rescores without resending."""
    path, sent, monkeypatch = run
    cli.main()
    before = History(path).entries["eu:1"].settings
    sent.clear()
    monkeypatch.setenv("ORG_PROFILE", "PRIVATE-PROFILE")
    cli.main()
    entry = History(path).entries["eu:1"]
    assert "ha cambiado" in sent[0]
    assert entry.settings != before  # checked again
    assert entry.sent and "encaja" not in sent[0]  # but not sent twice
    sent.clear()
    cli.main()
    assert "ha cambiado" not in sent[0]
    assert "PRIVATE" not in capsys.readouterr().out
    assert "PRIVATE-PROFILE" not in (path / "history.csv").read_text()


def funder(monkeypatch):
    """List one funder and offer nothing from other sources."""
    only(monkeypatch)
    listed = private_funders.Funder(
        slug="x", name="Fundación X", link="https://x.example", amount="", who="", opens="Continuo",
        closes="", confirmed_open=True, checked="2026-12-01",
    )  # fmt: skip
    monkeypatch.setattr(private_funders, "FUNDERS", [listed])


def test_private_funders_are_not_resent_after_a_profile_change(run):  # noqa: F811
    """Check that a rescored funder isn't sent again."""
    path, sent, monkeypatch = run
    funder(monkeypatch)
    on(monkeypatch, 2027, 1, 4)
    cli.main()
    assert "Fundación X" in sent[0]
    sent.clear()

    monkeypatch.setenv("ORG_PROFILE", "changed")
    on(monkeypatch, 2027, 2, 1)  # next month's digest, with the profile now changed
    cli.main()
    assert "ha cambiado" in sent[0] and "Fundación X" not in sent[0]
    entry = History(path).entries["private:x"]
    assert entry.sent == "2027-01-04" and entry.checked == "2027-02-01"


def test_private_funders_sent_in_december_wait_about_a_year(run):  # noqa: F811
    """Check when a funder is sent again."""
    _, sent, monkeypatch = run
    funder(monkeypatch)
    for year, month, day, shown in [
        (2026, 12, 7, True),
        (2027, 1, 4, False),
        (2027, 12, 6, True),
    ]:
        sent.clear()
        on(monkeypatch, year, month, day)
        cli.main()
        assert ("Fundación X" in sent[0]) is shown


def test_funders_sent_under_the_old_yearly_ids_are_not_sent_again(run):  # noqa: F811
    """Check the move from yearly ids."""
    path, sent, monkeypatch = run
    funder(monkeypatch)
    on(monkeypatch, 2026, 12, 7)
    cli.main()
    history = History(path)
    entry = history.entries.pop("private:x")
    entry.id = "private:x:2026"
    history.entries[entry.id] = entry
    history.save()
    sent.clear()

    on(monkeypatch, 2027, 1, 4)
    cli.main()
    assert "Fundación X" not in sent[0]
    assert "private:x:2026" not in History(path).entries
