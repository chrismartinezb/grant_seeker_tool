import pytest

from grant_digest import __main__ as cli
from grant_digest import bdns, profile, scoring
from tests.test_digest import call, run  # noqa: F401  (run is a fixture)

SAVED = """- Name: PRIVATE-NAME
Qué buscamos: podcasts

Tipos de solicitante: asociación, empresa y persona

PALABRAS DE BÚSQUEDA:
- narrativas climáticas
- pódcast
"""


def test_the_search_settings_are_taken_out_of_the_profile():
    saved = profile.read(SAVED)
    assert saved.text == "- Name: PRIVATE-NAME\nQué buscamos: podcasts"
    assert saved.words == ("narrativas climáticas", "pódcast")
    assert saved.applicants == ("asociación", "empresa", "persona")


def test_a_profile_without_them_keeps_the_defaults():
    assert profile.read("P") == profile.Profile("P", tuple(bdns.KEYWORDS), ("asociación",))
    with pytest.raises(ValueError):
        profile.read("P\nTipos de solicitante: marcianos")


def test_a_run_uses_them(run):  # noqa: F811
    _, sent, monkeypatch = run
    monkeypatch.setenv("ORG_PROFILE", SAVED)
    searches, judged = [], []
    monkeypatch.setattr(cli, "SOURCES", {"BDNS": lambda today, seen, who: searches.append(who) or [call(1)]})
    monkeypatch.setattr(
        scoring, "score_call",
        lambda client, budget, text, *_: judged.append(text) or scoring.Verdict(score=9, reason="ok"),
    )  # fmt: skip
    cli.main()
    assert searches == [profile.read(SAVED)]
    assert judged == [profile.read(SAVED).text]
    assert "PRIVATE-NAME" not in "".join(sent)
