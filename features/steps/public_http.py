"""Behave checks for free RSS/HTML adapters and their real dependencies."""

import asyncio
from unittest.mock import AsyncMock, patch

import httpx
from behave import given, then, when

from job_board_mcp import services
from job_board_mcp.contracts import ContractError
from job_board_mcp.public_http import PUBLIC_SOURCES

RSS = b"""<rss><channel><title>Jobs</title><item>
<title>Data Engineer job in Remote</title><description>Python and SQL</description>
<link>https://www.globaljobs.org/jobs/123-data-engineer</link>
<pubDate>Fri, 4 Dec 2026 00:00:00 +0000</pubDate></item></channel></rss>"""
HTML = b"""<html><script type="application/ld&#x2B;json">
{"@graph":[{"@type":"ItemList","itemListElement":[{"@type":"ListItem",
"name":"Data Engineer","url":"https://builtin.com/job/data-engineer/123",
"description":"Python and SQL"}]}]}</script>
<div data-id="job-card"><div><a data-id="company-title">Example</a>
<a data-id="job-card-title" href="/job/data-engineer/123">Data Engineer</a>
<i class="fa-location-dot"></i><div><span>Remote</span></div></div></div></html>"""


def configure_source(context, source):
    context.public_resource = {
        "category": "job_board",
        "id": source,
        "name": source,
        "adapter": "public_http",
    }


@given("a free {source} source returns public listings")
def source_fixture(context, source):
    configure_source(context, source)
    context.public_get = AsyncMock(
        side_effect=[
            httpx.Response(200, text="User-agent: *\nAllow: /"),
            httpx.Response(200, content=RSS if source == "globaljobs" else HTML),
        ]
    )


@given("a free public source returns {failure}")
def failure_fixture(context, failure):
    configure_source(context, "builtin_jobs")
    if failure == "robots disallow":
        responses = [httpx.Response(200, text="User-agent: *\nDisallow: /")]
    else:
        responses = [
            httpx.Response(200, text="User-agent: *\nAllow: /"),
            httpx.Response(403)
            if failure == "HTTP 403"
            else httpx.Response(200, text="<html>changed</html>"),
        ]
    context.public_get = AsyncMock(side_effect=responses)


@given("the live free {source} catalog source")
def live_source(context, source):
    configure_source(context, source)


@when("the free public source is searched")
def search_public(context):
    if "component" in context.scenario.effective_tags:
        with patch("job_board_mcp.public_http.safe_get", context.public_get):
            context.public_result = asyncio.run(services.search({}, [context.public_resource]))
    else:
        context.public_result = asyncio.run(services.search({}, [context.public_resource]))


@then("a source-linked job is returned without paid calls")
def check_normalization(context):
    result = context.public_result
    assert result["complete"] is True, result["source_errors"]
    assert result["counts"]["raw"] == 1
    job = result["results"][0]
    assert job["title"] == "Data Engineer"
    assert job["location"] == "Remote"
    assert job["evidence_url"] == job["url"]
    assert job["discovery_method"] == "public_http"
    endpoint, _name, _kind = PUBLIC_SOURCES[context.public_resource["id"]]
    assert context.public_get.await_count == 2
    assert context.public_get.await_args.args == (endpoint,)


@then("the free source is incomplete with an explicit error")
def check_public_failure(context):
    result = context.public_result
    assert result["complete"] is False
    assert result["results"] == []
    assert result["source_errors"][0]["source_id"] == "builtin_jobs"
    assert result["source_errors"][0]["message"]


@when("paid discovery is requested")
def try_paid_discovery(context):
    with patch("job_board_mcp.public_http.safe_get", context.public_get):
        try:
            asyncio.run(services.search({}, [context.public_resource], web_discovery=True))
        except ContractError as error:
            context.paid_error = str(error)
        else:
            raise AssertionError("Paid discovery must not run")


@then("the request is rejected before any HTTP call")
def check_paid_disabled(context):
    assert "Paid web discovery is disabled" in context.paid_error
    context.public_get.assert_not_awaited()


@then("live public jobs are returned with source links")
def check_live_public(context):
    result = context.public_result
    assert result["complete"] is True, result["source_errors"]
    assert 0 < result["counts"]["raw"] <= 25
    for job in result["results"]:
        assert job["source_id"] == context.public_resource["id"]
        assert job["evidence_url"] == job["url"]
        assert job["url"].startswith("https://")
        assert job["discovery_method"] == "public_http"
