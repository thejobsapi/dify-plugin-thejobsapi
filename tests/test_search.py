"""Parameter validation, pagination, record handling and the text summary. All offline."""

from __future__ import annotations

import copy

import pytest
from conftest import Recorder, json_response, load_fixture, problem

from thejobsapi_client import TheJobsApiError, build_query, render_summary, run_search
from thejobsapi_client import search as search_module
from thejobsapi_client.search import format_salary, normalize_job


def page(jobs: list, next_cursor: object = None):
    return json_response({"jobs": jobs, "next_cursor": next_cursor})


def job(job_id: int, **overrides: object) -> dict:
    record = {
        "id": job_id,
        "title": f"Example Role {job_id}",
        "organization": "Northwind Example Health",
        "url": f"https://careers.northwind.example/jobs/{job_id}",
    }
    record.update(overrides)
    return record


def test_defaults_ask_for_ten_jobs_and_leave_the_country_to_the_plan() -> None:
    request = build_query({})
    assert (request.country, request.limit, request.cursor) == (None, 10, None)
    assert request.filters == {}


def test_region_without_a_country_is_refused_because_the_filter_name_depends_on_it() -> None:
    with pytest.raises(TheJobsApiError, match="Choose a country"):
        build_query({"region": "ON"})


def test_every_filter_is_mapped_to_the_documented_parameter() -> None:
    request = build_query(
        {
            "q": '  "software engineer" OR developer -senior ',
            "title": "engineer*",
            "country": "CA",
            "city": "Toronto, ON",
            "region": "ON, QC",
            "remote": "true",
            "employment_type": "full_time, Part-Time",
            "has_salary": "false",
            "window": "7D",
            "source": "workday, greenhouse",
            "include_description": True,
            "limit": 25,
            "cursor": "1834",
        }
    )
    assert request.filters == {
        "country": "CA",
        "q": '"software engineer" OR developer -senior',
        "title": "engineer*",
        "city": "Toronto, ON",
        "province": "ON,QC",
        "remote": "true",
        "employment_type": "FULL_TIME,PART_TIME",
        "has_salary": "false",
        "window": "7d",
        "source": "workday,greenhouse",
        "description": "text",
    }
    assert (request.limit, request.cursor) == (25, "1834")


@pytest.mark.parametrize(
    ("country", "expected_code", "region_filter"),
    [
        ("US", "US", "state"),
        ("ca", "CA", "province"),
        ("GB", "GB", "region"),
        ("UK", "GB", "region"),
        ("United Kingdom", "GB", "region"),
        ("AU", "AU", "region"),
        ("de", "DE", "region"),
        ("Germany", "DE", "region"),
    ],
)
def test_region_uses_the_filter_name_of_the_country(country: str, expected_code: str, region_filter: str) -> None:
    request = build_query({"country": country, "region": "X1"})
    assert request.country == expected_code
    assert request.filters == {"country": expected_code, region_filter: "X1"}


@pytest.mark.parametrize("country", ["FR", "India", "EU", "US,CA"])
def test_unsupported_country_is_refused_before_any_request(country: str) -> None:
    with pytest.raises(TheJobsApiError) as caught:
        build_query({"country": country})
    message = str(caught.value)
    assert "is not covered" in message
    for code in ("(US)", "(CA)", "(GB)", "(AU)", "(DE)"):
        assert code in message


@pytest.mark.parametrize("empty", [None, "", "   "])
def test_empty_values_add_no_filter(empty: object) -> None:
    names = ("q", "title", "country", "city", "region", "remote", "employment_type", "has_salary", "window", "source")
    request = build_query({**dict.fromkeys(names, empty), "cursor": empty, "limit": empty})
    assert request.filters == {}
    assert (request.limit, request.cursor) == (10, None)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(True, "true"), (False, "false"), ("true", "true"), ("False", "false"), ("yes", "true"), ("exclude", "false")],
)
def test_remote_and_salary_keep_false_as_a_real_filter(value: object, expected: str) -> None:
    request = build_query({"remote": value, "has_salary": value})
    assert request.filters["remote"] == expected
    assert request.filters["has_salary"] == expected


def test_unrecognised_remote_value_is_refused() -> None:
    with pytest.raises(TheJobsApiError, match="remote parameter must be true or false"):
        build_query({"remote": "hybrid"})


def test_include_description_off_sends_no_description_parameter() -> None:
    for value in (False, None, "", "false", 0):
        assert "description" not in build_query({"include_description": value}).filters
    assert build_query({"include_description": "true"}).filters["description"] == "text"


def test_employment_type_aliases_and_duplicates() -> None:
    request = build_query({"employment_type": "contract, CONTRACTOR, internship, per diem"})
    assert request.filters["employment_type"] == "CONTRACTOR,INTERN,PER_DIEM"


def test_unknown_employment_type_is_refused_with_the_allowed_list() -> None:
    with pytest.raises(TheJobsApiError, match="Unknown employment type 'gig'") as caught:
        build_query({"employment_type": "FULL_TIME, gig"})
    assert "PER_DIEM" in str(caught.value)


def test_unknown_window_is_refused_with_the_allowed_list() -> None:
    with pytest.raises(TheJobsApiError, match="1h, 24h, 7d, 30d, 6m"):
        build_query({"window": "2w"})


@pytest.mark.parametrize(("value", "expected"), [(1, 1), ("7", 7), (10.0, 10), (100, 100), (101, 100), (1000, 100)])
def test_limit_is_bounded_at_one_hundred(value: object, expected: int) -> None:
    assert build_query({"limit": value}).limit == expected


@pytest.mark.parametrize("value", [0, -3, 2.5, "ten", True, float("nan"), [5]])
def test_bad_limit_is_refused(value: object) -> None:
    with pytest.raises(TheJobsApiError, match="whole number from 1 to 100"):
        build_query({"limit": value})


def test_overlong_text_is_refused_with_the_documented_bound() -> None:
    with pytest.raises(TheJobsApiError, match="q parameter is longer than 500"):
        build_query({"q": "x" * 501})
    with pytest.raises(TheJobsApiError, match="title parameter is longer than 2,000"):
        build_query({"title": "x" * 2001})
    assert build_query({"q": "x" * 500, "title": "y" * 2000})


def test_one_full_page_is_one_request() -> None:
    recorder = Recorder(page([job(1), job(2)], "55"))
    with recorder.client() as client:
        result = run_search(client, build_query({"country": "CA", "q": "nurse", "limit": 2}))
    assert recorder.queries == [{"country": "CA", "q": "nurse", "limit": "2"}]
    assert [item["id"] for item in result["jobs"]] == [1, 2]
    assert result == {**result, "count": 2, "next_cursor": "55", "country": "CA", "pages_fetched": 1}


def test_short_and_empty_pages_do_not_end_the_search_while_a_cursor_is_set() -> None:
    recorder = Recorder(page([job(1)], "a"), page([], "b"), page([job(2), job(3)], None))
    with recorder.client() as client:
        result = run_search(client, build_query({"limit": 5}))
    assert [item["id"] for item in result["jobs"]] == [1, 2, 3]
    assert result["next_cursor"] is None
    assert result["pages_fetched"] == 3
    # Each page asks only for the jobs still missing, and passes the cursor back.
    assert [(query["limit"], query.get("cursor")) for query in recorder.queries] == [
        ("5", None),
        ("4", "a"),
        ("4", "b"),
    ]


def test_search_stops_at_the_page_bound_and_hands_back_the_cursor() -> None:
    recorder = Recorder(lambda request: page([], "again-" + str(len(recorder.requests))))
    with recorder.client() as client:
        result = run_search(client, build_query({"limit": 5}))
    assert len(recorder.requests) == search_module.MAX_PAGES_PER_CALL == 3
    assert result["jobs"] == []
    assert result["next_cursor"] == "again-3"
    assert result["country"] is None
    assert "read so far, and the search is not finished" in render_summary(result)
    assert 'cursor "again-3"' in render_summary(result)


def test_null_cursor_ends_the_search_even_with_no_jobs() -> None:
    recorder = Recorder(page([], None))
    with recorder.client() as client:
        result = run_search(client, build_query({"country": "DE"}))
    assert (result["count"], result["next_cursor"], result["pages_fetched"]) == (0, None, 1)
    summary = render_summary(result)
    assert "No jobs match these filters in DE" in summary
    assert "https://thejobsapi.com/docs/jobs" in summary


def test_numeric_cursor_is_passed_back_as_text() -> None:
    recorder = Recorder(page([], 1834), page([job(1)], None))
    with recorder.client() as client:
        run_search(client, build_query({}))
    assert recorder.queries[1]["cursor"] == "1834"


def test_cursor_that_does_not_advance_ends_the_search() -> None:
    recorder = Recorder(page([], "same"), page([], "same"))
    with recorder.client() as client:
        result = run_search(client, build_query({}))
    assert len(recorder.requests) == 2
    assert result["next_cursor"] is None


def test_more_jobs_than_asked_for_never_exceed_the_limit() -> None:
    recorder = Recorder(page([job(index) for index in range(1, 8)], "next"))
    with recorder.client() as client:
        result = run_search(client, build_query({"limit": 3}))
    assert [item["id"] for item in result["jobs"]] == [1, 2, 3]


def test_error_on_a_later_page_is_raised_not_swallowed() -> None:
    recorder = Recorder(page([job(1)], "a"), problem(429, "Allowance used up", quota_exceeded="job"))
    with recorder.client() as client, pytest.raises(TheJobsApiError, match="job allowance"):
        run_search(client, build_query({"limit": 5}))


@pytest.mark.parametrize("payload", [{}, {"jobs": None}, {"jobs": {"id": 1}}, {"jobs": "none"}])
def test_answer_without_a_job_list_is_an_error_not_an_empty_result(payload: dict) -> None:
    recorder = Recorder(json_response(payload))
    with recorder.client() as client, pytest.raises(TheJobsApiError, match="without a list of jobs"):
        run_search(client, build_query({}))


def test_duplicates_across_pages_are_removed_and_counted() -> None:
    recorder = Recorder(page([job(1), job(2)], "a"), page([job(2), job(3), job(3)], None))
    with recorder.client() as client:
        result = run_search(client, build_query({"limit": 10}))
    assert [item["id"] for item in result["jobs"]] == [1, 2, 3]
    assert result["duplicates_removed"] == 2


def test_one_malformed_record_does_not_lose_the_page() -> None:
    bad_records = [
        None,
        "a string",
        42,
        ["list"],
        {},
        job(10, title=None),
        job(11, title="   "),
        job(12, url=None),
        job(13, url="javascript:alert(1)"),
        job(14, url="ftp://files.example/job"),
        job(15, url="https://bad url.example/with space"),
    ]
    recorder = Recorder(page([job(1), *bad_records, job(2)], None))
    with recorder.client() as client:
        result = run_search(client, build_query({"limit": 50}))
    assert [item["id"] for item in result["jobs"]] == [1, 2]
    assert result["skipped_records"] == len(bad_records)


def test_jobs_without_an_id_are_kept_and_not_treated_as_duplicates() -> None:
    recorder = Recorder(page([job(1, id=None), job(2, id=None), job(3, id=True)], None))
    with recorder.client() as client:
        result = run_search(client, build_query({}))
    assert result["count"] == 3
    assert [item["id"] for item in result["jobs"]] == [None, None, None]


def test_fixture_job_is_passed_on_in_the_documented_shape() -> None:
    first = normalize_job(load_fixture("jobs_page.json")["jobs"][0])
    assert first == {
        "id": 9000001,
        "title": "Enterprise Account Executive, West",
        "organization": "Northwind Example Health",
        "url": "https://careers.northwind.example/jobs/40528552",
        "apply_url": None,
        "locations": [
            {"label": "Vancouver, BC", "city": "Vancouver", "region": "BC", "country": "CA"},
            {"label": "Calgary, AB", "city": "Calgary", "region": "AB", "country": "CA"},
        ],
        "remote": True,
        "work_arrangement": "remote",
        "employment_types": ["FULL_TIME"],
        "salary": {"min": 102960, "max": 120120, "currency": "CAD", "period": "YEAR"},
        "posted_at": "2026-09-28T17:18:27.000Z",
        "first_seen_at": "2026-10-09T04:34:47.000Z",
        "updated_at": "2026-10-09T04:34:47.000Z",
        "source": "rippling",
        "source_type": "ats",
        "status": "active",
    }


def test_wrongly_typed_optional_fields_become_empty_instead_of_failing() -> None:
    record = job(
        1,
        organization=123,
        apply_url="javascript:void(0)",
        locations="Toronto",
        remote="yes",
        employment_types="FULL_TIME",
        salary="100k",
        posted_at=20261223,
    )
    normalized = normalize_job(record)
    assert normalized is not None
    assert normalized["organization"] is None
    assert normalized["apply_url"] is None
    assert normalized["locations"] == []
    assert normalized["remote"] is None
    assert normalized["employment_types"] == []
    assert normalized["salary"] is None
    assert normalized["posted_at"] is None


def test_location_region_comes_from_state_province_or_region() -> None:
    record = job(
        1,
        locations=[
            {"label": "Austin, TX", "city": "Austin", "state": "TX", "country": "US"},
            {"city": "Leeds", "region": "ENG", "country": "GB"},
            {"country": "DE"},
            {},
            "Berlin",
        ],
    )
    assert normalize_job(record)["locations"] == [
        {"label": "Austin, TX", "city": "Austin", "region": "TX", "country": "US"},
        {"label": "Leeds, ENG", "city": "Leeds", "region": "ENG", "country": "GB"},
        {"label": None, "city": None, "region": None, "country": "DE"},
    ]


def test_description_is_included_only_when_present_and_cut_when_long() -> None:
    assert "description_text" not in normalize_job(job(1))
    short = normalize_job(job(1, description_text="  Short text.  "))
    assert short["description_text"] == "Short text."
    assert "description_truncated" not in short
    long = normalize_job(job(1, description_text="word " * 5000))
    assert len(long["description_text"]) <= search_module.MAX_DESCRIPTION_CHARS + 1
    assert long["description_text"].endswith("…")
    assert long["description_truncated"] is True


@pytest.mark.parametrize(
    ("salary", "expected"),
    [
        ({"min": 102960, "max": 120120, "currency": "CAD", "period": "YEAR"}, "CAD 102,960 to 120,120 per year"),
        ({"min": 21.5, "max": 21.5, "currency": "CAD", "period": "HOUR"}, "CAD 21.50 per hour"),
        ({"min": 4000, "max": None, "currency": "EUR", "period": "MONTH"}, "EUR from 4,000 per month"),
        ({"min": None, "max": 650, "currency": "GBP", "period": "DAY"}, "GBP up to 650 per day"),
        ({"min": 30, "max": 35, "currency": None, "period": None}, "30 to 35"),
    ],
)
def test_salary_is_shown_as_stated_in_its_own_currency_and_period(salary: dict, expected: str) -> None:
    normalized = normalize_job(job(1, salary=salary))["salary"]
    assert format_salary(normalized) == expected


def test_weekly_pay_with_a_zero_floor_is_an_upper_bound() -> None:
    pay = {"min": 0, "max": 1250, "currency": "USD", "period": "WEEK"}
    salary = normalize_job(job(1, salary=pay))["salary"]
    assert salary == {**pay, "min": None}
    assert format_salary(salary) == "USD up to 1,250 per week"


def test_salary_values_are_never_converted_or_annualised() -> None:
    hourly = {"min": 21.5, "max": 24, "currency": "AUD", "period": "HOUR", "source": "employer"}
    assert normalize_job(job(1, salary=copy.deepcopy(hourly)))["salary"] == {
        "min": 21.5,
        "max": 24,
        "currency": "AUD",
        "period": "HOUR",
    }


@pytest.mark.parametrize(
    "salary",
    [None, {}, {"min": None, "max": None, "currency": "USD", "period": "YEAR"}, {"min": "50k", "max": True}, []],
)
def test_salary_without_a_stated_amount_is_null(salary: object) -> None:
    assert normalize_job(job(1, salary=salary))["salary"] is None


def test_unknown_salary_period_is_dropped_rather_than_guessed() -> None:
    normalized = normalize_job(job(1, salary={"min": 10, "max": 20, "currency": "USD", "period": "FORTNIGHT"}))
    assert normalized["salary"]["period"] is None
    assert format_salary(normalized["salary"]) == "USD 10 to 20"


def test_summary_lists_each_job_with_a_link_to_the_original_posting() -> None:
    recorder = Recorder(json_response(load_fixture("jobs_page.json")))
    with recorder.client() as client:
        result = run_search(client, build_query({"country": "CA", "limit": 3}))
    assert render_summary(result).splitlines() == [
        "Found 3 jobs in CA, newest first.",
        "1. [Enterprise Account Executive, West](https://careers.northwind.example/jobs/40528552)"
        " | Northwind Example Health | Vancouver, BC (+1 more) | Remote | CAD 102,960 to 120,120 per year",
        "2. [Warehouse Associate (Nights)](https://jobs.contoso.example/postings/abc%281%29)"
        " | Contoso Example Logistics | Mississauga, ON | CAD 21.50 per hour",
        "3. [Staff Data Engineer](https://fabrikam.example/careers/staff-data-engineer)"
        " | Fabrikam Example Analytics | Remote",
        'More jobs may match: call the tool again with cursor "1834".',
    ]
