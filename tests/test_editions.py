"""Test how new editions of earlier grants are recognised."""

import pytest

from grant_digest import __main__ as cli
from grant_digest import editions, scoring
from grant_digest.scoring import Verdict
from grant_digest.state import History
from tests.test_digest import (  # noqa: F401  (run is a fixture)
    TODAY,
    call,
    on,
    only,
    run,
)


@pytest.mark.parametrize(
    "reason, wanted",
    [
        ("PLAZO y COFINANCIACIÓN. Encaja.", True),
        ("COFINANCIACIÓN y PLAZO. No da tiempo.", True),
        ("Avisar cuando salga la próxima edición.", True),
        ("TEMA. El plazo es bueno pero no es lo nuestro.", False),
        ("NO ELEGIBLE.", False),
    ],
)
def test_the_teams_comments_say_what_to_watch_for(reason, wanted):
    """Check which comments ask for the next edition."""
    assert editions.wanted_again(reason) is wanted


def entry(tmp_path, found, too_late=False):
    """Return the history entry that recording a call makes."""
    history = History(tmp_path / "none")
    history.record(found, Verdict(score=3, reason="r", too_late=too_late), TODAY, "s")
    return history.entries[found.id]


def test_a_new_edition_needs_a_closed_one_that_looks_the_same(tmp_path):
    """Check what counts as an earlier edition."""
    old = entry(tmp_path, call("NEWS-2027-MEDIA", "Media literacy 2027", "2026-12-01"))
    still_open = entry(tmp_path, call("NEWS-2027-MEDIA", "Media literacy 2027", "2027-02-01"))
    new = entry(tmp_path, call("NEWS-2028-MEDIA", "Media literacy (2028)"))
    other = entry(tmp_path, call("NEWS-2028-RADIO", "Support for community radio stations"))
    assert editions.earlier_edition(new, [old], TODAY) is old
    assert editions.earlier_edition(new, [still_open], TODAY) is None
    assert editions.earlier_edition(other, [old], TODAY) is None
    assert editions.earlier_edition(old, [old], TODAY) is None


def test_the_next_edition_is_sent_at_once_whatever_its_score(run):  # noqa: F811
    """Check that a new edition of a late grant is sent once."""
    path, sent, monkeypatch = run
    late, plain = call("A-2027-X", "Podcasts", "2027-01-05"), call("B", "Other", "2027-12-31")
    verdicts = {late.id: Verdict(score=3, reason="Encaja.", too_late=True)}

    def offer(*calls):
        only(monkeypatch, *calls)
        monkeypatch.setattr(
            scoring, "score_call", lambda *args: verdicts.get(args[3].id, Verdict(score=2, reason="Regular."))
        )

    offer(late, plain)
    on(monkeypatch, 2026, 12, 29)
    cli.main()
    assert "Podcasts" not in "".join(sent)
    assert History(path).entries[late.id].too_late == "yes"

    sent.clear()
    offer(call("A-2028-X", "Podcasts", "2027-12-31"))
    on(monkeypatch, 2027, 1, 11)
    cli.main()
    assert "A-2028" not in "".join(sent) and "Parece una nueva edición de «Podcasts»" in "".join(sent)
    assert "Other" not in "".join(sent)

    sent.clear()
    cli.main()
    assert sent == []  # only once


def test_a_history_saved_before_this_column_still_loads(tmp_path):
    """Check that a history without ``too_late`` can be read."""
    (tmp_path / "history.csv").write_text(
        "id,source,title,link,deadline,score,reason,checked,sent,settings\neu:1,UE,T,l,2027-01-01,3,r,2026-12-01,,s\n"
    )
    assert History(tmp_path).entries["eu:1"].too_late == ""
