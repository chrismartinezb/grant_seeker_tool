"""Test the hand-kept list of funders."""

from datetime import date

import pytest

from grant_digest import private_funders as pf


def make_funder(**overrides):
    """Build a funder, open and checked, with any overrides."""
    base = dict(
        slug="x",
        name="Fundación X",
        link="https://x.example",
        amount="1.000-2.000 €",
        who="asociaciones",
        opens="Continuo",
        closes="",
        confirmed_open=True,
        checked="2026-12-29",
    )
    base.update(overrides)
    return pf.Funder(**base)


def test_status_depends_only_on_confirmation():
    """Check the status of a recently checked funder."""
    today = date(2027, 1, 1)
    assert pf.status(make_funder(confirmed_open=True), today) == "Abierto"
    assert pf.status(make_funder(confirmed_open=False), today) == "Comprueba las fechas"


@pytest.fixture
def listed(monkeypatch):
    """Return a function that lists a single funder."""

    def add(**overrides):
        funder = make_funder(**overrides)
        monkeypatch.setattr(pf, "FUNDERS", [funder])
        return funder

    return add


def test_a_passed_deadline_is_not_shown_again(listed):
    """Check the deadline before and after ``until``."""
    funder = listed(closes="18 de febrero de 2027", until="2027-02-18")
    on_the_day = pf.to_call(funder, date(2027, 2, 18))
    assert on_the_day.deadline == "2027-02-18" and on_the_day.details.startswith("Abierto")
    later = pf.to_call(funder, date(2027, 2, 19))
    assert later.deadline == "sin fecha confirmada"
    assert later.details.startswith("Comprueba las fechas")


def test_the_day_it_opens_is_not_given_as_the_deadline(listed):
    """Check a funder that is closed until a date."""
    funder = listed(closes="Cerrado hasta el 1 de enero de 2027", until="2026-12-31")
    assert pf.to_call(funder, date(2026, 12, 29)).deadline.startswith("Cerrado hasta")


def test_an_old_check_is_not_trusted_as_open():
    """Check that "Abierto" expires."""
    assert pf.status(make_funder(checked="2026-12-29"), date(2028, 1, 3)) == "Comprueba las fechas"


def test_a_funder_is_scored_again_only_after_a_change(listed, tmp_path):
    """Check which funders need a new score."""
    from grant_digest.scoring import Verdict
    from grant_digest.state import History

    listed()
    history, today = History(tmp_path), date(2027, 1, 4)
    [call] = pf.to_score(history.entries, "s", today)
    assert (call.id, call.source, call.deadline) == ("private:x", pf.SOURCE, "Continuo")
    history.record(call, Verdict(score=4, reason="r"), today, "s")
    assert pf.to_score(history.entries, "s", today) == []
    assert pf.to_score(history.entries, "other", today)
    listed(checked="2027-01-05")  # somebody checked its page again
    assert pf.to_score(history.entries, "s", today)


def test_public_money_in_the_list_is_not_called_private(listed):
    """Check the source of a public entry."""
    assert pf.to_call(listed(public=True), date(2027, 1, 1)).source == pf.PUBLIC_SOURCE


def test_a_funder_is_due_again_after_about_a_year_not_at_new_year():
    """Check the time before a funder is repeated."""
    assert not pf.due_again("", date(2027, 1, 4))
    assert not pf.due_again("2026-12-07", date(2027, 1, 4))
    assert not pf.due_again("2026-12-07", date(2027, 11, 1))
    assert pf.due_again("2027-01-04", date(2028, 1, 3))


def test_funders_list_has_no_duplicate_slugs_and_unconfirmed_ones_say_so():
    """Check the real list of funders."""
    assert len({f.slug for f in pf.FUNDERS}) == len(pf.FUNDERS)
    for funder in pf.FUNDERS:
        if not funder.confirmed_open:
            assert pf.status(funder, date(2027, 1, 1)) == "Comprueba las fechas"
