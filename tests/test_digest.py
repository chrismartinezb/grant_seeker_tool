"""Test the portals, the whole run, timing and messages.

The fixture and helpers here are shared with other test modules.
"""

import sys
from datetime import date

import pytest
import requests

from grant_digest import __main__ as cli
from grant_digest import (
    bdns,
    discover,
    eu,
    guide,
    pages,
    private_funders,
    rules,
    scoring,
    telegram,
    timing,
)
from grant_digest.models import Call
from grant_digest.official import Official
from grant_digest.scoring import Verdict
from grant_digest.state import History

TODAY = date(2026, 12, 29)
OPEN = {
    "abierto": True,
    "tipoConvocatoria": "Concurrencia competitiva - canónica",
    "fechaFinSolicitud": "2027-01-31",
    "tiposBeneficiarios": [{"descripcion": "PERSONAS JURÍDICAS QUE NO DESARROLLAN ACTIVIDAD"}],
}


def call(n=1, title="Clima", deadline="2027-06-30"):
    """Build a small EU call for the tests."""
    return Call(f"eu:{n}", "UE", title, "https://example.org/a?b=1&c=2", deadline)


@pytest.mark.parametrize(
    "change, reason",
    [
        ({}, None),
        ({"abierto": False}, None),  # the end date wins over the flag
        ({"fechaFinSolicitud": "2026-12-28"}, "closed"),
        ({"fechaFinSolicitud": None, "abierto": False, "textFin": "20 días hábiles"}, None),
        ({"fechaFinSolicitud": None, "abierto": False}, "closed"),
        ({"tipoConvocatoria": "Concesión directa - nominativa"}, "not competitive"),
        ({"tiposBeneficiarios": [{"descripcion": "PERSONAS FÍSICAS"}]}, "applicant not eligible"),
        ({"tiposBeneficiarios": None}, None),
    ],
)
def test_bdns_filter(change, reason):
    """Check which BDNS calls are rejected, and why."""
    assert bdns.rejection_reason(OPEN | change, TODAY) == reason


def _response(data):
    """Fake a successful HTTP response that returns ``data``."""
    from types import SimpleNamespace

    return SimpleNamespace(raise_for_status=lambda: None, json=lambda: data)


def test_bdns_always_searches_the_fixed_topics_too(monkeypatch):
    """Check that the fixed searches run besides the profile's words."""
    seen_queries = []

    def fake_get(url, params, timeout):
        seen_queries.append((params["descripcion"], params["descripcionTipoBusqueda"]))
        return _response({"content": []})

    monkeypatch.setattr(requests, "get", fake_get)
    bdns.search_ids(TODAY, ["mi tema"])
    assert ("mi tema", 2) in seen_queries
    for fixed in bdns.FIXED_SEARCHES:
        assert fixed in seen_queries


def test_bdns_get_retries_once_then_succeeds(monkeypatch):
    """Check that one connection error is retried."""
    attempts = {"n": 0}

    def flaky(url, params, timeout):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise requests.ConnectionError
        return _response({"ok": True})

    monkeypatch.setattr(requests, "get", flaky)
    monkeypatch.setattr(bdns.time, "sleep", lambda seconds: None)
    assert bdns.fetch_detail("1") == {"ok": True}
    assert attempts["n"] == 2


def test_bdns_waits_longer_before_retrying_after_a_rate_limit(monkeypatch):
    """Check that a 429 answer is waited out longer than other errors."""
    attempts = {"n": 0}
    waited = []

    def rate_limited_once(url, params, timeout):
        attempts["n"] += 1
        if attempts["n"] == 1:
            response = requests.Response()
            response.status_code = 429
            raise requests.HTTPError(response=response)
        return _response({"ok": True})

    monkeypatch.setattr(requests, "get", rate_limited_once)
    monkeypatch.setattr(bdns.time, "sleep", waited.append)
    assert bdns.fetch_detail("1") == {"ok": True}
    assert waited == [2.0]  # longer than the 0.5s used for other errors


def test_bdns_get_gives_up_after_one_retry(monkeypatch):
    """Check that a lasting connection error is raised."""

    def always_fails(url, params, timeout):
        raise requests.ConnectionError

    monkeypatch.setattr(requests, "get", always_fails)
    monkeypatch.setattr(bdns.time, "sleep", lambda seconds: None)
    with pytest.raises(requests.ConnectionError):
        bdns.fetch_detail("1")


def test_bulletin_date_is_read_from_a_bocm_link():
    """Check that the publication date comes from the BOCM link."""
    detail = {
        "anuncios": [
            {
                "desDiarioOficial": "BOCM. B.O. DE LA COMUNIDAD DE MADRID",
                "url": "https://www.bocm.es/boletin/CM_Orden_BOCM/2026/10/01/BOCM-20261001-77.PDF",
            }
        ]
    }
    assert bdns.bulletin_date(detail) == "2026-10-01"
    assert bdns.bulletin_date({"anuncios": []}) is None
    assert bdns.bulletin_date({}) is None


def test_to_call_appends_the_bulletin_date_only_for_text_only_deadlines():
    """Check when the BOCM date is added to a deadline."""
    base = {
        "descripcion": "X",
        "fechaFinSolicitud": None,
        "textFin": "10 días hábiles",
        "anuncios": [
            {
                "desDiarioOficial": "BOCM",
                "url": "https://www.bocm.es/boletin/CM_Orden_BOCM/2026/10/01/x.PDF",
            }
        ],
    }
    assert bdns.to_call("1", base).deadline == "10 días hábiles (BOCM: 2026-10-01)"
    assert bdns.to_call("1", base | {"fechaFinSolicitud": "2027-01-01"}).deadline == "2027-01-01"
    assert bdns.to_call("1", base | {"anuncios": []}).deadline == "10 días hábiles"


def test_fetch_open_calls_fetches_details_concurrently_and_filters(monkeypatch):
    """Check that rejected and seen BDNS calls are left out."""
    monkeypatch.setattr(bdns, "search_ids", lambda today, keywords, applicants: ["1", "2", "3"])
    details = {
        "1": OPEN | {"descripcion": "A"},
        "2": OPEN | {"descripcion": "B", "tipoConvocatoria": "Concesión directa - nominativa"},
        "3": OPEN | {"descripcion": "C"},
    }
    monkeypatch.setattr(bdns, "fetch_detail", lambda number: details[number])
    found = bdns.fetch_open_calls(TODAY, seen={"bdns:3"}, keywords=[])
    assert [c.title for c in found] == ["A"]  # 2 rejected, 3 already seen


def test_eu_uses_next_deadline_and_drops_past_calls():
    """Check which cut-off date an EU call gets."""

    def result(*dates):
        return {"metadata": {"identifier": ["LIFE-X"], "title": ["T"], "deadlineDate": list(dates)}}

    found = eu.to_call(result("2027-09-01T00:00", "2026-01-01T00:00", "2027-03-01T00:00"), TODAY)
    assert found.deadline == "2027-03-01"
    assert found.link.endswith("/life-x")
    assert eu.to_call(result("2026-01-01T00:00"), TODAY) is None


def test_eu_falls_back_to_the_call_title():
    """Check the title of a topic that only repeats its identifier."""
    metadata = {
        "identifier": ["X"],
        "title": ["X"],
        "callTitle": ["Real title"],
        "deadlineDate": ["2027-01-01"],
    }
    assert eu.to_call({"metadata": metadata}, TODAY).title == "Real title"


def test_horizon_calls_are_dropped_before_scoring(monkeypatch):
    """Check that DROP_HORIZON controls Horizon topics."""

    def result(type_of_action):
        return {
            "metadata": {
                "identifier": ["X"],
                "title": ["T"],
                "deadlineDate": ["2027-01-01"],
                "typesOfAction": [type_of_action],
            }
        }

    assert eu.to_call(result("HORIZON Innovation Actions"), TODAY) is None
    assert eu.to_call(result("LIFE Project Grants"), TODAY) is not None
    monkeypatch.setattr(eu, "DROP_HORIZON", False)
    assert eu.to_call(result("HORIZON Innovation Actions"), TODAY) is not None


def test_pass_through_search_stops_at_an_empty_page(monkeypatch):
    """Check that the search stops at a page that isn't full."""
    pages = [[{"a": 1}] * eu.PAGE_SIZE, [{"a": 2}] * eu.PAGE_SIZE, []]
    requested = []

    def fake_post(url, params, files, timeout):
        requested.append(params["pageNumber"])
        batch = pages[params["pageNumber"] - 1]
        return _response({"results": batch})

    monkeypatch.setattr(eu.requests, "post", fake_post)
    monkeypatch.setattr(eu.time, "sleep", lambda seconds: None)
    results = eu.search_pass_through()
    assert requested == [1, 2, 3]  # stopped once a page came back under PAGE_SIZE
    assert len(results) == 2 * eu.PAGE_SIZE


def test_pass_through_search_has_a_safety_cap_on_pages(monkeypatch):
    """Check that the search can't loop forever."""
    requested = []

    def always_full_page(url, params, files, timeout):
        requested.append(params["pageNumber"])
        return _response({"results": [{"a": 1}] * eu.PAGE_SIZE})

    monkeypatch.setattr(eu.requests, "post", always_full_page)
    monkeypatch.setattr(eu.time, "sleep", lambda seconds: None)
    results = eu.search_pass_through()
    assert len(requested) == eu.MAX_SAFETY_PAGES
    assert len(results) == eu.MAX_SAFETY_PAGES * eu.PAGE_SIZE


def test_pass_through_call_uses_reference_and_strips_html():
    """Check the id, text and length of a pass-through grant."""
    metadata = {
        "REFERENCE": ["82COMPETITIVE_CALLen"],
        "identifier": ["SHARED-BY-SEVERAL-CALLS"],
        "callTitle": ["EHDEN Data Partner Call 6"],
        "deadlineDate": ["2027-06-14T18:00:00.000+0000"],
        "budget": ["2000000"],
        "description": ["<p>Hello  <b>world</b></p>"],
        "beneficiaryAdministration": ["<p>Who can apply</p>" + "x" * (eu.DETAIL_LENGTH + 500)],
    }
    result = {"metadata": metadata, "url": "https://example.org/topic-details/82"}
    found = eu.to_pass_through_call(result, TODAY)
    assert found.id == "eu:82COMPETITIVE_CALLen"  # not the shared identifier
    assert found.title == "EHDEN Data Partner Call 6"
    assert found.link == "https://example.org/topic-details/82"
    assert "Hello world" in found.details
    assert "<" not in found.details
    who_line = next(line for line in found.details.splitlines() if line.startswith("Who can apply"))
    assert len(who_line) <= len("Who can apply: ") + eu.DETAIL_LENGTH


def test_pass_through_call_drops_missing_reference_and_past_deadlines():
    """Check which pass-through grants are dropped."""
    no_reference = {"metadata": {"deadlineDate": ["2027-01-01"]}}
    assert eu.to_pass_through_call(no_reference, TODAY) is None
    past = {"metadata": {"REFERENCE": ["R"], "deadlineDate": ["2020-01-01"]}}
    assert eu.to_pass_through_call(past, TODAY) is None


def test_fetch_pass_through_grants_dedupes_by_reference_and_filters_seen(monkeypatch):
    """Check that each grant comes once and seen ones don't."""

    def fake_search():
        return [
            {
                "metadata": {"REFERENCE": ["R1"], "callTitle": ["A"], "deadlineDate": ["2027-01-01"]},
                "url": "u1",
            },
            {
                "metadata": {"REFERENCE": ["R1"], "callTitle": ["A again"], "deadlineDate": ["2027-01-01"]},
                "url": "u1",
            },
            {
                "metadata": {"REFERENCE": ["R2"], "callTitle": ["B"], "deadlineDate": ["2027-01-01"]},
                "url": "u2",
            },
        ]

    monkeypatch.setattr(eu, "search_pass_through", fake_search)
    assert {c.id for c in eu.fetch_pass_through_grants(TODAY, seen=set())} == {"eu:R1", "eu:R2"}
    assert {c.id for c in eu.fetch_pass_through_grants(TODAY, seen={"eu:R1"})} == {"eu:R2"}


def test_messages_are_escaped_ranked_and_split():
    """Check that messages are safe HTML, ranked and within limits."""
    matches = [(call(n, "<b>&" + "x" * 290), Verdict(score=3 + n % 3, reason="r" * 400)) for n in range(20)]
    messages = telegram.build_messages(matches, [])
    assert len(messages) > 1
    assert all(len(m) <= telegram.MAX_LENGTH for m in messages)
    assert "&lt;b&gt;&amp;x" in messages[0]
    assert messages[0].index("5/5") < messages[0].index("https://")


def test_telegram_errors_never_contain_the_token(monkeypatch):
    """Check that a failed send can't leak the bot's token."""

    def fail(url, **_):
        raise requests.ConnectionError(f"failed: {url}")

    monkeypatch.setattr(requests, "post", fail)
    with pytest.raises(telegram.TelegramError) as error:
        telegram.send("123:SECRET", "1", ["hi"])
    assert "SECRET" not in str(error.value)
    assert error.value.__suppress_context__


PAYS = "La ayuda cubre la totalidad de los gastos del proyecto"


def reading(**changes):
    """Fake the model's answer about the official rules.

    Everything is good unless ``changes`` says otherwise.
    """
    unknown = rules.Fact(text="", quote="")
    answer = dict.fromkeys(("advance", "fees", "age", "partners", "amount", "closes"), unknown)
    answer |= {
        "pays": rules.Fact(text="la totalidad", quote=PAYS),
        "project": "encaja con el Proyecto X",
        "applicants": [rules.Applicant(name="Asociación", can_apply="yes", why="")],
        "broken": [], "doubts": [], "too_late": False, "score": 5,
    }  # fmt: skip
    return rules.Reading(**(answer | changes))


@pytest.fixture
def run(monkeypatch, tmp_path):
    """Set up a whole run with fake portals, scoring and Telegram.

    Return the data folder, the list of sent messages and monkeypatch.
    """
    path, sent = tmp_path / "private", []

    def broken(today, seen, who):
        raise requests.ConnectionError

    monkeypatch.setattr(sys, "argv", ["grant_digest", "--data", str(path)])
    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "ORG_PROFILE", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(name, "x")
    monkeypatch.setattr(
        cli,
        "SOURCES",
        {
            "BDNS": broken,
            "UE": lambda today, seen, who: [
                c for c in (call(1, "PRIVATE"), call(2), call(3)) if c.id not in seen
            ],
        },
    )
    verdicts = {
        "eu:1": Verdict(score=5, reason="encaja"),
        "eu:2": Verdict(score=1, reason="no"),
        "eu:3": None,
    }
    monkeypatch.setattr(scoring, "score_call", lambda client, budget, profile, c, *_: verdicts[c.id])
    monkeypatch.setattr(telegram, "send", lambda token, chat, messages: sent.extend(messages))
    monkeypatch.setattr(guide.Reader, "read", lambda self, call_id, link="": Official(PAYS))
    monkeypatch.setattr(rules, "ask", lambda *_: reading())
    monkeypatch.setattr(private_funders, "FUNDERS", [])
    monkeypatch.setattr(pages, "PAGES", [])
    monkeypatch.setattr(discover, "PAGES", [])
    monkeypatch.setattr(discover, "TOPICS", [])
    monkeypatch.setattr(guide, "write", lambda *_: guide.Guide(why=["porque sí"]))
    return path, sent, monkeypatch


def on(monkeypatch, year, month, day):
    """Make the program run as if today were this date."""

    class Today(date):
        @classmethod
        def today(cls):
            return date(year, month, day)

    monkeypatch.setattr(cli, "date", Today)


def only(monkeypatch, *calls):
    """Make one healthy source offer these calls, all a good fit."""
    monkeypatch.setattr(
        cli, "SOURCES", {"UE": lambda today, seen, who: [c for c in calls if c.id not in seen]}
    )
    monkeypatch.setattr(scoring, "score_call", lambda *_: Verdict(score=5, reason="encaja"))


def test_run_reports_failures_and_keeps_a_dated_history(run, capsys):
    """Check a run with a failing portal and an unscored call."""
    path, sent, monkeypatch = run
    on(monkeypatch, 2027, 1, 4)
    cli.main()
    assert "PRIVATE" in sent[0] and "BDNS" in "".join(sent)
    entries = History(path).entries
    assert set(entries) == {"eu:1", "eu:2"}  # the unscored call is retried
    assert entries["eu:1"].score == 5 and "encaja" in entries["eu:1"].reason
    assert (entries["eu:1"].checked, entries["eu:1"].sent) == ("2027-01-04", "2027-01-04")
    assert entries["eu:2"].sent == ""
    assert "PRIVATE" not in capsys.readouterr().out  # logs show counts only


def test_a_weekly_run_only_sends_what_cannot_wait(run):
    """Check what weekly and monthly runs send."""
    path, sent, monkeypatch = run
    only(monkeypatch)
    on(monkeypatch, 2027, 1, 4)
    cli.main()
    assert "Resumen del mes" in sent[0]
    sent.clear()

    on(monkeypatch, 2027, 1, 11)
    cli.main()
    assert not sent  # nothing new, so no message

    only(monkeypatch, call(1, "SOON", "2027-01-25"), call(2, "LATER"), call(3, "TEXT", "20 días hábiles"))
    on(monkeypatch, 2027, 1, 18)
    cli.main()
    assert "SOON" in sent[0] and "TEXT" in sent[0] and "LATER" not in sent[0]
    sent.clear()

    on(monkeypatch, 2027, 2, 1)
    cli.main()
    assert "Resumen del mes" in sent[0]
    assert "LATER" in sent[0] and "SOON" not in sent[0] and "TEXT" not in sent[0]
    assert History(path).last_digest == date(2027, 2, 1)


def test_the_digest_leaves_out_calls_that_closed_meanwhile(run):
    """Check that a late digest drops the closed calls."""
    _, sent, monkeypatch = run
    on(monkeypatch, 2027, 1, 4)
    only(monkeypatch, call(1, "CLOSED", "2027-01-20"), call(2, "OPEN"))

    def fail(*_):
        raise telegram.TelegramError("no")

    with monkeypatch.context() as broken:
        broken.setattr(telegram, "send", fail)
        with pytest.raises(telegram.TelegramError):
            cli.main()
    on(monkeypatch, 2027, 1, 25)
    cli.main()
    assert "Resumen del mes" in sent[0]  # the failed digest is made up
    assert "OPEN" in sent[0] and "CLOSED" not in sent[0]


def test_failed_send_keeps_the_scores_and_sends_next_time(run):
    """Check that nothing is lost or marked sent if sending fails."""
    path, sent, monkeypatch = run

    def fail(*_):
        raise telegram.TelegramError("no")

    with monkeypatch.context() as broken:
        broken.setattr(telegram, "send", fail)
        with pytest.raises(telegram.TelegramError):
            cli.main()
    assert History(path).entries["eu:1"].sent == ""
    assert History(path).last_digest is None
    cli.main()
    assert "encaja" in sent[0]


@pytest.mark.parametrize(
    "last, today, due",
    [
        (None, date(2027, 1, 11), True),
        (date(2027, 1, 4), date(2027, 1, 25), False),
        (date(2027, 1, 4), date(2027, 2, 1), True),
        (date(2026, 1, 5), date(2027, 1, 4), True),
    ],
)
def test_one_digest_a_month(last, today, due):
    """Check when the monthly digest is due."""
    assert timing.digest_is_due(last, today) == due


def test_time_to_apply_is_counted_from_the_next_digest():
    """Check the limit between waiting and sending now."""
    today = date(2027, 1, 11)
    assert timing.next_digest(today) == date(2027, 2, 1)
    assert timing.cannot_wait(call(deadline="2027-02-21"), today)
    assert not timing.cannot_wait(call(deadline="2027-02-22"), today)


def test_titles_cannot_become_spreadsheet_formulas(tmp_path):
    """Check that saved titles are safe to open in a spreadsheet."""
    history = History(tmp_path)
    history.record(call(1, '=HYPERLINK("x")'), Verdict(score=7, reason='a,\n"b"'), TODAY, "s")
    history.save()
    again = History(tmp_path)
    assert again.entries["eu:1"].title.startswith("'=")
    assert again.entries["eu:1"].reason == 'a,\n"b"'
    before = (tmp_path / "history.csv").read_text()
    again.save()
    assert (tmp_path / "history.csv").read_text() == before


def test_dry_run_is_refused_in_github_actions(run):
    """Check that private results can't reach a public log."""
    _, sent, monkeypatch = run
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setattr(sys, "argv", ["grant_digest", "--dry-run"])
    with pytest.raises(SystemExit):
        cli.main()
    assert not sent
