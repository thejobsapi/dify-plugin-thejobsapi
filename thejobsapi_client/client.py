"""Bounded, read-only HTTPS client for The Jobs API (https://thejobsapi.com/docs)."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping
from typing import Any

import httpx

BASE_URL = "https://api.thejobsapi.com"
USER_AGENT = "thejobsapi-dify-plugin/0.0.3 (+https://thejobsapi.com/integrations)"

CONNECT_TIMEOUT_SECONDS = 5.0
READ_TIMEOUT_SECONDS = 15.0
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_ERROR_BODY_BYTES = 64 * 1024

MAX_RETRIES = 2
MAX_RETRY_WAIT_SECONDS = 10.0
DEFAULT_BACKOFF_SECONDS = (1.0, 2.0)

MAX_KEY_LENGTH = 512
MAX_DETAIL_LENGTH = 300

KEYS_URL = "https://thejobsapi.com/dashboard/keys"
PRICING_URL = "https://thejobsapi.com/pricing"
BILLING_URL = "https://thejobsapi.com/dashboard/billing"
ERRORS_URL = "https://thejobsapi.com/docs/errors"
SIGN_UP_URL = "https://thejobsapi.com/sign-up"

TRANSIENT_STATUSES = frozenset({502, 503, 504})


class TheJobsApiError(Exception):
    """A failure with a message that is safe to show to the user."""

    def __init__(self, message: str, *, status: int | None = None, key_accepted: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.key_accepted = key_accepted


def clean_api_key(raw_key: Any) -> str:
    """Return the key ready for the Authorization header, or raise."""
    if not isinstance(raw_key, str) or not raw_key.strip():
        raise TheJobsApiError(
            f"The Jobs API key is missing. Create one at {KEYS_URL} (new accounts start a free trial at {SIGN_UP_URL})."
        )
    key = raw_key.strip()
    if key.lower().startswith("bearer"):
        raise TheJobsApiError("Paste The Jobs API key on its own, without the word Bearer.")
    if len(key) > MAX_KEY_LENGTH or any(ord(char) < 33 or ord(char) > 126 for char in key):
        raise TheJobsApiError(
            f"The Jobs API key contains spaces or characters a key cannot have. Copy it again from {KEYS_URL}."
        )
    return key


def sample_access(credentials: Mapping[str, Any]) -> bool:
    """Existing connections have only an API key and retain account access."""
    access = credentials.get("access") or "account"
    if access not in ("sample", "account"):
        raise TheJobsApiError("Choose sample or account access in Dify.")
    return access == "sample"


class TheJobsApiClient:
    """Makes GET requests to ``https://api.thejobsapi.com`` and nothing else."""

    def __init__(
        self,
        raw_api_key: Any,
        *,
        sample: bool = False,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.sample = sample
        self._api_key = "" if sample else clean_api_key(raw_api_key)
        self._sleep = sleep
        self.requests_made = 0
        self._client = httpx.Client(
            base_url=BASE_URL,
            timeout=httpx.Timeout(READ_TIMEOUT_SECONDS, connect=CONNECT_TIMEOUT_SECONDS),
            follow_redirects=False,
            transport=transport,
            headers={
                **({} if sample else {"Authorization": f"Bearer {self._api_key}"}),
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            },
        )

    def __enter__(self) -> TheJobsApiClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def check_key(self) -> None:
        """Verify the key with ``GET /v1/stats``: one request, no job records."""
        if self.sample:
            page = self.search_jobs({"limit": 1})
            if not isinstance(page.get("jobs"), list) or not isinstance(page.get("sample"), dict):
                raise TheJobsApiError("The US sample is unavailable. Try again later.")
            return
        self.get_json("/v1/stats")

    def search_jobs(self, params: Mapping[str, Any]) -> dict[str, Any]:
        """One page of ``GET /v1/jobs``."""
        if self.sample:
            return self.get_json("/v1/demo/jobs", params)
        return self.get_json("/v1/jobs", params)

    def get_json(self, path: str, params: Mapping[str, Any] | None = None) -> dict[str, Any]:
        if self.sample != (path == "/v1/demo/jobs"):
            raise TheJobsApiError("The endpoint does not match the connection mode.")
        query = {name: value for name, value in (params or {}).items() if value is not None and value != ""}
        retries_left = MAX_RETRIES
        while True:
            try:
                self.requests_made += 1
                status, headers, body = self._send(path, query)
            except httpx.TimeoutException:
                if retries_left:
                    retries_left -= 1
                    self._sleep(self._backoff(retries_left))
                    continue
                raise TheJobsApiError(
                    "The Jobs API did not answer in time. Try again, or narrow the search with more filters."
                ) from None
            except httpx.HTTPError:
                if retries_left:
                    retries_left -= 1
                    self._sleep(self._backoff(retries_left))
                    continue
                raise TheJobsApiError(
                    "Could not reach api.thejobsapi.com. Check that the Dify server allows outbound HTTPS to that host."
                ) from None

            if status == 200:
                return self._decode(body)

            problem = _parse_problem(body)
            wait = _retry_wait(status, headers, problem, attempt=MAX_RETRIES - retries_left)
            if wait is not None and retries_left:
                retries_left -= 1
                self._sleep(wait)
                continue
            if self.sample:
                advice = "Start again without a cursor and check the filters." if status == 400 else "Try again later."
                raise TheJobsApiError(f"US sample request failed ({status}). {advice}", status=status)
            raise self._status_error(status, headers, problem)

    def _send(self, path: str, query: Mapping[str, Any]) -> tuple[int, httpx.Headers, bytes]:
        with self._client.stream("GET", path, params=query) as response:
            limit = MAX_RESPONSE_BYTES if response.status_code == 200 else MAX_ERROR_BODY_BYTES
            chunks: list[bytes] = []
            total = 0
            for chunk in response.iter_bytes():
                total += len(chunk)
                if total > limit:
                    if response.status_code == 200:
                        raise TheJobsApiError(
                            "The Jobs API answer was larger than this plugin accepts. Ask for fewer jobs per call."
                        )
                    break
                chunks.append(chunk)
            return response.status_code, response.headers, b"".join(chunks)

    @staticmethod
    def _backoff(retries_left: int) -> float:
        attempt = MAX_RETRIES - retries_left - 1
        return DEFAULT_BACKOFF_SECONDS[min(attempt, len(DEFAULT_BACKOFF_SECONDS) - 1)]

    @staticmethod
    def _decode(body: bytes) -> dict[str, Any]:
        try:
            parsed = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise TheJobsApiError("The Jobs API returned an answer that is not valid JSON. Try again.") from None
        if not isinstance(parsed, dict):
            raise TheJobsApiError("The Jobs API returned an answer in an unexpected shape. Try again.")
        return parsed

    def _status_error(self, status: int, headers: httpx.Headers, problem: Mapping[str, Any]) -> TheJobsApiError:
        detail = self._safe_detail(problem.get("detail"))
        if status == 400:
            reason = _sentence(detail or "a parameter is invalid")
            return TheJobsApiError(f"The Jobs API did not accept the search (400): {reason}", status=status)
        if status == 401:
            return TheJobsApiError(
                f"The Jobs API rejected this API key (401). Check that it is complete and not revoked at {KEYS_URL}.",
                status=status,
            )
        if status == 402:
            return TheJobsApiError(
                f"The Jobs API free trial has ended and no plan is active (402). Choose a plan at {PRICING_URL}.",
                status=status,
            )
        if status == 403:
            reason = _sentence(detail or "the country is not in your plan, or access is suspended")
            return TheJobsApiError(
                f"The Jobs API refused this request (403): {reason} Plans and countries are listed at {PRICING_URL}.",
                status=status,
            )
        if status == 429:
            quota = problem.get("quota_exceeded")
            if quota:
                kind = quota if quota in ("job", "request", "company") else "usage"
                return TheJobsApiError(
                    f"Your plan's {kind} allowance for this period is used up (429). It resets when the next period "
                    f"starts; you can move to a larger plan at {BILLING_URL}.",
                    status=status,
                    key_accepted=True,
                )
            seconds = _retry_after_seconds(headers)
            wait_text = f"Wait {int(seconds)} seconds and try again." if seconds else "Wait a moment and try again."
            return TheJobsApiError(
                f"The Jobs API rate limit was reached (429). {wait_text} Limits per plan: {ERRORS_URL}",
                status=status,
                key_accepted=True,
            )
        if status in TRANSIENT_STATUSES:
            hint = " Narrow the search with more filters." if status == 504 else ""
            return TheJobsApiError(
                f"The Jobs API is temporarily unavailable ({status}). Try again shortly.{hint}", status=status
            )
        return TheJobsApiError(
            f"The Jobs API returned an unexpected status ({status}). See {ERRORS_URL}", status=status
        )

    def _safe_detail(self, detail: Any) -> str:
        """The API's readable message: one line, bounded, and never the key."""
        if not isinstance(detail, str):
            return ""
        text = " ".join(detail.split()).replace(self._api_key, "[key removed]")
        if len(text) > MAX_DETAIL_LENGTH:
            text = text[: MAX_DETAIL_LENGTH - 1].rstrip() + "…"
        return text


def _sentence(text: str) -> str:
    return text if text.endswith((".", "!", "?", "…")) else text + "."


def _parse_problem(body: bytes) -> dict[str, Any]:
    """Read an RFC 7807 body; anything else is treated as no detail at all."""
    try:
        parsed = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _retry_after_seconds(headers: httpx.Headers) -> float | None:
    raw = headers.get("retry-after", "").strip()
    if not raw.isdigit():
        return None
    return float(raw)


def _retry_wait(status: int, headers: httpx.Headers, problem: Mapping[str, Any], *, attempt: int) -> float | None:
    """Seconds to wait before another attempt, or ``None`` when retrying is wrong."""
    if status == 429:
        if problem.get("quota_exceeded"):
            return None
    elif status not in TRANSIENT_STATUSES:
        return None
    asked = _retry_after_seconds(headers)
    if asked is None:
        return DEFAULT_BACKOFF_SECONDS[min(attempt, len(DEFAULT_BACKOFF_SECONDS) - 1)]
    if asked > MAX_RETRY_WAIT_SECONDS:
        return None
    return asked
