from types import SimpleNamespace

import anthropic
import pytest

from grant_digest import usage
from tests.test_digest import call, on, only, run  # noqa: F401  (run is a fixture)

REQUEST = {"model": "claude-sonnet-5", "max_tokens": 4000, "system": "s", "messages": []}


def client(output_tokens=100_000):
    reply = SimpleNamespace(usage=SimpleNamespace(input_tokens=0, output_tokens=output_tokens))
    return SimpleNamespace(messages=SimpleNamespace(parse=lambda **_: reply))


def test_budget_adds_up_and_refuses_before_the_limit():
    budget = usage.Budget(2.03)
    budget.parse(client(), **REQUEST)  # $1.00
    budget.parse(client(), **REQUEST)  # $1.00, and the next could cost over $0.04
    with pytest.raises(usage.LimitReached):
        budget.parse(client(), **REQUEST)
    assert (budget.calls, round(budget.spent, 2)) == (2, 2.0)


def test_calls_in_progress_count_towards_the_limit():
    budget = usage.Budget(0.08)

    def parse(**_):  # a second call starts while the first is still running
        with pytest.raises(usage.LimitReached):
            budget.parse(client(1), **REQUEST)
        return client(1).messages.parse()

    budget.parse(SimpleNamespace(messages=SimpleNamespace(parse=parse)), **REQUEST)
    assert budget.calls == 1
    budget.parse(client(1), **REQUEST)  # the reserve was released


def test_a_limit_that_would_never_stop_is_refused():
    with pytest.raises(ValueError):
        usage.Budget(float("nan"))


@pytest.mark.parametrize("text", ["abc", "0", "-1", "nan", "inf"])
def test_bad_limits_are_refused(monkeypatch, text):
    monkeypatch.setenv("MAX_USD_PER_RUN", text)
    with pytest.raises(SystemExit):
        usage.limit_from_env()


def test_unset_repository_variable_means_the_default(monkeypatch):
    monkeypatch.setenv("MAX_USD_PER_RUN", "")
    assert usage.limit_from_env() == usage.DEFAULT_LIMIT_USD


API_DOWN = anthropic.APIConnectionError(request=None)


@pytest.mark.parametrize("error, text", [(usage.LimitReached("x"), "límite"), (API_DOWN, "falló")])
def test_calls_not_reached_are_kept_for_next_time(run, error, text):  # noqa: F811
    from datetime import date

    from grant_digest import __main__ as cli
    from grant_digest import private_funders, scoring
    from grant_digest.state import History

    path, sent, monkeypatch = run

    def score(client, budget, profile, call, today, *_):
        # Only eu:1 can ever be scored; the others always hit the limit, from any thread.
        if call.id == "eu:1":
            return scoring.Verdict(score=9, reason="encaja")
        raise error

    monkeypatch.setattr(scoring, "score_call", score)
    cli.main()
    private_ids = {f"private:{f.slug}" for f in private_funders.FUNDERS}
    assert set(History(path).entries) == {"eu:1"} | private_ids
    everything = "\n".join(sent)
    assert "Quedan 2 convocatorias" in everything and text in everything
    assert "Uso de IA" in everything


def test_a_run_is_not_a_failure_if_private_funders_still_go_out(run):  # noqa: F811
    from grant_digest import __main__ as cli
    from grant_digest import scoring

    path, sent, monkeypatch = run
    only(monkeypatch, call(1))
    on(monkeypatch, 2027, 1, 4)  # the first run of the month: the digest is due

    def always_limited(client, budget, profile, found, today, *_):
        raise usage.LimitReached("x")

    monkeypatch.setattr(scoring, "score_call", always_limited)
    cli.main()  # every AI call failed, but the private-funders digest still went out
    assert "Fundaciones y becas privadas" in sent[0]


def test_soonest_deadline_is_scored_first():
    from dataclasses import replace

    from grant_digest.__main__ import soonest_first

    dates = ["2027-03-01", "20 días hábiles", "2027-01-01"]
    ordered = sorted((replace(call(), deadline=d) for d in dates), key=soonest_first)
    assert [c.deadline for c in ordered] == ["20 días hábiles", "2027-01-01", "2027-03-01"]


def test_cached_text_is_counted_too():
    tokens = SimpleNamespace(
        input_tokens=0, output_tokens=0, cache_creation_input_tokens=1_000_000, cache_read_input_tokens=1_000_000
    )
    assert usage.cost_of("claude-opus-5-6", tokens) == pytest.approx(4 * 1.25 + 4 * 0.1)
