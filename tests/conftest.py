"""Settings shared by all tests."""

import pytest


@pytest.fixture(autouse=True)
def no_backup_key(monkeypatch):
    """Keep a real key on this computer from sending test requests to Gemini."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
