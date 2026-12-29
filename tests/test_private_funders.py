from datetime import date

from grant_digest import private_funders as pf
from grant_digest import scoring


def make_funder(**overrides):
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
    today = date(2027, 1, 1)
    assert pf.status(make_funder(confirmed_open=True), today) == "Abierto"
    assert pf.status(make_funder(confirmed_open=False), today) == "Comprueba las fechas"


def test_a_passed_deadline_is_not_shown_again():
    funder = make_funder(closes="18 de febrero de 2027", until="2027-02-18")
    on_the_day, open_verdict = pf.to_entry(funder, date(2027, 2, 18))
    assert on_the_day.deadline == "18 de febrero de 2027"
    assert open_verdict.reason.startswith("Abierto")
    later, verdict = pf.to_entry(funder, date(2027, 2, 19))
    assert later.deadline == "sin fecha confirmada"
    assert verdict.reason.startswith("Comprueba las fechas")


def test_an_old_check_is_not_trusted_as_open():
    assert pf.status(make_funder(checked="2026-12-29"), date(2028, 1, 3)) == "Comprueba las fechas"


def test_to_entry_clears_the_scoring_threshold():
    call, verdict = pf.to_entry(make_funder(), date(2027, 3, 1))
    assert call.id == "private:x"
    assert call.source == pf.SOURCE
    assert verdict.score >= scoring.MIN_SCORE


def test_to_entry_omits_blank_fields_from_the_reason():
    call, verdict = pf.to_entry(make_funder(amount="", who=""), date(2027, 1, 1))
    assert verdict.reason == "Abierto"


def test_to_entry_falls_back_from_closes_to_opens_to_a_placeholder():
    with_opens = pf.to_entry(make_funder(opens="Continuo", closes=""), date(2027, 1, 1))[0]
    assert with_opens.deadline == "Continuo"
    with_neither = pf.to_entry(make_funder(opens="", closes=""), date(2027, 1, 1))[0]
    assert with_neither.deadline == "sin fecha fija"


def test_a_funder_is_due_again_after_about_a_year_not_at_new_year():
    assert not pf.due_again("", date(2027, 1, 4))
    assert not pf.due_again("2026-12-07", date(2027, 1, 4))
    assert not pf.due_again("2026-12-07", date(2027, 11, 1))
    assert pf.due_again("2027-01-04", date(2028, 1, 3))


def test_funders_list_has_no_duplicate_slugs_and_unconfirmed_ones_say_so():
    assert len({f.slug for f in pf.FUNDERS}) == len(pf.FUNDERS)
    for funder in pf.FUNDERS:
        if not funder.confirmed_open:
            assert pf.status(funder, date(2027, 1, 1)) == "Comprueba las fechas"
