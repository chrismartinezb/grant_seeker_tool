import pytest

from grant_digest import prefilter


@pytest.mark.parametrize(
    "title",
    [
        "TU Graz GreenChips-EDU Scholarship",
        "METU Internships Offer",
        "Phortify Grants for Master Thesis Project - Pilot Call",
        "FuseNet Support of Master Students in attending Educational Events",
        "Convocatoria de becas de formación 2027",
    ],
)
def test_grants_for_individuals_are_recognised(title):
    assert prefilter.for_individuals(title)


@pytest.mark.parametrize(
    "title",
    [
        "SUBVENCIONES FOMENTO ASOCIACIONISMO 2027",
        "SUBVENCIONES PARA ACTIVIDADES DE PARTICIPACIÓN ESTUDIANTIL",
        "Emergency Response - Support Grants",
    ],
)
def test_grants_for_organisations_are_kept(title):
    assert not prefilter.for_individuals(title)
    assert not prefilter.for_companies(title)


def test_company_grants_are_recognised_unless_non_profits_are_named_too():
    assert prefilter.for_companies("FARM360TECH Open Call for Innovative Agritech SMEs")
    assert prefilter.for_companies("Seedbed Venture Catalyst Call for Startups")
    assert not prefilter.for_companies("Open call for SMEs and civil society organisations")


def test_only_the_headline_is_read_when_a_title_carries_the_description():
    title = "Call for Community Projects\n\nWe work with students, start-ups and SMEs."
    assert not prefilter.for_individuals(title)
    assert not prefilter.for_companies(title)
