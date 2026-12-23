"""The HTTP client: headers, errors, retries and limits. All offline."""

from __future__ import annotations

import httpx
import pytest
from conftest import FAKE_KEY, Recorder, json_response, problem

from thejobsapi_client import TheJobsApiError, clean_api_key
from thejobsapi_client import client as client_module

OK = {"jobs": [], "next_cursor": None}


@pytest.mark.parametrize("raw", [None, "", "   ", 42, ["tja_live_x"]])
def test_missing_key_is_refused_before_any_request(raw: object) -> None:
    with pytest.raises(TheJobsApiError, match="key is missing") as caught:
        clean_api_key(raw)
    assert "https://thejobsapi.com/dashboard/keys" in str(caught.value)
    assert "https://thejobsapi.com/sign-up" in str(caught.value)


def test_pasted_key_is_trimmed() -> None:
    assert clean_api_key(f"  {FAKE_KEY}\n") == FAKE_KEY


@pytest.mark.parametrize("raw", [f"Bearer {FAKE_KEY}", f"bearer{FAKE_KEY}"])
def test_bearer_prefix_is_refused(raw: str) -> None:
    with pytest.raises(TheJobsApiError, match="without the word Bearer"):
        clean_api_key(raw)


@pytest.mark.parametrize("raw", ["tja live key", "tja_live_\r\nX-Injected: 1", "tja_live_é", "k" * 513])
def test_key_that_cannot_be_a_header_token_is_refused(raw: str) -> None:
    with pytest.raises(TheJobsApiError) as caught:
        clean_api_key(raw)
    assert raw not in str(caught.value)


def test_request_goes_to_the_fixed_origin_with_the_key_only_in_the_header() -> None:
    recorder = Recorder(json_response(OK))
    with recorder.client() as client:
        assert client.search_jobs({"country": "CA", "q": "nurse", "limit": 5, "cursor": None, "city": ""}) == OK

    (request,) = recorder.requests
    assert request.method == "GET"
    assert (request.url.scheme, request.url.host, request.url.path) == ("https", "api.thejobsapi.com", "/v1/jobs")
    assert request.headers["authorization"] == f"Bearer {FAKE_KEY}"
    assert request.headers["accept"] == "application/json"
    assert request.headers["user-agent"].startswith("thejobsapi-dify-plugin/")
    assert FAKE_KEY not in str(request.url)
    # None and empty values are left out rather than sent as empty filters.
    assert dict(request.url.params) == {"country": "CA", "q": "nurse", "limit": "5"}


def test_check_key_uses_the_stats_endpoint_which_returns_no_jobs() -> None:
    recorder = Recorder(json_response({"generated_at": "2026-12-23T00:00:00Z"}))
    with recorder.client() as client:
        client.check_key()
    assert recorder.requests[0].url.path == "/v1/stats"
    assert dict(recorder.requests[0].url.params) == {}


def test_redirects_are_not_followed() -> None:
    recorder = Recorder(httpx.Response(302, headers={"location": "https://elsewhere.example/v1/jobs"}))
    with recorder.client() as client, pytest.raises(TheJobsApiError, match=r"unexpected status \(302\)"):
        client.search_jobs({})
    assert len(recorder.requests) == 1


@pytest.mark.parametrize(
    ("status", "detail", "expected", "link"),
    [
        (400, 'Unknown region in "Austin, XX".', 'Unknown region in "Austin, XX".', None),
        (401, "Invalid API key", "rejected this API key (401)", "https://thejobsapi.com/dashboard/keys"),
        (402, "Trial ended", "free trial has ended", "https://thejobsapi.com/pricing"),
        (403, "Your plan does not include US jobs", "does not include US jobs.", "https://thejobsapi.com/pricing"),
        (404, "Not found", "unexpected status (404)", "https://thejobsapi.com/docs/errors"),
    ],
)
def test_client_errors_are_explained_and_not_retried(status: int, detail: str, expected: str, link: str | None) -> None:
    recorder = Recorder(problem(status, detail))
    with recorder.client() as client, pytest.raises(TheJobsApiError) as caught:
        client.search_jobs({})
    assert caught.value.status == status
    assert caught.value.key_accepted is False
    assert expected in str(caught.value)
    if link:
        assert link in str(caught.value)
    assert len(recorder.requests) == 1
    assert recorder.sleeps == []


def test_error_without_a_problem_body_still_gives_a_clear_message() -> None:
    recorder = Recorder(httpx.Response(400, content=b"<html>bad gateway page</html>"))
    with recorder.client() as client, pytest.raises(TheJobsApiError) as caught:
        client.search_jobs({})
    assert "a parameter is invalid" in str(caught.value)
    assert "<html>" not in str(caught.value)


def test_the_key_never_appears_in_an_error_even_if_the_api_echoes_it() -> None:
    recorder = Recorder(problem(400, f"Bad value for header Bearer {FAKE_KEY}\n\n in request"))
    with recorder.client() as client, pytest.raises(TheJobsApiError) as caught:
        client.search_jobs({})
    assert FAKE_KEY not in str(caught.value)
    assert "[key removed]" in str(caught.value)
    assert "\n" not in str(caught.value)


def test_long_api_detail_is_bounded() -> None:
    recorder = Recorder(problem(400, "x" * 5000))
    with recorder.client() as client, pytest.raises(TheJobsApiError) as caught:
        client.search_jobs({})
    assert len(str(caught.value)) < 400


def test_rate_limit_waits_for_retry_after_then_succeeds() -> None:
    recorder = Recorder(problem(429, "Too many requests", headers={"retry-after": "3"}), json_response(OK))
    with recorder.client() as client:
        assert client.search_jobs({}) == OK
    assert recorder.sleeps == [3.0]
    assert len(recorder.requests) == 2


def test_rate_limit_with_a_long_wait_is_reported_instead_of_blocking_the_workflow() -> None:
    recorder = Recorder(problem(429, "Too many requests", headers={"retry-after": "45"}))
    with recorder.client() as client, pytest.raises(TheJobsApiError, match="Wait 45 seconds") as caught:
        client.search_jobs({})
    assert caught.value.key_accepted is True
    assert recorder.sleeps == []
    assert len(recorder.requests) == 1


def test_rate_limit_that_persists_stops_after_two_retries() -> None:
    recorder = Recorder(*(problem(429, "Too many requests", headers={"retry-after": "1"}) for _ in range(3)))
    with recorder.client() as client, pytest.raises(TheJobsApiError, match="rate limit was reached"):
        client.search_jobs({})
    assert len(recorder.requests) == 1 + client_module.MAX_RETRIES
    assert recorder.sleeps == [1.0, 1.0]


@pytest.mark.parametrize(("quota", "word"), [("job", "job"), ("request", "request"), ("something-new", "usage")])
def test_used_up_allowance_is_never_retried(quota: str, word: str) -> None:
    recorder = Recorder(problem(429, "Allowance used up", headers={"retry-after": "1"}, quota_exceeded=quota))
    with recorder.client() as client, pytest.raises(TheJobsApiError) as caught:
        client.search_jobs({})
    assert f"{word} allowance for this period is used up" in str(caught.value)
    assert "https://thejobsapi.com/dashboard/billing" in str(caught.value)
    assert caught.value.key_accepted is True
    assert len(recorder.requests) == 1
    assert recorder.sleeps == []


@pytest.mark.parametrize("status", [502, 503, 504])
def test_transient_error_is_retried_with_backoff(status: int) -> None:
    recorder = Recorder(problem(status), problem(status), json_response(OK))
    with recorder.client() as client:
        assert client.search_jobs({}) == OK
    assert recorder.sleeps == [1.0, 2.0]
    assert client.requests_made == 3


def test_transient_error_that_persists_is_reported() -> None:
    recorder = Recorder(problem(504), problem(504), problem(504))
    with recorder.client() as client, pytest.raises(TheJobsApiError) as caught:
        client.search_jobs({})
    assert caught.value.status == 504
    assert "temporarily unavailable (504)" in str(caught.value)
    assert "Narrow the search" in str(caught.value)
    assert len(recorder.requests) == 3


def test_timeout_is_retried_then_reported() -> None:
    recorder = Recorder(*(httpx.ReadTimeout("slow") for _ in range(3)))
    with recorder.client() as client, pytest.raises(TheJobsApiError, match="did not answer in time"):
        client.search_jobs({})
    assert len(recorder.requests) == 3
    assert recorder.sleeps == [1.0, 2.0]


def test_network_failure_is_reported_without_internal_details() -> None:
    recorder = Recorder(*(httpx.ConnectError("[Errno 8] nodename nor servname provided") for _ in range(3)))
    with recorder.client() as client, pytest.raises(TheJobsApiError) as caught:
        client.search_jobs({})
    assert "Could not reach api.thejobsapi.com" in str(caught.value)
    assert "Errno" not in str(caught.value)
    assert caught.value.__cause__ is None


@pytest.mark.parametrize("body", [b"not json", b"\xff\xfe", b"[1, 2]", b'"text"', b"null"])
def test_answer_that_is_not_a_json_object_is_refused(body: bytes) -> None:
    recorder = Recorder(httpx.Response(200, content=body))
    with recorder.client() as client, pytest.raises(TheJobsApiError, match=r"not valid JSON|unexpected shape"):
        client.search_jobs({})
    assert len(recorder.requests) == 1


def test_oversized_answer_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client_module, "MAX_RESPONSE_BYTES", 1000)
    recorder = Recorder(json_response({"jobs": [{"title": "x" * 2000}]}))
    with recorder.client() as client, pytest.raises(TheJobsApiError, match="larger than this plugin accepts"):
        client.search_jobs({})


def test_oversized_error_body_is_cut_not_read_in_full(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client_module, "MAX_ERROR_BODY_BYTES", 100)
    recorder = Recorder(httpx.Response(401, content=b"x" * 100_000))
    with recorder.client() as client, pytest.raises(TheJobsApiError, match="rejected this API key"):
        client.search_jobs({})
