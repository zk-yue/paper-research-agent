"""Tests use temporary session directories and mocked scholarly indexes."""

import pytest
import requests


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def unexpected_request(*args, **kwargs):
        pytest.fail("Unexpected network request in an offline test")

    monkeypatch.delenv("OPENALEX_API_KEY", raising=False)
    monkeypatch.setattr(requests.Session, "request", unexpected_request)
