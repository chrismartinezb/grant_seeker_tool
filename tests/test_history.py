from grant_digest import __main__ as cli
from grant_digest import private_funders
from grant_digest.state import History
from tests.test_digest import on, only, run  # noqa: F401  (run is a fixture)


def test_a_change_checks_every_call_again_once(run, capsys):  # noqa: F811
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


def test_private_funders_are_not_resent_after_a_profile_change(run):  # noqa: F811
    path, sent, monkeypatch = run
    only(monkeypatch)  # a healthy source with no AI matches, to isolate the private section
    on(monkeypatch, 2027, 1, 4)
    cli.main()
    assert "Fundaciones y becas privadas" in sent[0]
    sent.clear()

    monkeypatch.setenv("ORG_PROFILE", "changed")
    on(monkeypatch, 2027, 2, 1)  # next month's digest, with the profile now changed
    cli.main()
    assert "ha cambiado" in sent[0]  # the AI side is checked again...
    assert "Fundaciones y becas privadas" not in sent[0]  # ...but the funders aren't shown twice
    ids = {f"private:{f.slug}" for f in private_funders.FUNDERS}
    assert all(History(path).entries[i].sent for i in ids)


def test_private_funders_sent_in_december_wait_about_a_year(run):  # noqa: F811
    _, sent, monkeypatch = run
    only(monkeypatch)
    for year, month, day, shown in [
        (2026, 12, 7, True),
        (2027, 1, 4, False),
        (2027, 12, 6, True),
    ]:
        sent.clear()
        on(monkeypatch, year, month, day)
        cli.main()
        assert ("Fundaciones y becas privadas" in sent[0]) is shown


def test_funders_sent_under_the_old_yearly_ids_are_not_sent_again(run):  # noqa: F811
    path, sent, monkeypatch = run
    only(monkeypatch)
    on(monkeypatch, 2026, 12, 7)
    cli.main()
    history = History(path)
    for key in [k for k in history.entries if k.startswith("private:")]:
        entry = history.entries.pop(key)
        entry.id = f"{key}:2026"
        history.entries[entry.id] = entry
    history.save()
    sent.clear()

    on(monkeypatch, 2027, 1, 4)
    cli.main()
    assert "Fundaciones y becas privadas" not in sent[0]
    entries = History(path).entries
    assert all(entries[f"private:{f.slug}"].sent == "2026-12-07" for f in private_funders.FUNDERS)
    assert not any(key.endswith(":2026") for key in entries)
