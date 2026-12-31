"""Count what the paid model calls cost, and refuse any that could pass the limit."""

import json
import math
import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

import anthropic
from anthropic.types import Message, ParsedMessage, Usage
from pydantic import ValidationError

from . import backup

# USD per million tokens (input, output), checked December 2026. Gemini's are the 2027 prices.
PRICES = {
    "claude-sonnet-5": (2.00, 10.00),
    "claude-sonnet-5-6": (2.00, 10.00),
    "claude-opus-5-6": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-fable-5-2": (8.00, 40.00),  # only used by the evaluation
    "gemini-3.8-flash": (1.50, 7.50),
    "gemini-4-carbon": (4.00, 20.00),
}

DEFAULT_LIMIT_USD = 2.50
# Text kept in the cache for five minutes costs this many times the input price.
CACHE_WRITE = 1.25
CACHE_READ = 0.1  # less on the newest models, so the estimate is never too low
WEB_SEARCH = 0.01  # USD each
SCHEMA_TOKENS = 1500  # allowance for the output format the API adds to the prompt


class LimitReached(RuntimeError):
    """A paid request could pass the spending limit."""


def cost(model: str, input_tokens: int, output_tokens: int) -> float:
    """Return the price in USD of the input and output tokens."""
    price_in, price_out = PRICES[model]
    return (input_tokens * price_in + output_tokens * price_out) / 1e6


def cost_of(model: str, usage: Usage | SimpleNamespace) -> float:
    """Return the price in USD of a reply, from its usage.

    It includes cached tokens and web searches.
    """
    written = getattr(usage, "cache_creation_input_tokens", None) or 0
    read = getattr(usage, "cache_read_input_tokens", None) or 0
    price_in, _ = PRICES[model]
    cached = (written * CACHE_WRITE + read * CACHE_READ) * price_in / 1e6
    tools = getattr(usage, "server_tool_use", None)
    searches = (getattr(tools, "web_search_requests", None) or 0) * WEB_SEARCH
    return cost(model, usage.input_tokens, usage.output_tokens) + cached + searches


def limit_from_env() -> float:
    """Return the spending limit of one run.

    It is read from MAX_USD_PER_RUN, or DEFAULT_LIMIT_USD if unset. Exit
    if the value isn't a number above 0.
    """
    text = os.environ.get("MAX_USD_PER_RUN", "").strip()
    if not text:
        return DEFAULT_LIMIT_USD
    try:
        return Budget(float(text)).limit
    except ValueError:
        raise SystemExit("MAX_USD_PER_RUN must be a number above 0, such as 1.50.") from None


class Budget:
    """Every paid call goes through here, and sets its worst-case cost aside first.

    That way the limit holds even when several calls run at once. A web search is the exception:
    see search().
    """

    def __init__(self, limit: float, fallback: bool = True) -> None:
        """Start an empty budget of ``limit`` USD.

        Raise ValueError unless the limit is a finite number above 0. Without
        ``fallback``, a request that Claude can't answer is never sent to the backup.
        """
        if not (math.isfinite(limit) and limit > 0):  # comparing with nan never stops
            raise ValueError("the limit must be a number above 0")
        self.limit = limit
        self.spent = 0.0
        self.calls = 0
        self.fallback = fallback
        self.backup_calls = 0  # answered by the backup because Claude failed
        self._reserved = 0.0
        self._lock = threading.Lock()

    @contextmanager
    def holding(self, share: float) -> Iterator[None]:
        """Keep a share of the limit out of reach for a while.

        This saves money for what has to run later.
        """
        amount = self.limit * share
        with self._lock:
            self._reserved += amount
        try:
            yield
        finally:
            with self._lock:
                self._reserved -= amount

    def parse(
        self, client: anthropic.Anthropic, *, model: str, max_tokens: int, **request
    ) -> ParsedMessage[Any]:
        """Make a structured request within the limit.

        The worst-case cost is set aside before the request. Raise
        LimitReached if it doesn't fit. If Claude fails and there is a backup,
        ask that instead.
        """
        try:
            return self._parse(client, model=model, max_tokens=max_tokens, **request)
        except anthropic.APIError as error:
            if not (self.fallback and backup.available()):
                raise
            try:
                reply = self._parse(client, model=backup.MODEL, max_tokens=max_tokens, **request)
            except backup.BackupError as failure:
                print(failure)  # a status code only
                raise error from failure  # callers handle Claude's errors
            with self._lock:
                self.backup_calls += 1
            return reply

    def _parse(
        self, client: anthropic.Anthropic, *, model: str, max_tokens: int, **request
    ) -> ParsedMessage[Any]:
        """Send one structured request to the model's own company, within the limit."""
        # A token is at least one byte, so the byte count can't be too low.
        prompt = json.dumps([request["system"], request["messages"]], ensure_ascii=False)
        most = (len(prompt.encode()) + SCHEMA_TOKENS) * CACHE_WRITE
        worst = cost(model, math.ceil(most), max_tokens)
        with self._lock:
            if self.spent + self._reserved + worst > self.limit:
                raise LimitReached(f"the ${self.limit:.2f} limit")
            self._reserved += worst

        charge = 0.0
        try:
            reply: Any  # Gemini's has the same parts as Claude's
            if model.startswith("gemini-"):
                reply = backup.parse(model, max_tokens, **request)
            else:
                reply = client.messages.parse(model=model, max_tokens=max_tokens, **request)
            charge = cost_of(model, reply.usage)
            return reply
        except ValidationError:
            charge = worst  # billed, but the usage is lost with the reply
            raise
        finally:
            with self._lock:
                self._reserved -= worst
                self.spent += charge
                self.calls += charge > 0

    def search(
        self, client: anthropic.Anthropic, allowance: float, *, model: str, **request
    ) -> Message:
        """Make a request that searches the web.

        What it finds is billed too, and has no known limit. So
        ``allowance`` is an estimate, and one call can pass the limit by
        what it costs above it.
        """
        with self._lock:
            if self.spent + self._reserved + allowance > self.limit:
                raise LimitReached(f"the ${self.limit:.2f} limit")
            self._reserved += allowance
        charge = 0.0
        try:
            reply = client.messages.create(model=model, **request)
            charge = cost_of(model, reply.usage)
            return reply
        finally:
            with self._lock:
                self._reserved -= allowance
                self.spent += charge
                self.calls += charge > 0
