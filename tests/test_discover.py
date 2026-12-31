"""Test the monthly search for new funders."""

import json
from datetime import date
from types import SimpleNamespace

import pytest

from grant_digest import __main__ as cli
from grant_digest import discover, telegram, usage, webpage
from grant_digest.usage import Budget
from tests.test_digest import on, only, run  # noqa: F401  (run is a fixture)

TODAY = date(2027, 1, 4)
PROFILE = "PERFIL SECRETO"
NEW = "https://www.nueva.example/ayudas"


class Claude:
    """A fake client that finds the given links and picks the first."""

    def __init__(self, *links, searched=None, input_tokens=1000):
        """Set the links to suggest and those the search returns."""
        self.requests = []
        self.links, self.searched = links, links if searched is None else searched
        self.input_tokens = input_tokens
        self.messages = SimpleNamespace(create=self.create, parse=self.parse)

    def create(self, **request):
        """Fake a web search reply that lists the links."""
        self.requests.append(request)
        funders = [{"name": f"F{n}", "link": link} for n, link in enumerate(self.links)]
        results = [SimpleNamespace(url=link) for link in self.searched]
        return SimpleNamespace(
            stop_reason="end_turn",
            content=[
                SimpleNamespace(type="text", text="Busco."),
                SimpleNamespace(type="web_search_tool_result", content=results),
                SimpleNamespace(type="text", text=json.dumps({"funders": funders})),
            ],
            usage=SimpleNamespace(
                input_tokens=self.input_tokens, output_tokens=0,
                server_tool_use=SimpleNamespace(web_search_requests=2),
            ),
        )  # fmt: skip

    def parse(self, **request):
        """Fake the choice, with a repeated and an unknown number."""
        self.requests.append(request)
        chosen = [discover.Choice(number=n, why="Financia clima.") for n in (1, 1, 99)]
        return SimpleNamespace(
            stop_reason="end_turn",
            parsed_output=discover.Choices(chosen=chosen),
            usage=SimpleNamespace(input_tokens=0, output_tokens=0),
        )


@pytest.fixture(autouse=True)
def web(monkeypatch):
    """Fake page downloads; links with "rota" can't be read."""

    def fetch(link):
        if "rota" in link:
            raise webpage.Unreadable
        return "Fundación con convocatorias"

    monkeypatch.setattr(webpage, "fetch", fetch)


def test_searches_find_new_readable_funders_and_never_see_the_profile(tmp_path):
    """Check what is suggested and that searches are anonymous."""
    known, broken = discover.PAGES[0].link, "https://rota.example/"
    claude = Claude(known, broken, NEW, "https://inventada.example/", searched=[known, broken, NEW])
    funders = discover.Funders(tmp_path)
    assert not funders.search(claude, Budget(100), PROFILE, TODAY)
    assert [row.link for row in funders.rows] == [NEW]
    *searches, choice = claude.requests
    assert len(searches) == len(discover.TOPICS)
    assert all(PROFILE not in str(request) for request in searches)
    assert PROFILE in choice["system"] and "tools" not in choice
    funders.save()

    again = discover.Funders(tmp_path)
    assert not again.search_is_due(date(2027, 1, 25)) and again.search_is_due(date(2027, 2, 1))
    again.search(Claude(NEW), Budget(100), PROFILE, TODAY)
    assert len(again.rows) == 1  # not suggested twice


def test_a_search_late_in_a_month_is_not_repeated_days_later(tmp_path):
    """Check the minimum gap between two searches."""
    funders = discover.Funders(tmp_path)
    assert funders.search_is_due(date(2026, 12, 29))
    funders.last_search = date(2026, 12, 29)
    assert not funders.search_is_due(date(2027, 1, 4)) and funders.search_is_due(date(2027, 2, 1))


def test_the_search_stops_at_its_limit_and_says_so(tmp_path):
    """Check that the search keeps within its budget."""
    claude = Claude(input_tokens=245_000)  # $0.98 and two searches: $1.00 a topic
    budget = Budget(2.5)
    problems = discover.Funders(tmp_path).search(claude, budget, PROFILE, TODAY)
    assert round(budget.spent, 2) == 2.0  # the third could cost another dollar
    assert "2 de 8" in problems[0]


def test_only_a_yes_adds_a_page(tmp_path):
    """Check how the decisions in funders.csv are read."""
    (tmp_path / "funders.csv").write_text(
        "\ufeffwatch,name,link,why,found,sent\n"
        "Sí,A,https://a.example/,,2027-01-04,2027-01-04\n"
        "no,B,https://b.example/,,2027-01-04,2027-01-04\n"
        ",C,https://[oops,,2027-01-04,2027-01-04\n",
        encoding="utf-8",
    )
    funders = discover.Funders(tmp_path)
    assert [page.name for page in funders.pages()][0] == "A"
    assert len(funders.pages()) == len(discover.PAGES) + 1
    assert "b.example" in funders.known_hosts()


def test_the_digest_shows_each_suggestion_once(run):  # noqa: F811
    """Check that a suggestion is sent in one digest only."""
    path, sent, monkeypatch = run
    only(monkeypatch)
    row = discover.Suggestion("", "Fundación <Nueva>", NEW, "Financia clima.", "2027-01-04")

    def search(self, *_):
        self.rows.append(row)
        self.last_search = TODAY
        return []

    monkeypatch.setattr(discover.Funders, "search", search)
    on(monkeypatch, 2027, 1, 4)
    cli.main()
    text = "".join(sent)
    assert "Fundación &lt;Nueva&gt;" in text and "funders.csv" in text
    sent.clear()
    monkeypatch.setattr(discover.Funders, "search", lambda self, *_: [])
    on(monkeypatch, 2027, 1, 11)
    cli.main()
    assert not sent
    on(monkeypatch, 2027, 2, 1)
    cli.main()
    assert sent and "Nueva" not in "".join(sent)


def test_a_failed_send_keeps_the_suggestions(run):  # noqa: F811
    """Check that unsent suggestions are sent next time."""
    path, sent, monkeypatch = run
    only(monkeypatch)

    def search(self, *_):
        self.rows.append(discover.Suggestion("", "Nueva", NEW, "Clima.", "2027-01-04"))
        self.last_search = TODAY
        return []

    def fail(*_):
        raise telegram.TelegramError("no")

    monkeypatch.setattr(discover.Funders, "search", search)
    on(monkeypatch, 2027, 1, 4)
    with monkeypatch.context() as broken:
        broken.setattr(telegram, "send", fail)
        with pytest.raises(telegram.TelegramError):
            cli.main()
    cli.main()
    assert "".join(sent).count("Clima.") == 1


def test_searches_are_part_of_the_cost():
    """Check that web searches are charged."""
    used = SimpleNamespace(
        input_tokens=0, output_tokens=0, server_tool_use=SimpleNamespace(web_search_requests=3)
    )
    assert usage.cost_of("claude-opus-5-6", used) == pytest.approx(0.03)
