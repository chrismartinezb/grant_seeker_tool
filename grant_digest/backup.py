"""Ask Gemini when Claude can't answer, so that the tool doesn't depend on one company.

It is off unless GEMINI_API_KEY is set. Only structured requests have a backup: the web search
for new funders does not.
"""

import os
import time
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import requests
from pydantic import BaseModel

MODEL = "gemini-3.8-flash"
API = "https://generativelanguage.googleapis.com/v1beta/models"
ATTEMPTS = 5
WAIT = 4.0  # seconds, doubled each time: a minute in all, as long as a rate limit window


class BackupError(RuntimeError):
    """Gemini could not answer either."""


@dataclass
class Reply:
    """The parts of a Claude reply that the tool reads."""

    parsed_output: Any
    stop_reason: str
    usage: SimpleNamespace


def available() -> bool:
    """Return whether a key for the backup is set."""
    return bool(os.environ.get("GEMINI_API_KEY", "").strip())


def _text(content: str | list[dict]) -> list[dict]:
    """Turn Claude's text or text blocks into Gemini's parts."""
    if isinstance(content, str):
        return [{"text": content}]
    return [{"text": block["text"]} for block in content]


def _schema(output_format: type[BaseModel]) -> dict:
    """Return the JSON schema of the answer, with nested models written out in place."""
    schema = output_format.model_json_schema()
    definitions = schema.pop("$defs", {})

    def inline(node: Any) -> Any:
        if isinstance(node, list):
            return [inline(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return inline(definitions[node["$ref"].rsplit("/", 1)[-1]])
        return {key: inline(value) for key, value in node.items() if key != "default"}

    return inline(schema)


def _post(model: str, body: dict) -> dict:
    """Send one request, and try again if the service is busy or unreachable."""
    # In a header, so that the key never shows up in an error message with the address.
    headers = {"x-goog-api-key": os.environ["GEMINI_API_KEY"].strip()}
    for attempt in range(ATTEMPTS):
        try:
            url = f"{API}/{model}:generateContent"
            response = requests.post(url, json=body, headers=headers, timeout=300)
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError) as error:
            answer = getattr(error, "response", None)
            status = answer.status_code if answer is not None else None
            refused = status is not None and status < 500 and status != 429
            if refused or attempt == ATTEMPTS - 1:
                raise BackupError(f"Gemini failed ({status or type(error).__name__})") from error
            time.sleep(WAIT * 2**attempt)
    raise AssertionError("unreachable: the last attempt raises")


def parse(
    model: str,
    max_tokens: int,
    *,
    system: str | list[dict],
    messages: list[dict],
    output_format: type[BaseModel],
    output_config: dict | None = None,
) -> Reply:
    """Make the same structured request that would have gone to Claude."""
    config: dict[str, Any] = {
        "maxOutputTokens": max_tokens,
        "responseMimeType": "application/json",
        "responseJsonSchema": _schema(output_format),
    }
    if effort := (output_config or {}).get("effort"):
        config["thinkingConfig"] = {"thinkingLevel": effort.upper()}
    data = _post(
        model,
        {
            "systemInstruction": {"parts": _text(system)},
            "contents": [{"role": "user", "parts": _text(m["content"])} for m in messages],
            "generationConfig": config,
        },
    )
    counts = data.get("usageMetadata", {})
    usage = SimpleNamespace(
        input_tokens=counts.get("promptTokenCount", 0),
        # Thinking is billed as output.
        output_tokens=counts.get("candidatesTokenCount", 0) + counts.get("thoughtsTokenCount", 0),
    )
    candidate = (data.get("candidates") or [{}])[0]
    finish = candidate.get("finishReason", "refusal")  # no candidate: the prompt was blocked
    if finish != "STOP":
        return Reply(None, finish, usage)
    parts = candidate.get("content", {}).get("parts", [])
    text = "".join(part.get("text", "") for part in parts if not part.get("thought"))
    return Reply(output_format.model_validate_json(text), "end_turn", usage)
