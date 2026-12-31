"""Tests of the backup model."""

from types import SimpleNamespace

import anthropic
import httpx2 as httpx
import pytest
import requests
from pydantic import BaseModel

from grant_digest import __main__ as cli
from grant_digest import backup, scoring
from grant_digest.scoring import Verdict
from grant_digest.usage import Budget
from tests.test_digest import run  # noqa: F401


class Part(BaseModel):
    """A nested model, which the schema must write out in place."""

    name: str


class Answer(BaseModel):
    """What the fake models are asked for."""

    score: int
    parts: list[Part] = []


REQUEST = dict(
    model="claude-opus-5-6",
    max_tokens=1000,
    system=[{"type": "text", "text": "rules", "cache_control": {"type": "ephemeral"}}],
    messages=[{"role": "user", "content": "the call"}],
    output_config={"effort": "medium"},
    output_format=Answer,
)


def failing_claude():
    def parse(**request):
        raise anthropic.APIConnectionError(request=httpx.Request("POST", "https://example.org"))

    return SimpleNamespace(messages=SimpleNamespace(parse=parse))


def gemini(monkeypatch, status=200, finish="STOP"):
    """Replace Google with a fake, and return the requests it gets."""
    sent = []

    def post(url, json, headers, timeout):
        sent.append((url, json, headers))
        reply = requests.Response()
        reply.status_code = status
        data = {
            "candidates": [{"finishReason": finish, "content": {"parts": [{"text": '{"score": 4}'}]}}],
            "usageMetadata": {
                "promptTokenCount": 1000,
                "candidatesTokenCount": 100,
                "thoughtsTokenCount": 100,
            },
        }
        reply.json = lambda: data
        return reply

    monkeypatch.setenv("GEMINI_API_KEY", "secret-key")
    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(backup.time, "sleep", lambda seconds: None)
    return sent


def test_the_backup_answers_when_claude_fails(monkeypatch):
    """Send the same request to Gemini, and count its cost."""
    sent = gemini(monkeypatch)
    budget = Budget(1.0)
    reply = budget.parse(failing_claude(), **REQUEST)

    assert reply.parsed_output.score == 4 and reply.stop_reason == "end_turn"
    assert (budget.backup_calls, budget.calls) == (1, 1)
    assert budget.spent == pytest.approx((1000 * 1.50 + 200 * 7.50) / 1e6)
    url, body, headers = sent[0]
    assert "secret-key" not in url and headers["x-goog-api-key"] == "secret-key"
    assert body["systemInstruction"] == {"parts": [{"text": "rules"}]}
    assert body["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "MEDIUM"}
    assert "$ref" not in str(body["generationConfig"]["responseJsonSchema"])


@pytest.mark.parametrize("fallback, key", [(False, True), (True, False)])
def test_no_backup_without_a_key_or_when_turned_off(monkeypatch, fallback, key):
    """Raise Claude's error and send nothing elsewhere."""
    sent = gemini(monkeypatch)
    if not key:
        monkeypatch.delenv("GEMINI_API_KEY")
    with pytest.raises(anthropic.APIConnectionError):
        Budget(1.0, fallback=fallback).parse(failing_claude(), **REQUEST)
    assert not sent


@pytest.mark.parametrize("status, attempts", [(403, 1), (503, backup.ATTEMPTS)])
def test_claudes_error_is_raised_if_both_fail(monkeypatch, status, attempts):
    """Callers already handle Claude's errors, and nothing is charged."""
    sent = gemini(monkeypatch, status=status)
    budget = Budget(1.0)
    with pytest.raises(anthropic.APIConnectionError):
        budget.parse(failing_claude(), **REQUEST)
    assert len(sent) == attempts and budget.spent == 0 and budget.backup_calls == 0


def test_a_cut_off_answer_is_unusable(monkeypatch):
    """A reply that didn't finish has no result, like Claude's."""
    gemini(monkeypatch, finish="MAX_TOKENS")
    reply = Budget(1.0).parse(failing_claude(), **REQUEST)
    assert reply.parsed_output is None and reply.stop_reason != "end_turn"


def test_a_busy_service_is_tried_again(monkeypatch):
    """A rate limit that clears doesn't lose the request."""
    sent = gemini(monkeypatch)
    working, statuses = requests.post, iter([429, 503])

    def post(*args, **kwargs):
        reply = working(*args, **kwargs)
        reply.status_code = next(statuses, 200)
        return reply

    monkeypatch.setattr(requests, "post", post)
    assert Budget(1.0).parse(failing_claude(), **REQUEST).parsed_output.score == 4
    assert len(sent) == 3


def test_the_message_says_when_the_backup_answered(run, monkeypatch):  # noqa: F811
    """A whole check with Claude down: the digest goes out and warns the reader."""
    _, messages, _ = run
    gemini(monkeypatch)

    def score(client, budget, *_args):
        budget.parse(failing_claude(), **REQUEST)
        return Verdict(score=1, reason="no")

    monkeypatch.setattr(scoring, "score_call", score)
    cli.main()
    assert "modelo de reserva" in "\n".join(messages)
