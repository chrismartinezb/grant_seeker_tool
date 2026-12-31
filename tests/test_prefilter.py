"""Test the free filters applied before any AI is used."""

import pytest

from grant_digest import bdns, prefilter
from tests.test_digest import OPEN, TODAY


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
    """Check titles that are only for individuals."""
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
    """Check titles that must not be dropped."""
    assert not prefilter.for_individuals(title)
    assert not prefilter.for_companies(title)


def test_company_grants_are_recognised_unless_non_profits_are_named_too():
    """Check titles that are only for companies."""
    assert prefilter.for_companies("FARM360TECH Open Call for Innovative Agritech SMEs")
    assert prefilter.for_companies("Seedbed Venture Catalyst Call for Startups")
    assert not prefilter.for_companies("Open call for SMEs and civil society organisations")


def test_only_the_headline_is_read_when_a_title_carries_the_description():
    """Check that only the first line of a title is read."""
    title = "Call for Community Projects\n\nWe work with students, start-ups and SMEs."
    assert not prefilter.for_individuals(title)
    assert not prefilter.for_companies(title)


@pytest.mark.parametrize(
    "who, applicants, reason",
    [
        ("PYME Y PERSONAS FÍSICAS QUE DESARROLLAN ACTIVIDAD ECONÓMICA", ("asociación", "empresa"), None),
        ("PERSONAS FÍSICAS QUE NO DESARROLLAN ACTIVIDAD ECONÓMICA", ("asociación", "persona"), None),
        (
            "PERSONAS FÍSICAS QUE NO DESARROLLAN ACTIVIDAD ECONÓMICA",
            ("asociación", "empresa"),
            "applicant not eligible",
        ),
        ("GRAN EMPRESA", ("asociación", "empresa", "persona"), "applicant not eligible"),
    ],
)
def test_other_applicants_widen_what_is_kept(who, applicants, reason):
    """Check BDNS eligibility with several kinds of applicant."""
    detail = OPEN | {"tiposBeneficiarios": [{"descripcion": who}], "descripcion": "Becas de creación"}
    if "persona" not in applicants and reason is None:
        detail["descripcion"] = "Ayudas a la creación"
    assert bdns.rejection_reason(detail, TODAY, applicants) == reason
