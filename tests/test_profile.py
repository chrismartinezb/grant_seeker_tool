"""Test the settings read from the profile."""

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
    """Check that settings are read and removed from the text."""
    saved = profile.read(SAVED)
    assert saved.text == "- Name: PRIVATE-NAME\nQué buscamos: podcasts"
    assert saved.words == ("narrativas climáticas", "pódcast")
    assert saved.applicants == ("asociación", "empresa", "persona")


def test_a_profile_without_them_keeps_the_defaults():
    """Check the defaults and an unknown kind of applicant."""
    assert profile.read("P") == profile.Profile("P", tuple(bdns.KEYWORDS), ("asociación",))
    with pytest.raises(ValueError):
        profile.read("P\nTipos de solicitante: marcianos")


def test_a_run_uses_them(run):  # noqa: F811
    """Check that a run searches and scores with the settings."""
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


def test_search_words_survive_a_paste_that_joins_the_lines():
    """Check that commas and semicolons separate words."""
    saved = profile.read("P\n\nPalabras de búsqueda: narrativas climáticas, pódcast; humor clima")
    assert saved.words == ("narrativas climáticas", "pódcast", "humor clima")


def test_changing_the_words_outside_the_profile_scores_only_the_new_calls(run):  # noqa: F811
    """Check that SEARCH_WORDS doesn't rescore old calls."""
    _, _, monkeypatch = run
    monkeypatch.setenv("ORG_PROFILE", SAVED)
    searches, judged = [], []

    def source(today, seen, who):
        searches.append(who.words)
        return [c for c in (call(1), call(2))[: len(who.words) - 1] if c.id not in seen]

    monkeypatch.setattr(cli, "SOURCES", {"BDNS": source})
    monkeypatch.setattr(
        scoring, "score_call",
        lambda client, budget, text, c, *_: judged.append(c.id) or scoring.Verdict(score=1, reason="no"),
    )  # fmt: skip
    cli.main()
    monkeypatch.setenv("SEARCH_WORDS", "uno\ndos\ntres\n")
    cli.main()
    assert searches[1] == ("uno", "dos", "tres")
    assert judged == ["eu:1", "eu:2"]


def test_the_filters_are_read_from_the_profile():
    """Check the title filters and the minimum amount."""
    saved = profile.read(
        "P\n\nDescartar si el título dice: fiestas patronales, cortos\nImporte mínimo: 3.000 €"
    )
    assert (saved.text, saved.unwanted, saved.minimum) == ("P", ("fiestas patronales", "cortos"), 3000)
    with pytest.raises(ValueError):
        profile.read("P\nImporte mínimo: poco")
