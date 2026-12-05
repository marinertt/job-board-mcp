"""Behavior checks through component interfaces and real public ATS adapters."""

import asyncio
import json
import os
from unittest.mock import AsyncMock, patch

from behave import given, then, when
from fastapi.testclient import TestClient

from job_board_mcp import services
from job_board_mcp.sources import SourceUnavailable


def board(adapter="greenhouse", token="example"):
    return {
        "category": "job_board",
        "id": f"test-{adapter}",
        "name": "Test employer",
        "adapter": adapter,
        "board_token": token,
    }


@when("a profile containing an email is validated")
def validate_private_profile(context):
    context.result = services.validate_profile(
        "profiles:\n  sample:\n    contact: jane@example.com\n"
    )


@then("the profile preserves the supplied email")
def check_profile_values(context):
    assert context.result["valid"] is True
    assert context.result["profile"]["profiles"]["sample"]["contact"] == "jane@example.com"
    assert "jane@example.com" in context.result["sanitized_yaml"]


@given("a public board returns duplicate postings containing an email")
def duplicate_board(context):
    posting = {
        "id": 123,
        "internal_job_id": 456,
        "title": "Data Engineer",
        "location": {"name": "Remote"},
        "absolute_url": "https://job-boards.greenhouse.io/example/jobs/123",
        "content": "<p>Contact jane@example.com</p>",
    }
    # Two resources expose the same posting, exercising cross-source deduplication.
    context.resources = [board(), {**board(), "id": "second-board"}]
    context.provider = AsyncMock(return_value={"jobs": [posting]})


@given("a public board is unavailable")
def unavailable_board(context):
    context.resources = [board()]
    context.provider = AsyncMock(side_effect=SourceUnavailable("Unavailable test dependency"))


@when("the configured board is searched")
def search_component(context):
    with patch("job_board_mcp.sources._json", context.provider):
        context.result = asyncio.run(services.search({}, context.resources))
    assert context.provider.await_count == len(context.resources)


@then("one unchanged posting passes and one duplicate is counted")
def check_search(context):
    result = context.result
    assert result["complete"] is True
    assert result["source_errors"] == []
    assert result["counts"]["raw"] == 2
    assert result["counts"]["duplicates"] == 1
    assert result["counts"]["passed"] == 1
    assert len(result["results"]) == 1
    posting = result["results"][0]
    assert posting["description"] == "Contact jane@example.com"
    assert posting["filter_status"] == "passed"


@then("the search reports an incomplete source instead of a confirmed empty result")
def check_failure(context):
    assert context.result["complete"] is False
    assert context.result["results"] == []
    assert len(context.result["source_errors"]) == 1
    assert context.result["source_errors"][0]["source_id"] == "test-greenhouse"


@when("profile validation is requested without a session")
def request_without_session(context):
    from job_board_mcp.web import app

    with TestClient(app) as client:
        context.response = client.post(
            "/api/profile/validate", json={"profile_yaml": "profiles: {sample: {}}"}
        )


@then("the REST response status is {status:d}")
def check_status(context, status):
    assert context.response.status_code == status


@given("a live {adapter} employer board is configured")
def configure_live_board(context, adapter):
    variable = f"LIVE_{adapter.upper()}_BOARD_TOKEN"
    token = os.environ.get(variable, "").strip()
    assert token, f"Set {variable} to an approved public employer board before running @live"
    context.resource = board(adapter, token)
    if adapter == "lever":
        region = os.environ.get("LIVE_LEVER_REGION", "us")
        assert region in {"us", "eu"}, "LIVE_LEVER_REGION must be us or eu"
        context.resource["region"] = region


@when("the live employer board is searched")
def search_live_board(context):
    # No mocks: includes DNS, TLS, bounded HTTP, JSON parsing and adapter normalization.
    context.result = asyncio.run(services.search({}, [context.resource]))


@then("the live source responds successfully with valid search results")
def check_live_result(context):
    result = context.result
    assert result["complete"] is True, result["source_errors"]
    assert result["source_errors"] == []
    assert result["counts"]["raw"] <= 25
    assert len(result["results"]) == result["counts"]["raw"] - result["counts"]["duplicates"]
    for posting in result["results"]:
        assert posting["source_id"] == context.resource["id"]
        assert posting["url"].startswith("https://")
        assert posting["title"]
        assert posting["retrieved_at"]
    # A real board may legitimately have no current vacancies.


@when("an empty profile is validated")
def validate_empty_profile(context):
    context.result = services.validate_profile(" \n\t")


@then("its active profile is Everything with no restrictions")
def check_everything_profile(context):
    assert context.result["profile"] == {
        "profiles": {"Everything": {}},
        "active_profile": "Everything",
    }


@when("a profile with only a title is validated")
def validate_partial_profile(context):
    context.result = services.validate_profile(
        "profiles: {Engineer: {search_criteria: {titles: [Engineer]}}}"
    )


@then("its title is preserved and other criteria are unrestricted")
def check_partial_profile(context):
    profile = context.result["profile"]["profiles"]["Engineer"]
    assert profile["search_criteria"] == {
        "titles": ["Engineer"],
        "companies": [],
        "locations": [],
        "keywords": [],
    }
    assert profile["filters"] == {"must_include": [], "must_exclude": []}


@when("the supplied source catalog is validated")
def validate_catalog_file(context):
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "job-source-resource-profiles.json"
    context.catalog_input = json.loads(path.read_text())
    context.catalog_output = services.validate_resources(context.catalog_input)["resources"]


@then("every source is retained with its connection requirements")
def check_catalog_sources(context):
    resources = context.catalog_output["resources"]
    assert len(resources) == len(context.catalog_input["profiles"])
    assert {item["id"] for item in resources} == {
        item["source_id"] for item in context.catalog_input["profiles"]
    }
    assert {item["id"] for item in resources if item["category"] == "job_board"} == {
        "globaljobs",
        "builtin_jobs",
    }
    assert all(item["connection_status"] for item in resources)
    assert (
        next(item for item in resources if item["id"] == "usajobs_api")["source_category"]
        == "government_job_board"
    )


@when("a reference-only catalog is searched")
def search_references(context):
    from job_board_mcp.contracts import ContractError

    try:
        asyncio.run(services.search({}, {"resources": [{"category": "other"}]}))
    except ContractError as error:
        context.search_error = str(error)
    else:
        raise AssertionError("A catalog without searchable sources must not succeed")


@then("the search rejects the missing source configuration")
def check_no_sources(context):
    assert "No searchable job sources" in context.search_error
