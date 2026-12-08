"""Click the actual React controls against the real local REST service."""

import json
import re

from behave import given, then, when


def expect(value):
    # Lazy import keeps the browser dependency optional for component/live suites.
    from playwright.sync_api import expect as playwright_expect

    return playwright_expect(value)


def search_button(context):
    return context.page.get_by_role("button", name=re.compile("Run private search"))


@given("the job search workbench is open in a browser")
def open_workbench(context):
    context.browser_context = context.browser.new_context()
    context.add_cleanup(context.browser_context.close)
    context.page = context.browser_context.new_page()
    context.page.set_default_timeout(5000)
    context.page_errors = []
    context.page.on("pageerror", lambda error: context.page_errors.append(str(error)))
    context.page.goto(context.base_url)
    context.page.get_by_role("tab", name="Job workbench", exact=True).click()
    expect(context.page.get_by_text("Private session started.", exact=False)).to_be_visible()
    expect(search_button(context)).to_be_disabled()
    initial_catalog = json.loads(
        context.page.get_by_label("resources.json", exact=True).input_value()
    )
    assert any(source["source_id"] == "ziprecruiter_mcp" for source in initial_catalog["profiles"])


@given("a profile and public board have been validated through the UI")
def configure_workbench(context):
    context.page.get_by_label("Combined profile.yaml", exact=True).fill(
        "profiles:\n"
        "  Sales:\n    search_criteria:\n      titles: [Sales]\n      companies: []\n      locations: []\n      keywords: []\n    filters: {must_include: [], must_exclude: []}\n"
        "  Engineering:\n    search_criteria:\n      titles: [Data Engineer]\n      companies: []\n      locations: []\n      keywords: []\n    filters: {must_include: [], must_exclude: []}\n"
        "active_profile: Sales\n"
    )
    with context.page.expect_response("**/api/profile/validate") as validation:
        context.page.get_by_role("button", name="Validate profile", exact=True).click()
    assert validation.value.status == 200, validation.value.text()
    context.page.get_by_role("combobox", name=re.compile("Active profile")).select_option(
        label="Engineering"
    )
    expect(search_button(context)).to_be_disabled()
    context.catalog = {
        "resources": [
            {
                "category": "job_board",
                "id": "browser-board",
                "name": "Browser employer",
                "adapter": "greenhouse",
                "board_token": "browser-fixture",
            },
            {"category": "other", "name": "Informational API reference"},
        ]
    }
    context.page.get_by_label("resources.json", exact=True).fill(json.dumps(context.catalog))
    context.page.get_by_role("button", name="Validate catalog JSON", exact=True).click()
    expect(search_button(context)).to_be_enabled()


@when("I click Run Search")
def click_search(context):
    with context.page.expect_response("**/api/jobs/search") as response:
        search_button(context).click()
    context.search_response = response.value
    context.search_request = response.value.request


@then("the browser submits the selected profile and only searchable resources")
def check_request(context):
    request = context.search_request
    assert request.method == "POST"
    assert request.headers.get("x-session-token")
    body = request.post_data_json
    assert body["profile_name"] == "Engineering"
    assert body["profile"]["profiles"]["Engineering"]["search_criteria"]["titles"] == [
        "Data Engineer"
    ]
    assert body["resources"]["resources"] == [context.catalog["resources"][0]]
    assert context.search_response.status == 200


@then("the matching job and search counts are displayed")
def check_results(context):
    expect(context.page.get_by_role("heading", name="Data Engineer", exact=True)).to_be_visible()
    expect(context.page.get_by_role("heading", name="1 deduplicated roles")).to_be_visible()
    expect(
        context.page.locator(".count-card").filter(has_text="RAW RESULTS").locator("strong")
    ).to_have_text("1")
    expect(
        context.page.locator(".count-card").filter(has_text="PASSED FILTERS").locator("strong")
    ).to_have_text("1")
    expect(context.page.get_by_role("link", name="View posting")).to_have_attribute(
        "href", "https://job-boards.greenhouse.io/browser-fixture/jobs/123"
    )
    expect(search_button(context)).to_be_enabled()
    assert context.page_errors == []


@then("editing the catalog disables Run Search until it is validated again")
def check_stale_catalog(context):
    context.page.get_by_label("resources.json", exact=True).fill('{"resources": []}')
    expect(search_button(context)).to_be_disabled()


@given("the next search request will fail")
def fail_next_search(context):
    context.page.route(
        "**/api/jobs/search",
        lambda route: route.fulfill(status=503, json={"detail": "Search temporarily unavailable"}),
        times=1,
    )


@then("a search error is visible and Run Search is enabled again")
def check_retry(context):
    expect(context.page.get_by_text("Search temporarily unavailable", exact=True)).to_be_visible()
    expect(context.page.get_by_role("heading", name="Data Engineer", exact=True)).to_have_count(0)
    expect(search_button(context)).to_be_enabled()


@given("the profile is cleared")
def clear_profile(context):
    context.page.get_by_label("Combined profile.yaml", exact=True).fill("   ")
    expect(search_button(context)).to_be_enabled()


@then("the browser submits an unrestricted profile")
def check_unrestricted_profile(context):
    body = context.search_request.post_data_json
    assert body["profile"] == {}
    assert "profile_name" not in body
    assert context.search_response.status == 200


@when("I validate the blank profile")
def validate_blank_profile(context):
    context.page.get_by_role("button", name="Validate profile", exact=True).click()
    expect(context.page.get_by_label("Combined profile.yaml", exact=True)).to_have_value(
        re.compile("profiles:.*Everything", re.DOTALL)
    )
    expect(search_button(context)).to_be_enabled()


@given("the default source catalog is restored and validated")
def restore_source_catalog(context):
    from pathlib import Path

    catalog = Path(__file__).resolve().parents[2] / "job-source-resource-profiles.json"
    sources = json.loads(catalog.read_text())
    sources["profiles"] = [
        item
        for item in sources["profiles"]
        if item["source_id"] not in {"globaljobs", "builtin_jobs"}
    ]
    context.page.get_by_label("resources.json", exact=True).fill(json.dumps(sources))
    context.page.get_by_role("button", name="Validate catalog JSON", exact=True).click()
    expect(
        context.page.get_by_text(re.compile("Catalog validated: 0 searchable sources"))
    ).to_be_visible()
    expect(context.page.get_by_role("link", name="LinkedIn Jobs", exact=True)).to_be_visible()
    expect(
        context.page.get_by_role("link", name="ZipRecruiter Job Search MCP", exact=True)
    ).to_be_visible()


@when("I try Run Search with source references only")
def click_reference_search(context):
    context.reference_search_requests = []
    context.page.on(
        "request",
        lambda request: (
            context.reference_search_requests.append(request.url)
            if request.url.endswith("/api/jobs/search")
            else None
        ),
    )
    search_button(context).click()


@then("the workbench explains that no searchable sources are configured")
def check_reference_error(context):
    expect(
        context.page.get_by_text(re.compile("No searchable job sources are configured"))
    ).to_be_visible()
    expect(
        context.page.get_by_role("heading", name="deduplicated roles", exact=False)
    ).to_have_count(0)
    assert context.reference_search_requests == []


@given("the free public catalog is validated")
def enable_free_catalog(context):
    from pathlib import Path

    catalog = Path(__file__).resolve().parents[2] / "job-source-resource-profiles.json"
    context.page.get_by_label("resources.json", exact=True).fill(catalog.read_text())
    context.page.get_by_role("button", name="Validate catalog JSON", exact=True).click()
    expect(
        context.page.get_by_text(re.compile("Catalog validated: 2 searchable sources"))
    ).to_be_visible()


@then("free catalog jobs are displayed without paid discovery")
def check_free_rendering(context):
    body = context.search_request.post_data_json
    assert not body.get("web_discovery")
    assert {item["id"] for item in body["resources"]["resources"]} == {"globaljobs", "builtin_jobs"}
    expect(
        context.page.get_by_role("heading", name="Catalog Data Engineer", exact=True)
    ).to_be_visible()
    expect(
        context.page.get_by_text("Public listing; application status unverified", exact=True)
    ).to_be_visible()
    expect(context.page.get_by_role("link", name="View posting")).to_have_attribute(
        "href", "https://builtin.com/job/catalog-data-engineer/123456"
    )


@given("the search returns spreadsheet formula text and a source failure")
def export_fixture(context):
    context.export_jobs = [
        {
            "source_id": "fixture",
            "source": "Fixture Board",
            "title": "=1+1",
            "company": "+SUM(1,1)",
            "location": "Remote",
            "url": "https://builtin.com/job/example/123",
            "posting_date": "Unknown",
            "filter_status": "passed",
            "exclusion_reasons": [],
            "description": '@SUM(1,1)\n"Résumé, SQL"',
            "retrieved_at": "2026-12-05T12:00:00Z",
        },
        {
            "source_id": "fixture",
            "source": "Fixture Board",
            "title": "-SUM(1,1)",
            "company": "Example",
            "location": "Remote",
            "url": "https://builtin.com/job/example/456",
            "posting_date": "Unknown",
            "filter_status": "excluded",
            "exclusion_reasons": ["Excluded fixture"],
            "description": "Second result",
        },
    ]
    response = {
        "complete": False,
        "results": context.export_jobs,
        "raw_results": context.export_jobs,
        "source_errors": [{"source_id": "offline-board", "message": "Source unavailable"}],
        "counts": {
            "raw": 2,
            "duplicates": 0,
            "passed": 1,
            "needs_review": 0,
            "excluded_by_reason": {"Excluded fixture": 1},
        },
    }
    context.page.route("**/api/jobs/search", lambda route: route.fulfill(json=response))


@when("I select only passed results")
def select_passed(context):
    context.page.get_by_label("Filter results", exact=True).select_option("passed")
    expect(context.page.locator(".job-card")).to_have_count(1)


@when("I choose to export all results")
def select_all_export_rows(context):
    context.page.get_by_label("Export rows", exact=True).select_option("all")


@when("I download the results as {file_format}")
def download_export(context, file_format):
    import tempfile
    from pathlib import Path

    context.page.get_by_label("Export format", exact=True).select_option(file_format)
    directory = tempfile.TemporaryDirectory(prefix="job-board-export-test-")
    context.add_cleanup(directory.cleanup)
    with context.page.expect_download() as pending:
        context.page.get_by_role("button", name="Download spreadsheet", exact=True).click()
    download = pending.value
    assert download.suggested_filename.endswith("." + file_format)
    context.export_file = Path(directory.name) / download.suggested_filename
    download.save_as(context.export_file)
    assert download.failure() is None


@then("the workbook contains literal job text and an incomplete-search summary")
def check_workbook_download(context):
    import zipfile
    from xml.etree import ElementTree

    ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(context.export_file) as workbook:
        assert workbook.testzip() is None
        root = ElementTree.fromstring(workbook.read("xl/workbook.xml"))
        assert [sheet.attrib["name"] for sheet in root.findall("s:sheets/s:sheet", ns)] == [
            "Jobs",
            "Search summary",
        ]
        jobs = ElementTree.fromstring(workbook.read("xl/worksheets/sheet1.xml"))
        rows = jobs.findall("s:sheetData/s:row", ns)
        assert len(rows) == 2  # header + current passed view only
        cells = {cell.attrib["r"]: cell for cell in rows[1].findall("s:c", ns)}
        assert cells["A2"].attrib["t"] == "inlineStr"
        assert cells["A2"].findtext("s:is/s:t", namespaces=ns) == "=1+1"
        assert cells["B2"].findtext("s:is/s:t", namespaces=ns) == "+SUM(1,1)"
        assert (
            cells["M2"].findtext("s:is/s:t", namespaces=ns) == context.export_jobs[0]["description"]
        )
        assert jobs.find("s:sheetViews/s:sheetView/s:pane", ns).attrib["state"] == "frozen"
        for path in ("xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml"):
            sheet = ElementTree.fromstring(workbook.read(path))
            assert sheet.findall(".//s:f", ns) == []
        summary = workbook.read("xl/worksheets/sheet2.xml").decode()
        assert "Incomplete: see source errors" in summary
        assert "offline-board" in summary and "Source unavailable" in summary
        assert "Engineering" in summary and "Current view: passed" in summary
    assert context.page_errors == []


@then("an empty view disables current-view downloads but allows all results")
def check_empty_export_view(context):
    context.page.get_by_label("Filter results", exact=True).select_option("review")
    expect(
        context.page.get_by_role("button", name="Download spreadsheet", exact=True)
    ).to_be_disabled()
    context.page.get_by_label("Export rows", exact=True).select_option("all")
    expect(
        context.page.get_by_role("button", name="Download spreadsheet", exact=True)
    ).to_be_enabled()


@then("the CSV includes both results with formula-like text neutralized")
def check_csv_download(context):
    import csv

    with context.export_file.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 2
    assert rows[0]["Job title"] == "'=1+1"
    assert rows[0]["Company"] == "'+SUM(1,1)"
    assert rows[0]["Description"] == "'" + context.export_jobs[0]["description"]
    assert rows[0]["Posting URL"] == context.export_jobs[0]["url"]
    assert rows[1]["Job title"] == "'-SUM(1,1)"
    assert rows[1]["Filter status"] == "excluded"
    assert context.page_errors == []


@when("I explore the project tabs")
def explore_project_tabs(context):
    context.saved_profile = context.page.get_by_label(
        "Combined profile.yaml", exact=True
    ).input_value()
    context.page.get_by_role("tab", name="What this is", exact=True).click()
    expect(context.page.get_by_role("heading", name="How I use AI")).to_be_visible()
    expect(search_button(context)).not_to_be_visible()
    overview = context.page.get_by_role("tab", name="What this is", exact=True)
    overview.focus()
    overview.press("End")
    expect(context.page.get_by_role("tab", name="How it’s set up", exact=True)).to_be_focused()


@then("the project explains AI development architecture setup and remaining hardening")
def project_explanation(context):
    expect(context.page.get_by_role("heading", name="Architecture", exact=True)).to_be_visible()
    expect(context.page.get_by_role("heading", name="Setup", exact=True)).to_be_visible()
    expect(context.page.get_by_role("heading", name="Hardening and known gaps")).to_be_visible()
    expect(context.page.get_by_text("DNS validation/connection race", exact=False)).to_be_visible()
    context.page.get_by_role("tab", name="How it’s set up", exact=True).press("Home")
    expect(context.page.get_by_role("tab", name="What this is", exact=True)).to_be_focused()


@then("returning to the workbench preserves my validated profile")
def workbench_preserves_state(context):
    context.page.get_by_role("button", name="Open the job workbench", exact=False).click()
    expect(context.page.get_by_label("Combined profile.yaml", exact=True)).to_have_value(
        context.saved_profile
    )
    expect(search_button(context)).to_be_enabled()
    assert context.page_errors == []
