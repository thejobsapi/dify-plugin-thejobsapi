"""Shared fixtures. Tests are offline: sockets are blocked and HTTP is answered in-process."""

from __future__ import annotations

import json
import socket
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from thejobsapi_client import TheJobsApiClient

FIXTURES = Path(__file__).parent / "fixtures"
# An invented key in the documented shape. It is not a real credential.
FAKE_KEY = "tja_live_offline0000fixture0000key"


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("a test tried to open a real network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def load_fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def json_response(payload: Any, status: int = 200, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, json=payload, headers=headers)


def problem(status: int, detail: str = "", headers: dict[str, str] | None = None, **extra: Any) -> httpx.Response:
    body = {
        "type": f"https://httpproblems.com/http-status/{status}",
        "title": "Problem",
        "status": status,
        "detail": detail,
        "instance": "/v1/jobs",
        **extra,
    }
    all_headers = {"content-type": "application/problem+json", **(headers or {})}
    return httpx.Response(status, content=json.dumps(body).encode(), headers=all_headers)


class Recorder:
    """Answers requests from a queue (or a function) and remembers what was sent."""

    def __init__(self, *answers: httpx.Response | Exception | Callable[[httpx.Request], httpx.Response]) -> None:
        self.answers = list(answers)
        self.requests: list[httpx.Request] = []
        self.sleeps: list[float] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if not self.answers:
            raise AssertionError(f"unexpected extra request: {request.url}")
        answer = self.answers[0]
        if callable(answer):  # a function answers every remaining request
            return answer(request)
        self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def client(self, key: str = FAKE_KEY) -> TheJobsApiClient:
        return TheJobsApiClient(key, transport=httpx.MockTransport(self.handler), sleep=self.sleeps.append)

    @property
    def queries(self) -> list[dict[str, str]]:
        return [dict(request.url.params) for request in self.requests]


@pytest.fixture
def recorder() -> type[Recorder]:
    return Recorder
