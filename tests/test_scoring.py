"""Test concurrent scoring and the cleaning of reasons."""

import anthropic
import pytest

from grant_digest import scoring
from grant_digest.usage import Budget, LimitReached
from tests.test_digest import TODAY, call  # noqa: F401


def test_rules_cover_the_new_cases():
    """Check that the scoring rules name the special cases."""
    for phrase in ("local associations", "District grants", "country or region"):
        assert phrase in scoring.RULES


def test_score_all_keeps_order_and_reports_each_outcome(monkeypatch):
    """Check the outcomes of good, unusable and failed calls."""

    def score(client, budget, profile, found, today, feedback=""):
        if found.id == "eu:1":
            return scoring.Verdict(score=9, reason="a")
        if found.id == "eu:2":
            return None  # an unusable reply, retried next run
        raise anthropic.APIConnectionError(request=None)

    monkeypatch.setattr(scoring, "score_call", score)
    calls = [call(1), call(2), call(3)]
    outcomes, stopped = scoring.score_all(object(), Budget(1), "profile", calls, TODAY)
    assert [o.status for o in outcomes] == ["scored", "unusable", "stopped"]
    assert outcomes[0].verdict.reason == "a"
    assert isinstance(stopped, anthropic.APIConnectionError)


def test_score_all_retries_after_waiting_for_another_call_to_finish(monkeypatch):
    """Check that a call over the limit is tried again."""
    import threading

    one_tried = threading.Event()
    attempts = {"eu:2": 0}

    def score(client, budget, profile, found, today, feedback=""):
        if found.id == "eu:1":
            one_tried.wait(timeout=2)  # let eu:2 hit the limit first
            return scoring.Verdict(score=9, reason="first")
        attempts["eu:2"] += 1
        one_tried.set()
        if attempts["eu:2"] == 1:
            raise LimitReached("x")
        return scoring.Verdict(score=8, reason="second")

    monkeypatch.setattr(scoring, "score_call", score)
    calls = [call(1), call(2)]
    outcomes, stopped = scoring.score_all(object(), Budget(1), "profile", calls, TODAY, max_workers=2)
    assert [o.status for o in outcomes] == ["scored", "scored"]
    assert stopped is None
    assert attempts["eu:2"] == 2  # it had to wait and retry once


def test_score_all_does_not_deadlock_when_every_worker_hits_the_limit_at_once(monkeypatch):
    """Check that the workers all give up instead of waiting."""

    def always_limited(client, budget, profile, found, today, feedback=""):
        raise LimitReached("x")

    monkeypatch.setattr(scoring, "score_call", always_limited)
    calls = [call(n) for n in range(1, 7)]
    outcomes, stopped = scoring.score_all(object(), Budget(1), "profile", calls, TODAY, max_workers=6)
    assert all(o.status == "stopped" for o in outcomes)
    assert isinstance(stopped, LimitReached)


def test_score_all_handles_fewer_calls_than_workers():
    """Check scoring with no calls at all."""
    outcomes, stopped = scoring.score_all(object(), Budget(1), "profile", [], TODAY, max_workers=6)
    assert outcomes == []
    assert stopped is None


@pytest.mark.parametrize(
    "leftover", ["</br>", "”}, ", "'}", "*", "ответ", "\u200b", "}, score adjusted to reflect"]
)
def test_text_left_over_after_the_reason_is_dropped(leftover):
    """Check that stray characters are removed."""
    reason = "Es para centros escolares, no para asociaciones."
    assert scoring.Verdict(score=1, reason=reason + leftover).reason == reason


@pytest.mark.parametrize(
    "reason",
    [
        "Encaja, p.ej. en I+D (máx. 3.000 €). La sede debe estar en Madrid.",
        "Según el art. n.º 5, exige “socios locales”. ¿Encaja? Sí.",
        "Abierto · 30.000 € o 60.000 € (importe fijo)",
    ],
)
def test_normal_reasons_are_left_alone(reason):
    """Check that the cleaning keeps good text."""
    assert scoring.Verdict(score=1, reason=reason).reason == reason
