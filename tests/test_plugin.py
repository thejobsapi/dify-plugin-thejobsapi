"""The plugin as Dify loads it: YAML definitions, provider and tool classes. All offline."""

from __future__ import annotations

import re
from pathlib import Path

import httpx
import pytest
import yaml
from conftest import FAKE_KEY, Recorder, json_response, load_fixture, problem
from dify_plugin.config.config import DifyPluginEnv
from dify_plugin.core.entities.plugin.setup import PluginConfiguration
from dify_plugin.core.plugin_registration import PluginRegistration
from dify_plugin.entities.tool import ToolConfiguration, ToolInvokeMessage, ToolProviderConfiguration
from dify_plugin.errors.tool import ToolProviderCredentialValidationError

from provider.thejobsapi import TheJobsApiProvider
from thejobsapi_client import TheJobsApiClient
from thejobsapi_client import client as client_module
from tools.search_jobs import SearchJobsTool

ROOT = Path(__file__).resolve().parent.parent
# docs/marketplace-curation-policy.md in langgenius/dify-plugins, section 1.
ALLOWED_TAGS = {
    "agent", "business", "design", "education", "entertainment", "finance", "image", "news", "other",
    "productivity", "rag", "search", "social", "travel", "utilities", "videos", "weather", "llm",
    "model_provider", "audio", "document", "devtools", "database", "security", "translation",
}  # fmt: skip


def read_yaml(relative: str) -> dict:
    return yaml.safe_load((ROOT / relative).read_text(encoding="utf-8"))


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    """Route every client the plugin builds to an in-process recorder."""
    recorder = Recorder()
    original = TheJobsApiClient.__init__

    def offline_init(self: TheJobsApiClient, raw_api_key: object, **kwargs: object) -> None:
        assert set(kwargs) == {"sample"}
        original(
            self,
            raw_api_key,
            sample=kwargs["sample"],
            transport=httpx.MockTransport(recorder.handler),
            sleep=recorder.sleeps.append,
        )

    monkeypatch.setattr(TheJobsApiClient, "__init__", offline_init)
    return recorder


def test_manifest_has_what_the_marketplace_requires() -> None:
    raw = read_yaml("manifest.yaml")
    manifest = PluginConfiguration(**raw)
    assert (manifest.author, manifest.name, str(manifest.version)) == ("thejobsapi", "thejobsapi", "0.0.3")
    assert "dify" not in manifest.author and "langgenius" not in manifest.author
    assert manifest.plugins.tools == ["provider/thejobsapi.yaml"]
    assert raw["type"] == "plugin"
    assert raw["privacy"] == "PRIVACY.md" and (ROOT / "PRIVACY.md").is_file()
    assert re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+", raw["repo"])
    assert re.fullmatch(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", raw["contact"])
    assert raw["tags"] and set(raw["tags"]) <= ALLOWED_TAGS
    assert 1 <= len(raw["tags"]) <= 3
    for icon in (raw["icon"], raw["icon_dark"]):
        content = (ROOT / "_assets" / icon).read_text(encoding="utf-8")
        assert content.startswith("<svg") and "DIFY_MARKETPLACE_TEMPLATE_ICON_DO_NOT_USE" not in content


def test_declared_network_domains_are_the_api_host_and_the_site_named_in_help_links() -> None:
    api_host = httpx.URL(client_module.BASE_URL).host
    assert client_module.BASE_URL.startswith("https://")
    # The client only ever requests the API host; thejobsapi.com is declared because
    # the marketplace's static scan reads the help links in messages as outbound hosts.
    assert read_yaml("manifest.yaml")["network"]["domains"] == [api_host, "thejobsapi.com"]
    for name in ("KEYS_URL", "PRICING_URL", "BILLING_URL", "ERRORS_URL", "SIGN_UP_URL"):
        assert httpx.URL(getattr(client_module, name)).host == "thejobsapi.com"


def test_provider_definition_asks_for_one_secret_key_with_a_link_to_get_it() -> None:
    raw = read_yaml("provider/thejobsapi.yaml")
    provider = ToolProviderConfiguration(**raw)
    assert provider.identity.author == "thejobsapi"
    assert provider.identity.name == "thejobsapi"
    assert set(raw["identity"]["tags"]) <= ALLOWED_TAGS
    assert list(raw["credentials_for_provider"]) == ["access", "api_key"]
    access = raw["credentials_for_provider"]["access"]
    assert access["default"] == "account" and [v["value"] for v in access["options"]] == ["sample", "account"]
    key = raw["credentials_for_provider"]["api_key"]
    assert (key["type"], key["required"]) == ("secret-input", False)
    assert key["url"].startswith("https://thejobsapi.com/")
    assert "free 14-day trial" in key["help"]["en_US"]
    assert (ROOT / raw["extra"]["python"]["source"]).is_file()


def test_tool_definition_matches_the_parameters_the_code_reads() -> None:
    raw = read_yaml("tools/search_jobs.yaml")
    tool = ToolConfiguration(**raw)
    assert (tool.identity.name, tool.identity.author) == ("search_jobs", "thejobsapi")
    names = [parameter.name for parameter in tool.parameters]
    assert names == [
        "q", "title", "country", "city", "region", "remote", "employment_type", "has_salary", "window",
        "source", "include_description", "limit", "cursor",
    ]  # fmt: skip
    assert not any(parameter.required for parameter in tool.parameters)
    for parameter in raw["parameters"]:
        assert parameter["llm_description"] and parameter["human_description"]["en_US"] and parameter["label"]["en_US"]
    by_name = {parameter["name"]: parameter for parameter in raw["parameters"]}
    assert [option["value"] for option in by_name["country"]["options"]] == ["US", "CA", "GB", "AU", "DE"]
    assert "default" not in by_name["country"]  # empty means the plan's own country
    assert [option["value"] for option in by_name["window"]["options"]] == ["1h", "24h", "7d", "30d", "6m"]
    assert (by_name["limit"]["default"], by_name["limit"]["min"], by_name["limit"]["max"]) == (10, 1, 100)
    assert (ROOT / raw["extra"]["python"]["source"]).is_file()


def test_dify_registers_the_provider_and_tool_from_the_plugin_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)
    registration = PluginRegistration(DifyPluginEnv())
    assert list(registration.tools_mapping) == ["thejobsapi"]
    _, provider_class, tools = registration.tools_mapping["thejobsapi"]
    assert provider_class.__name__ == "TheJobsApiProvider"
    assert list(tools) == ["search_jobs"]
    assert tools["search_jobs"][1].__name__ == "SearchJobsTool"


def test_runtime_dependencies_are_pinned() -> None:
    lines = [line for line in (ROOT / "requirements.txt").read_text().splitlines() if line.strip()]
    # Exact pins: the install is reproducible and the marketplace can check each version for advisories.
    assert [line.split("==")[0] for line in lines] == ["dify_plugin", "httpx"]
    assert all(re.fullmatch(r"[\w-]+==\d+(\.\d+)+", line) for line in lines)
    assert not any("git+" in line or "://" in line for line in lines)


def test_valid_key_is_accepted_with_one_request_that_returns_no_jobs(api: Recorder) -> None:
    api.answers = [json_response({"generated_at": "2026-12-23T00:00:00Z"})]
    assert TheJobsApiProvider().validate_credentials({"api_key": FAKE_KEY}) is None
    (request,) = api.requests
    assert request.url.path == "/v1/stats"
    assert request.headers["authorization"] == f"Bearer {FAKE_KEY}"


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (problem(401, "Invalid API key"), "rejected this API key (401)"),
        (problem(402, "Trial ended"), "https://thejobsapi.com/pricing"),
        (problem(404, "Not found"), "unexpected status (404)"),
    ],
)
def test_refused_key_fails_validation_with_a_message_that_omits_the_key(
    api: Recorder, answer: httpx.Response, expected: str
) -> None:
    api.answers = [answer]
    with pytest.raises(ToolProviderCredentialValidationError) as caught:
        TheJobsApiProvider().validate_credentials({"api_key": FAKE_KEY})
    assert expected in str(caught.value)
    assert FAKE_KEY not in str(caught.value)
    assert caught.value.__cause__ is None


@pytest.mark.parametrize("credentials", [{}, {"api_key": ""}, {"api_key": None}, {"api_key": f"Bearer {FAKE_KEY}"}])
def test_missing_or_malformed_key_fails_validation_without_a_request(api: Recorder, credentials: dict) -> None:
    with pytest.raises(ToolProviderCredentialValidationError):
        TheJobsApiProvider().validate_credentials(credentials)
    assert api.requests == []


def test_key_that_cannot_be_checked_is_not_reported_as_valid(api: Recorder) -> None:
    api.answers = [problem(503), problem(503), problem(503)]
    with pytest.raises(ToolProviderCredentialValidationError, match="temporarily unavailable"):
        TheJobsApiProvider().validate_credentials({"api_key": FAKE_KEY})


@pytest.mark.parametrize(
    "answer",
    [
        problem(429, "Too many requests", headers={"retry-after": "120"}),
        problem(429, "Allowance used up", quota_exceeded="request"),
        # A plan for other countries can be refused the default country here; the key itself is good.
        problem(403, "Your plan does not include US jobs"),
    ],
)
def test_key_the_api_recognised_but_limited_is_accepted(api: Recorder, answer: httpx.Response) -> None:
    api.answers = [answer]
    assert TheJobsApiProvider().validate_credentials({"api_key": FAKE_KEY}) is None


def invoke(parameters: dict, key: object = FAKE_KEY) -> list[ToolInvokeMessage]:
    return list(SearchJobsTool.from_credentials({"api_key": key}).invoke(parameters))


def test_tool_returns_json_then_a_text_summary(api: Recorder) -> None:
    api.answers = [json_response(load_fixture("jobs_page.json"))]
    messages = invoke({"q": "account executive", "country": "CA", "region": "BC", "limit": 3})

    assert [message.type for message in messages] == [
        ToolInvokeMessage.MessageType.JSON,
        ToolInvokeMessage.MessageType.TEXT,
    ]
    result = messages[0].message.json_object
    assert result["count"] == 3 and result["next_cursor"] == "1834" and result["country"] == "CA"
    assert result["jobs"][0]["organization"] == "Northwind Example Health"
    assert result["jobs"][0]["url"] == "https://careers.northwind.example/jobs/40528552"
    assert messages[1].message.text.startswith("Found 3 jobs in CA")
    assert api.queries == [{"country": "CA", "q": "account executive", "province": "BC", "limit": "3"}]
    assert FAKE_KEY not in repr(messages)


def test_tool_with_no_parameters_asks_for_ten_jobs_in_the_plans_own_country(api: Recorder) -> None:
    api.answers = [json_response({"jobs": [], "next_cursor": None})]
    messages = invoke({})
    # No country parameter: the API then reads the plan's country instead of refusing a Canada-only plan.
    assert api.queries == [{"limit": "10"}]
    assert messages[0].message.json_object["country"] is None
    assert messages[1].message.text.startswith("No jobs match these filters. ")


def test_tool_reports_api_errors_as_a_failed_run_without_the_key(api: Recorder) -> None:
    api.answers = [problem(401, "Invalid API key")]
    with pytest.raises(ValueError, match=r"rejected this API key \(401\)") as caught:
        invoke({"q": "nurse"})
    assert FAKE_KEY not in str(caught.value)
    assert caught.value.__cause__ is None and caught.value.__suppress_context__


def test_tool_refuses_an_unsupported_country_without_spending_a_request(api: Recorder) -> None:
    with pytest.raises(ValueError, match="'FR' is not covered"):
        invoke({"country": "FR"})
    assert api.requests == []


def test_tool_without_a_key_fails_with_setup_instructions(api: Recorder) -> None:
    with pytest.raises(ValueError, match=r"https://thejobsapi\.com/dashboard/keys"):
        invoke({"q": "nurse"}, key=None)
    assert api.requests == []


def test_tool_stops_on_a_used_up_allowance_without_retrying(api: Recorder) -> None:
    api.answers = [problem(429, "Allowance used up", quota_exceeded="job")]
    with pytest.raises(ValueError, match="job allowance for this period is used up"):
        invoke({"q": "nurse"})
    assert len(api.requests) == 1 and api.sleeps == []


def test_sample_authorization_and_search_never_use_a_saved_key(api: Recorder) -> None:
    creds = {"access": "sample", "api_key": FAKE_KEY}
    sample = {"size": 342}
    job = load_fixture("jobs_page.json")["jobs"][0]
    job.update(locations=[{"city": "Austin", "state": "TX", "country": "US"}], description_text="Sample text")
    api.answers = [
        json_response({"sample": sample, "jobs": []}),
        json_response({"sample": sample, "jobs": [], "next_cursor": "day.1"}),
        json_response({"sample": sample, "jobs": [job]}),
    ]
    TheJobsApiProvider().validate_credentials({"access": "sample"})
    messages = list(
        SearchJobsTool.from_credentials(creds).invoke(
            {"q": "Manager", "city": "Austin, TX", "remote": False, "limit": 1}
        )
    )
    assert messages[0].message.json_object["count"] == 1
    assert "description_text" not in messages[0].message.json_object["jobs"][0]
    assert "342 US jobs" in messages[1].message.text
    assert all(req.url.path == "/v1/demo/jobs" and "authorization" not in req.headers for req in api.requests)
    filters = {"title": "Manager", "remote": "false", "state": "TX", "limit": "1"}
    assert api.queries == [{"limit": "1"}, filters, {**filters, "cursor": "day.1"}]


def test_sample_rejects_unsupported_filters_and_does_not_retry_with_a_key(api: Recorder) -> None:
    tool = SearchJobsTool.from_credentials({"access": "sample", "api_key": FAKE_KEY})
    for params in [
        {"country": "CA"},
        {"window": "7d"},
        {"region": "TX,NY"},
        {"title": "a" * 101},
        {"city": "Austin, TX", "region": "NY"},
    ]:
        with pytest.raises(ValueError):
            list(tool.invoke(params))
    assert not api.requests
    api.answers = [problem(403), problem(400)]
    with pytest.raises(ToolProviderCredentialValidationError, match="403"):
        TheJobsApiProvider().validate_credentials({"access": "sample"})
    with pytest.raises(ValueError, match="without a cursor"):
        list(tool.invoke({"cursor": "expired"}))
    assert len(api.requests) == 2
    assert all("authorization" not in req.headers for req in api.requests)
