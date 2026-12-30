"""Test the watching of funders' web pages."""

from datetime import date
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from grant_digest import feedback, official, pages, webpage
from grant_digest.usage import Budget

TODAY = date(2027, 1, 11)
PAGE = pages.Page("Fundación X", "https://x.example/ayudas")
TEXT = "Ayudas de comunicación climática, abiertas hasta el 1 de marzo de 2027"


def found(**change):
    """Build a call as the model would report it from a page."""
    base = dict(
        title="Ayudas clima", confirmed=True, opens="", closes="2027-03-01",
        deadline="1 de marzo de 2027", who="asociaciones", amount="",
        quote="Ayudas de comunicación climática, abiertas",
    )  # fmt: skip
    return pages.Found(**(base | change))


class Claude:
    """Answer with the same calls and record each question."""

    def __init__(self, *calls, output_tokens=100):
        """Set the calls to report and the tokens each reply uses."""
        self.calls, self.asked, self.output_tokens = list(calls), [], output_tokens
        self.messages = SimpleNamespace(parse=self.parse)

    def parse(self, **request):
        """Record the question and return the calls."""
        self.asked.append(request["messages"][0]["content"])
        return SimpleNamespace(
            stop_reason="end_turn",
            parsed_output=pages.Reading(calls=self.calls),
            usage=SimpleNamespace(input_tokens=1000, output_tokens=self.output_tokens),
        )


@pytest.fixture
def web(monkeypatch):
    """Fake page downloads; return the editable texts by link."""
    texts = {PAGE.link: TEXT}

    def fetch(link):
        if link not in texts:
            raise webpage.Unreadable
        return texts[link]

    monkeypatch.setattr(webpage, "fetch", fetch)
    return texts


def test_a_page_is_paid_for_only_when_it_changes(web, tmp_path):
    """Check that an unchanged page isn't read again."""
    claude = Claude(found())
    watch = pages.Watch(tmp_path)
    [call] = watch.check(claude, Budget(1), [PAGE], TODAY)
    assert (call.source, call.deadline, call.link) == (pages.SOURCE, "2027-03-01", PAGE.link)
    watch.save()

    watch = pages.Watch(tmp_path)
    assert watch.check(claude, Budget(1), [PAGE], TODAY) == [call]  # still known, without asking
    assert len(claude.asked) == 1

    web[PAGE.link] += " Nuevo."
    assert watch.check(claude, Budget(1), [PAGE], TODAY) == [call]
    assert len(claude.asked) == 2 and "Ayudas clima" in claude.asked[1]


def test_a_call_waits_for_its_opening_date_and_ends_with_its_closing_date(web, tmp_path):
    """Check the dates between which a call is offered."""
    watch = pages.Watch(tmp_path)
    claude = Claude(found(opens="2027-02-01"))
    assert not watch.check(claude, Budget(1), [PAGE], TODAY)
    assert watch.check(claude, Budget(1), [PAGE], date(2027, 2, 1))
    assert not watch.check(claude, Budget(1), [PAGE], date(2027, 3, 2))
    assert len(claude.asked) == 1


def test_a_call_without_a_real_quote_is_dropped(web, tmp_path):
    """Check that invented calls are dropped."""
    claude = Claude(found(quote="una ayuda que la página no menciona"))
    assert not pages.Watch(tmp_path).check(claude, Budget(1), [PAGE], TODAY)


def test_next_years_round_is_a_new_call_and_doubts_are_passed_on():
    """Check the ids and notes of page calls."""
    one, other = (pages.to_call(PAGE, found(closes=day)) for day in ("2027-03-01", "2028-03-01"))
    assert one.id != other.id
    assert one.id == pages.to_call(PAGE, found(title="  AYUDAS clima ")).id
    unsure = pages.to_call(PAGE, found(closes="1 de marzo", confirmed=False, deadline=""))
    assert unsure.deadline == "sin fecha en la web" and "needs checking" in unsure.details


def test_pages_over_their_share_of_the_budget_wait(web, tmp_path):
    """Check the budget share and the order of reading."""
    many = [pages.Page(str(n), f"https://x.example/{n}") for n in range(5)]
    web.update({page.link: f"{TEXT} {page.name}" for page in many})
    claude = Claude(output_tokens=10_000)  # $0.20 each, and the share is $0.40
    watch = pages.Watch(tmp_path)
    watch.check(claude, Budget(2), many, TODAY)
    assert len(claude.asked) == 2 and "3" in watch.notes[0]
    watch.check(claude, Budget(2), many, TODAY)
    assert "Funder: 2" in claude.asked[2]  # the ones never read go first


def test_failures_are_noted_and_keep_what_was_known(web, tmp_path):
    """Check failed downloads and a failing AI service."""
    watch = pages.Watch(tmp_path)
    [call] = watch.check(Claude(found()), Budget(1), [PAGE], TODAY)
    text = web.pop(PAGE.link)
    assert watch.check(Claude(), Budget(1), [PAGE], TODAY) == [call]
    assert "1 de 1" in watch.notes[-1]

    def down(**_):
        raise anthropic.APIConnectionError(request=httpx2.Request("POST", "https://x.example"))

    web[PAGE.link] = text + " Nuevo."
    broken = SimpleNamespace(messages=SimpleNamespace(parse=down))
    assert watch.check(broken, Budget(1), [PAGE], TODAY) == [call]
    assert "servicio de IA" in watch.notes[-1]


def test_the_page_is_the_official_text_but_never_all_of_it(web):
    """Check the official text of a call from a page."""
    text = official.Reader().read("web:abc", PAGE.link)
    assert text.text == TEXT and not text.whole


def test_a_public_page_is_not_shown_as_a_private_funder(web, tmp_path):
    """Check how a page with public money is labelled."""
    page = pages.Page("Premio", PAGE.link, public=True)
    [call] = pages.Watch(tmp_path).check(Claude(found()), Budget(1), [page], TODAY)
    assert call.source == pages.PUBLIC_SOURCE and "Private" not in call.details
    assert feedback._kind(call.id) == "pública" and feedback._kind("web:1") == "privada"
    assert official.Reader().read(call.id, PAGE.link).text == TEXT


def test_the_watched_pages_are_public_https_and_unique():
    """Check the built-in list of pages."""
    links = [page.link for page in pages.PAGES]
    assert len(set(links)) == len(links) and all(link.startswith("https://") for link in links)
