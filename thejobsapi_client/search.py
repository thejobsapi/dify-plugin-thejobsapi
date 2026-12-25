"""Turn tool parameters into a ``GET /v1/jobs`` search and its answer into tool output."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from thejobsapi_client.client import TheJobsApiClient, TheJobsApiError

DOCS_URL = "https://thejobsapi.com/docs/jobs"

# The place filter has a different name per country.
REGION_FILTER_BY_COUNTRY = {
    "US": "state",
    "CA": "province",
    "GB": "region",
    "AU": "region",
    "DE": "region",
}
COUNTRY_ALIASES = {
    "UK": "GB",
    "USA": "US",
    "UNITED STATES": "US",
    "CANADA": "CA",
    "UNITED KINGDOM": "GB",
    "GREAT BRITAIN": "GB",
    "AUSTRALIA": "AU",
    "GERMANY": "DE",
    "DEUTSCHLAND": "DE",
}
COVERAGE_TEXT = (
    "The Jobs API covers the United States (US), Canada (CA), the United Kingdom (GB), Australia (AU) and Germany (DE)"
)

EMPLOYMENT_TYPES = ("FULL_TIME", "PART_TIME", "CONTRACTOR", "TEMPORARY", "INTERN", "VOLUNTEER", "PER_DIEM")
EMPLOYMENT_TYPE_ALIASES = {"CONTRACT": "CONTRACTOR", "INTERNSHIP": "INTERN", "TEMP": "TEMPORARY"}
WINDOWS = ("1h", "24h", "7d", "30d", "6m")
SALARY_PERIODS = ("HOUR", "DAY", "WEEK", "MONTH", "YEAR")

DEFAULT_LIMIT = 10
# Every job returned counts against the user's plan.
MAX_LIMIT = 100
# A page can be short or empty while next_cursor is still set.
MAX_PAGES_PER_CALL = 3
MAX_SOURCES = 100
MAX_DESCRIPTION_CHARS = 6000

_TRUE_WORDS = frozenset({"true", "yes", "1", "only"})
_FALSE_WORDS = frozenset({"false", "no", "0", "exclude"})
_ANY_WORDS = frozenset({"any", "all", "either", "none", "null"})


@dataclass(frozen=True)
class SearchRequest:
    """A validated search: the query parameters, without ``limit`` and ``cursor``."""

    country: str | None
    limit: int
    cursor: str | None = None
    filters: dict[str, str] = field(default_factory=dict)
    sample_city: str | None = None
    include_sample_description: bool = False


def _text(value: Any, name: str, max_length: int) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return None
    if len(cleaned) > max_length:
        raise TheJobsApiError(f"The {name} parameter is longer than {max_length:,} characters.")
    return cleaned


def _list(value: Any, name: str, max_length: int = 500) -> list[str]:
    cleaned = _text(value, name, max_length)
    if cleaned is None:
        return []
    return [part.strip() for part in cleaned.split(",") if part.strip()]


def _tristate(value: Any, name: str) -> str | None:
    """``"true"``, ``"false"`` or ``None`` (no filter). ``false`` is a real filter in the API."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    word = str(value).strip().lower()
    if not word or word in _ANY_WORDS:
        return None
    if word in _TRUE_WORDS:
        return "true"
    if word in _FALSE_WORDS:
        return "false"
    raise TheJobsApiError(f"The {name} parameter must be true or false, or left empty for no filter.")


def _flag(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return value is not None and str(value).strip().lower() in _TRUE_WORDS


def _country(value: Any) -> str | None:
    cleaned = _text(value, "country", 60)
    if cleaned is None:
        return None
    code = cleaned.upper()
    code = COUNTRY_ALIASES.get(code, code)
    if code not in REGION_FILTER_BY_COUNTRY:
        raise TheJobsApiError(f"{COVERAGE_TEXT}. {cleaned!r} is not covered; search one of those five countries.")
    return code


def _employment_types(value: Any) -> str | None:
    wanted: list[str] = []
    for part in _list(value, "employment_type"):
        code = part.upper().replace("-", "_").replace(" ", "_")
        code = EMPLOYMENT_TYPE_ALIASES.get(code, code)
        if code not in EMPLOYMENT_TYPES:
            raise TheJobsApiError(
                f"Unknown employment type {part!r}. Use one or more of: {', '.join(EMPLOYMENT_TYPES)}."
            )
        if code not in wanted:
            wanted.append(code)
    return ",".join(wanted) or None


def _window(value: Any) -> str | None:
    cleaned = _text(value, "window", 20)
    if cleaned is None:
        return None
    window = cleaned.lower()
    if window not in WINDOWS:
        raise TheJobsApiError(f"Unknown window {cleaned!r}. Use one of: {', '.join(WINDOWS)}.")
    return window


def _limit(value: Any) -> int:
    if value is None or (isinstance(value, str) and not value.strip()):
        return DEFAULT_LIMIT
    message = f"The limit parameter must be a whole number from 1 to {MAX_LIMIT}."
    if isinstance(value, bool):
        raise TheJobsApiError(message)
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise TheJobsApiError(message) from None
    if number != number or number != int(number) or number < 1:  # NaN, fraction, zero or negative
        raise TheJobsApiError(message)
    return min(int(number), MAX_LIMIT)


def build_query(tool_parameters: Mapping[str, Any], *, sample: bool = False) -> SearchRequest:
    """Validate the tool parameters before any request is made."""
    country = _country(tool_parameters.get("country"))
    if sample:
        if country not in (None, "US"):
            raise TheJobsApiError("The free sample covers US jobs only.")
        country = "US"
    filters: dict[str, str] = {"country": country} if country else {}

    for name, max_length in (("q", 500), ("title", 2000), ("city", 200)):
        value = _text(tool_parameters.get(name), name, max_length)
        if value is not None:
            filters[name] = value

    regions = _list(tool_parameters.get("region"), "region")
    if regions:
        if country is None:
            raise TheJobsApiError("Choose a country (US, CA, GB, AU or DE) to filter by state, province or region.")
        filters[REGION_FILTER_BY_COUNTRY[country]] = ",".join(regions)

    employment_types = _employment_types(tool_parameters.get("employment_type"))
    if employment_types:
        filters["employment_type"] = employment_types

    sources = _list(tool_parameters.get("source"), "source", 2000)
    if len(sources) > MAX_SOURCES:
        raise TheJobsApiError(f"The source parameter accepts at most {MAX_SOURCES} source systems.")
    if sources:
        filters["source"] = ",".join(sources)

    for name in ("remote", "has_salary"):
        value = _tristate(tool_parameters.get(name), name)
        if value is not None:
            filters[name] = value

    window = _window(tool_parameters.get("window"))
    if window:
        filters["window"] = window

    if _flag(tool_parameters.get("include_description")):
        filters["description"] = "text"

    if sample:
        if any(name in filters for name in ("employment_type", "has_salary", "window", "source")):
            raise TheJobsApiError(
                "Use title, city, US state and remote filters for the sample. Other filters need an account."
            )
        if "q" in filters and "title" in filters:
            raise TheJobsApiError("Use either title or keywords for a literal sample title search.")
        title = _text(filters.get("title") or filters.get("q"), "title", 100)
        filters.pop("q", None)
        if title:
            filters["title"] = title
        filters.pop("country")
        city = filters.pop("city", None)
        if city and "," in city:
            city, state = (part.strip() for part in city.split(",", 1))
            if not city or not state or filters.get("state", state).upper() != state.upper():
                raise TheJobsApiError("Use a city with one matching state code, for example Austin, TX.")
            filters["state"] = state
        if "state" in filters:
            state = filters["state"].upper()
            if len(state) != 2 or not state.isascii() or not state.isalpha():
                raise TheJobsApiError("Use one two-letter US state code in sample mode.")
            filters["state"] = state
        include_description = filters.pop("description", None) == "text"

    return SearchRequest(
        sample_city=city if sample else None,
        include_sample_description=sample and include_description,
        country=country,
        limit=_limit(tool_parameters.get("limit")),
        cursor=_text(tool_parameters.get("cursor"), "cursor", 500),
        filters=filters,
    )


def _string(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _web_url(value: Any) -> str | None:
    """Only http(s) links are passed on: the output is rendered and followed."""
    url = _string(value)
    if url and url.lower().startswith(("https://", "http://")) and not any(char.isspace() for char in url):
        return url
    return None


def _number(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != value or value in (float("inf"), float("-inf")):
        return None
    return value


def _salary(value: Any) -> dict[str, Any] | None:
    """The employer's stated pay, unchanged: never converted or annualised."""
    if not isinstance(value, Mapping):
        return None
    minimum, maximum = _number(value.get("min")), _number(value.get("max"))
    if minimum == 0 and maximum is not None and maximum > 0:
        minimum = None
    if minimum is None and maximum is None:
        return None
    period = _string(value.get("period"))
    period = period.upper() if period else None
    return {
        "min": minimum,
        "max": maximum,
        "currency": _string(value.get("currency")),
        "period": period if period in SALARY_PERIODS else None,
    }


def _locations(value: Any) -> list[dict[str, Any]]:
    locations: list[dict[str, Any]] = []
    if not isinstance(value, list):
        return locations
    for item in value:
        if not isinstance(item, Mapping):
            continue
        city = _string(item.get("city"))
        region = _string(item.get("state")) or _string(item.get("province")) or _string(item.get("region"))
        label = _string(item.get("label")) or ", ".join(part for part in (city, region) if part) or None
        country = _string(item.get("country"))
        if label or country:
            locations.append({"label": label, "city": city, "region": region, "country": country})
    return locations


def normalize_job(record: Any) -> dict[str, Any] | None:
    """One job in a fixed shape, or ``None`` when the record cannot be used."""
    if not isinstance(record, Mapping):
        return None
    title, url = _string(record.get("title")), _web_url(record.get("url"))
    if title is None or url is None:
        return None
    job_id = record.get("id")
    if isinstance(job_id, bool) or not isinstance(job_id, (int, str)) or job_id == "":
        job_id = None

    remote = record.get("remote")
    types = record.get("employment_types")
    job: dict[str, Any] = {
        "id": job_id,
        "title": title,
        "organization": _string(record.get("organization")),
        "url": url,
        "apply_url": _web_url(record.get("apply_url")),
        "locations": _locations(record.get("locations")),
        "remote": remote if isinstance(remote, bool) else None,
        "work_arrangement": _string(record.get("work_arrangement")),
        "employment_types": [item for item in types if isinstance(item, str)] if isinstance(types, list) else [],
        "salary": _salary(record.get("salary")),
        "posted_at": _string(record.get("posted_at")),
        "first_seen_at": _string(record.get("first_seen_at")),
        "updated_at": _string(record.get("updated_at")),
        "source": _string(record.get("source")),
        "source_type": _string(record.get("source_type")),
        "status": _string(record.get("status")),
    }
    description = record.get("description_text")
    if isinstance(description, str) and description.strip():
        description = description.strip()
        if len(description) > MAX_DESCRIPTION_CHARS:
            job["description_text"] = description[:MAX_DESCRIPTION_CHARS].rstrip() + "…"
            job["description_truncated"] = True
        else:
            job["description_text"] = description
    return job


def _next_cursor(value: Any) -> str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    return _string(value)


def run_search(client: TheJobsApiClient, request: SearchRequest) -> dict[str, Any]:
    """Collect up to ``request.limit`` jobs, following the cursor within a fixed bound."""
    jobs: list[dict[str, Any]] = []
    seen_ids: set[int | str] = set()
    skipped = duplicates = pages = 0
    cursor = request.cursor
    sample_size = None

    while True:
        params: dict[str, Any] = {**request.filters, "limit": request.limit - len(jobs)}
        if cursor:
            params["cursor"] = cursor
        page = client.search_jobs(params)
        pages += 1
        if client.sample:
            sample = page.get("sample")
            if not isinstance(sample, dict) or type(sample.get("size")) is not int:
                raise TheJobsApiError("The US sample did not include a size.")
            sample_size = sample["size"]

        records = page.get("jobs")
        if not isinstance(records, list):
            raise TheJobsApiError("The Jobs API returned an answer without a list of jobs. Try again.")
        for record in records:
            job = normalize_job(record)
            if job is None:
                skipped += 1
                continue
            if client.sample:
                if request.sample_city and not any(
                    (place.get("city") or "").casefold() == request.sample_city.casefold()
                    and ("state" not in params or place.get("region") == params["state"])
                    for place in job["locations"]
                ):
                    continue
                if not request.include_sample_description:
                    job.pop("description_text", None)
                    job.pop("description_truncated", None)
            job_id = job["id"]
            if job_id is not None:
                if job_id in seen_ids:
                    duplicates += 1
                    continue
                seen_ids.add(job_id)
            if len(jobs) < request.limit:
                jobs.append(job)

        previous, cursor = cursor, _next_cursor(page.get("next_cursor"))
        if cursor is None or len(jobs) >= request.limit or pages >= MAX_PAGES_PER_CALL:
            break
        if cursor == previous:  # a cursor that does not advance would only repeat the page
            cursor = None
            break

    return {
        **({"sample": {"country": "US", "size": sample_size}} if sample_size is not None else {}),
        "jobs": jobs,
        "count": len(jobs),
        "next_cursor": cursor,
        "country": request.country,
        "pages_fetched": pages,
        "skipped_records": skipped,
        "duplicates_removed": duplicates,
    }


def _amount(value: int | float) -> str:
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"


def format_salary(salary: Mapping[str, Any] | None) -> str | None:
    """For example ``CAD 102,960 to 120,120 per year``, exactly as the employer stated it."""
    if not salary:
        return None
    minimum, maximum = salary.get("min"), salary.get("max")
    if minimum is not None and maximum is not None and minimum != maximum:
        amount = f"{_amount(minimum)} to {_amount(maximum)}"
    elif minimum is not None and maximum is None:
        amount = f"from {_amount(minimum)}"
    elif maximum is not None and minimum is None:
        amount = f"up to {_amount(maximum)}"
    else:
        amount = _amount(minimum)
    parts = [salary.get("currency"), amount]
    if salary.get("period"):
        parts.append(f"per {salary['period'].lower()}")
    return " ".join(part for part in parts if part)


def _inline(text: str) -> str:
    """Keep job text on one line and out of the Markdown link syntax."""
    return " ".join(text.split()).replace("[", "(").replace("]", ")")


def _link_target(url: str) -> str:
    return url.replace("(", "%28").replace(")", "%29")


def _job_line(index: int, job: Mapping[str, Any]) -> str:
    parts = [f"{index}. [{_inline(job['title'])}]({_link_target(job['url'])})"]
    if job.get("organization"):
        parts.append(_inline(job["organization"]))
    labels = [location["label"] for location in job.get("locations", []) if location.get("label")]
    if labels:
        more = f" (+{len(labels) - 1} more)" if len(labels) > 1 else ""
        parts.append(_inline(labels[0]) + more)
    if job.get("remote"):
        parts.append("Remote")
    salary = format_salary(job.get("salary"))
    if salary:
        parts.append(salary)
    return " | ".join(parts)


def render_summary(result: Mapping[str, Any]) -> str:
    """A short Markdown list for agents and chat; the JSON message has every field."""
    jobs, cursor = result["jobs"], result["next_cursor"]
    where = f" in {result['country']}" if result.get("country") else ""
    if result.get("sample"):
        where = f" in the shared sample of {result['sample']['size']} US jobs"
        if not jobs and not cursor:
            return f"No matches{where}. Try a broader title or clear filters."
    if not jobs:
        if cursor:
            return (
                f"No matching jobs among the newest jobs read so far{where}, and the search is not finished. "
                f'Call the tool again with cursor "{cursor}" to keep looking.'
            )
        return f"No jobs match these filters{where}. Try fewer filters or a longer window. Search syntax: {DOCS_URL}"
    noun = "job" if len(jobs) == 1 else "jobs"
    lines = [f"Found {len(jobs)} {noun}{where}, newest first."]
    lines.extend(_job_line(index, job) for index, job in enumerate(jobs, 1))
    if cursor:
        lines.append(f'More jobs may match: call the tool again with cursor "{cursor}".')
    return "\n".join(lines)
