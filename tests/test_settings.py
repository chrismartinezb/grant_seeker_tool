from types import SimpleNamespace

import pytest

from grant_digest import __main__ as cli
from grant_digest import scoring, settings, telegram, usage
from grant_digest import private_funders
from grant_digest.settings import Settings
from grant_digest.state import History
from tests.test_digest import TODAY, call, on, only, run  # noqa: F401  (run is a fixture)

PIN = "Quiénes somos: PRIVATE-ABOUT\nQué buscamos:\n- podcasts\n- PRIVATE-TOPIC"
TERMS = settings.SearchTerms(bdns=["podcast ambiental"])


@pytest.mark.parametrize(
    "text, expected",
    [
        (PIN, Settings("PRIVATE-ABOUT", "- podcasts\n- PRIVATE-TOPIC")),
        ("📌 QUE BUSCAMOS\nteatro", Settings(looking_for="teatro")),
        ("Que\u0301 buscamos: teatro", Settings(looking_for="teatro")),  # accent typed separately
        ("Reunión el martes. Ya sabéis qué buscamos.", None),
        ("Qué buscamos:", None),
        ("", None),
    ],
)
def test_only_the_two_headings_are_read(text, expected):
    assert settings.parse(text) == expected


@pytest.mark.parametrize(
    "kind, message, allowed",
    [
        ("private", {"from": {"id": 5}}, True),
        ("private", {"from": {"id": 99}}, False),  # for example, the bot itself
        ("supergroup", {"from": {"id": 7}}, True),
        ("supergroup", {"from": {"id": 8}}, False),
        ("supergroup", {"from": {"id": 7}, "sender_chat": {"id": 5}}, True),  # anonymous admin
        ("supergroup", {"from": {"id": 7}, "sender_chat": {"id": 6}}, False),  # another channel
    ],
)
def test_only_admins_can_change_the_search(monkeypatch, kind, message, allowed):
    answers = {
        "getChat": {"id": 5, "type": kind, "pinned_message": {"text": PIN, **message}},
        "getChatAdministrators": [{"user": {"id": 7}}],
    }
    monkeypatch.setattr(telegram, "_request", lambda token, method, payload: {"result": answers[method]})
    assert telegram.pinned_message("t", "5") == (PIN, allowed)


def pin(monkeypatch, text, allowed=True):
    monkeypatch.setattr(telegram, "pinned_message", lambda token, chat: (text, allowed))
    monkeypatch.setattr(
        settings, "search_terms", lambda client, budget, wanted: TERMS if wanted else settings.DEFAULT_TERMS
    )


def test_a_change_checks_every_call_again_once(run, capsys):  # noqa: F811
    path, sent, monkeypatch = run
    cli.main()
    before = History(path).entries["eu:1"].settings
    sent.clear()
    pin(monkeypatch, PIN)
    cli.main()
    entry = History(path).entries["eu:1"]
    assert "podcast ambiental" in sent[0] and "ha cambiado" in sent[0]
    assert entry.settings != before  # checked again
    assert entry.sent and "encaja" not in sent[0]  # but not sent twice
    sent.clear()
    cli.main()
    assert "ha cambiado" not in sent[0]
    assert "PRIVATE" not in capsys.readouterr().out
    assert "PRIVATE-TOPIC" not in (path / "history.csv").read_text()


def test_private_funders_are_not_resent_after_a_settings_change(run):  # noqa: F811
    path, sent, monkeypatch = run
    only(monkeypatch)  # a healthy source with no AI matches, to isolate the private section
    on(monkeypatch, 2027, 1, 4)
    cli.main()
    assert "Fundaciones y becas privadas" in sent[0]
    sent.clear()

    pin(monkeypatch, PIN)
    on(monkeypatch, 2027, 2, 1)  # next month's digest, with the search now changed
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


def test_a_pin_by_someone_else_is_ignored_and_reported(run):  # noqa: F811
    _, sent, monkeypatch = run
    pin(monkeypatch, PIN, allowed=False)
    cli.main()
    assert "Se ignoró" in "".join(sent) and "temas por defecto" in "".join(sent)


def test_failed_search_words_stop_the_run_and_keep_the_history(run):  # noqa: F811
    path, sent, monkeypatch = run
    cli.main()
    before = (path / "history.csv").read_text()
    sent.clear()

    def fail(*_):
        raise usage.LimitReached("x")

    pin(monkeypatch, PIN)
    monkeypatch.setattr(settings, "search_terms", fail)
    with pytest.raises(SystemExit):
        cli.main()
    assert "No se pudo preparar" in sent[0]
    assert (path / "history.csv").read_text() == before


def fake_client(parsed):
    sent = []

    def parse(**request):
        sent.append(request)
        tokens = SimpleNamespace(input_tokens=1, output_tokens=1)
        return SimpleNamespace(usage=tokens, stop_reason="end_turn", parsed_output=parsed)

    return SimpleNamespace(messages=SimpleNamespace(parse=parse)), sent


def test_search_words_are_limited_and_paid_from_the_budget():
    client, _ = fake_client(settings.SearchTerms(bdns=["", *["x"] * 50]))
    budget = usage.Budget(1)
    terms = settings.search_terms(client, budget, "teatro")
    assert (len(terms.bdns), budget.calls) == (settings.MAX_TERMS, 1)
    with pytest.raises(ValueError):
        settings.search_terms(fake_client(settings.SearchTerms(bdns=[]))[0], budget, "teatro")


def test_topics_replace_the_built_in_rules():
    client, sent = fake_client(scoring.Verdict(score=1, reason="no"))
    for topics in ("", "teatro {x}"):
        scoring.score_call(client, usage.Budget(1), "P", call(), TODAY, topics)
    default, custom = (request["system"][0]["text"] for request in sent)
    assert "about climate" in default and "looking_for" not in default
    assert "teatro {x}" in custom and "about climate" not in custom


SAVED = """- Name: PRIVATE-NAME
- Quién la pide: la asociación

## Qué buscamos:
podcasts

Tipos de solicitante: asociación, empresa y persona

PALABRAS DE BÚSQUEDA:
- narrativas climáticas
- pódcast
"""


def test_one_profile_can_hold_the_search_too():
    saved = settings.read_profile(SAVED)
    assert saved.text == "- Name: PRIVATE-NAME\n- Quién la pide: la asociación"
    assert saved.looking_for == "podcasts"
    assert saved.words == ("narrativas climáticas", "pódcast")
    assert saved.applicants == ("asociación", "empresa", "persona")


def test_a_profile_without_sections_is_left_as_it_is():
    assert settings.read_profile("P") == settings.SavedProfile("P")
    with pytest.raises(ValueError):
        settings.read_profile("P\nTipos de solicitante: marcianos")


@pytest.mark.parametrize("pinned", ["", "Qué buscamos: teatro"])
def test_the_saved_search_is_used_until_something_is_pinned(run, pinned):  # noqa: F811
    path, sent, monkeypatch = run
    asked = []
    monkeypatch.setenv("ORG_PROFILE", SAVED)
    monkeypatch.setattr(telegram, "pinned_message", lambda token, chat: (pinned, True))
    monkeypatch.setattr(settings, "search_terms", lambda client, budget, wanted: asked.append(wanted) or TERMS)
    searches, judged = [], []
    monkeypatch.setattr(
        cli, "SOURCES", {"BDNS": lambda today, seen, terms: searches.append(terms) or [call(1)]}
    )
    monkeypatch.setattr(
        scoring, "score_call",
        lambda client, budget, profile, c, today, wanted, *_: judged.append((profile, wanted))
        or scoring.Verdict(score=9, reason="ok"),
    )  # fmt: skip
    cli.main()
    assert searches[0].applicants == ("asociación", "empresa", "persona")
    if pinned:
        assert asked == ["teatro"] and searches[0].bdns == TERMS.bdns
        assert judged[0][1] == "teatro"
    else:
        assert asked == [] and searches[0].bdns == ["narrativas climáticas", "pódcast"]
        assert judged[0] == (settings.read_profile(SAVED).text, "podcasts")
    assert "PRIVATE-NAME" not in "".join(sent)
