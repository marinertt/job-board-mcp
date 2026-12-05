import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from fastapi.testclient import TestClient

from job_board_mcp.contracts import ContractError, validate_profile_yaml, validate_resources_json
from job_board_mcp.models import JobHit
from job_board_mcp.profile_service import (
    ProfileSuggestionError,
    suggest_profile_from_text,
)
from job_board_mcp.search_service import search_jobs
from job_board_mcp.sources import analyze_job_source_request
from job_board_mcp.web import app


class ContractTests(unittest.TestCase):
    def test_profile_registry_rejects_yaml_aliases_and_preserves_values(self):
        with self.assertRaises(ContractError):
            validate_profile_yaml("profiles: &profiles\n  sample: {}\ncopy: *profiles")

        profile = validate_profile_yaml("profiles:\n  sample:\n    contact: jane@example.com\n")
        self.assertEqual(profile["profiles"]["sample"]["contact"], "jane@example.com")

    def test_resources_require_supported_categories_and_adapters(self):
        valid = validate_resources_json(
            json.dumps(
                {
                    "resources": [
                        {
                            "category": "other",
                            "subcategory": "volunteering",
                            "content": "Community work",
                        }
                    ]
                }
            )
        )
        self.assertEqual(valid["resources"][0]["subcategory"], "volunteering")
        with self.assertRaises(ContractError):
            validate_resources_json('{"resources":[{"category":"job_board","adapter":"manual"}]}')

    def test_starter_resource_catalog_uses_only_supported_api_references(self):
        catalog_path = Path(__file__).parent.parent / "examples" / "resources.json"
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        validated = validate_resources_json(json.dumps(catalog))

        resources = validated["resources"]
        self.assertEqual(
            {resource["supported_adapter"] for resource in resources},
            {"greenhouse", "lever"},
        )
        self.assertTrue(all(resource["category"] == "other" for resource in resources))
        self.assertTrue(all("endpoint_template" in resource for resource in resources))
        self.assertEqual(
            {resource["documentation_url"] for resource in resources},
            {
                "https://docs.greenhouse.io/job-board.html",
                "https://github.com/lever/postings-api",
            },
        )

    def test_resume_resources_are_deferred(self):
        with self.assertRaisesRegex(ContractError, "job_board or other"):
            validate_resources_json('{"resources":[{"category":"resume"}]}')

    def test_profile_certifications_are_stored_inside_each_profile(self):
        profile = validate_profile_yaml(
            "profiles:\n"
            "  Data Roles:\n"
            "    certifications:\n"
            "      - name: Google Data Analytics\n"
            "        issuer: Google\n"
            "        status: current\n"
        )
        self.assertEqual(
            profile["profiles"]["Data Roles"]["certifications"][0]["name"],
            "Google Data Analytics",
        )
        with self.assertRaisesRegex(ContractError, "certifications"):
            validate_profile_yaml("profiles:\n  Data Roles:\n    certifications: invalid\n")

    def test_profile_search_criteria_and_filters_have_bounded_string_lists(self):
        profile = validate_profile_yaml(
            "profiles:\n"
            "  Data Roles:\n"
            "    search_criteria:\n"
            "      titles: [data engineer]\n"
            "      companies: []\n"
            "      locations: [Washington DC metro area]\n"
            "      keywords: []\n"
            "    filters:\n"
            "      must_include: []\n"
            "      must_exclude: [clearance]\n"
        )
        self.assertEqual(
            profile["profiles"]["Data Roles"]["search_criteria"]["titles"],
            ["data engineer"],
        )
        with self.assertRaisesRegex(ContractError, "filters.must_exclude"):
            validate_profile_yaml(
                "profiles:\n"
                "  Data Roles:\n"
                "    search_criteria:\n"
                "      titles: []\n"
                "      companies: []\n"
                "      locations: []\n"
                "      keywords: []\n"
                "    filters:\n"
                "      must_include: []\n"
                "      must_exclude: invalid\n"
            )


class ConfigurationSuggestionTests(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def _client_for_draft(draft: dict[str, object]) -> AsyncMock:
        response = Mock()
        response.status_code = 200
        response.json.return_value = {"choices": [{"message": {"content": json.dumps(draft)}}]}
        client = AsyncMock()
        client.__aenter__.return_value = client
        client.__aexit__.return_value = None
        client.post.return_value = response
        return client

    async def test_system_prompt_returns_separate_search_criteria_and_filters(self):
        draft = {
            "profile_name": "Data Engineer - DC Metro",
            "profile": {
                "search_criteria": {
                    "titles": ["Data Engineer"],
                    "companies": ["Example Corp"],
                    "locations": ["Washington DC metro area"],
                    "keywords": [],
                },
                "filters": {
                    "must_include": [],
                    "must_exclude": ["clearance", "Top Secret", "Public Trust", "TS/SCI"],
                },
            },
            "clarifications": [],
        }
        client = self._client_for_draft(draft)
        with patch("job_board_mcp.profile_service.httpx.AsyncClient", return_value=client):
            suggestion = await suggest_profile_from_text(
                "Data Engineer at Example Corp in Washington DC metro area; no clearance. "
                "Email private@example.com",
                "sk-test-key",
            )

        self.assertEqual(suggestion["profile"], draft["profile"])
        self.assertEqual(suggestion["profile_name"], draft["profile_name"])
        request = client.post.await_args.kwargs
        self.assertEqual(request["headers"]["Authorization"], "Bearer sk-test-key")
        self.assertIn(
            "Do not confuse search terms with constraints.",
            request["json"]["messages"][0]["content"],
        )
        self.assertIn(
            "If shorthand could mean multiple areas", request["json"]["messages"][0]["content"]
        )
        self.assertNotIn("sk-test-key", json.dumps(request["json"]["messages"]))
        self.assertIn("private@example.com", request["json"]["messages"][1]["content"])

    async def test_provider_output_must_match_the_profile_contract(self):
        client = self._client_for_draft({"profile": {}, "clarifications": []})
        with (
            patch("job_board_mcp.profile_service.httpx.AsyncClient", return_value=client),
            self.assertRaises(ProfileSuggestionError),
        ):
            await suggest_profile_from_text("Find engineer roles", "sk-test-key")

    async def test_blank_api_key_is_rejected_before_provider_request(self):
        with self.assertRaisesRegex(ContractError, "OpenAI API key"):
            await suggest_profile_from_text("Find engineer roles", " ")

    def test_supported_public_board_is_suggested_without_sign_in(self):
        analysis = analyze_job_source_request(
            "Please add https://boards.greenhouse.io/example-company to my job sources."
        )

        self.assertTrue(analysis["search_supported"])
        self.assertFalse(analysis["login_required"])
        self.assertEqual(analysis["candidate_resource"]["adapter"], "greenhouse")
        self.assertEqual(analysis["candidate_resource"]["board_token"], "example-company")
        self.assertNotIn("password", analysis["candidate_resource"])

    def test_eu_lever_candidate_preserves_region_for_connectivity_test(self):
        analysis = analyze_job_source_request(
            "Please add https://jobs.eu.lever.co/example-company to my job sources."
        )

        self.assertEqual(analysis["candidate_resource"]["adapter"], "lever")
        self.assertEqual(analysis["candidate_resource"]["region"], "eu")

    def test_login_required_site_is_link_only_and_credentials_are_not_requested(self):
        analysis = analyze_job_source_request(
            "Add https://boards.greenhouse.io/example-company; it requires login and a password."
        )

        self.assertFalse(analysis["search_supported"])
        self.assertTrue(analysis["login_required"])
        self.assertEqual(analysis["candidate_resource"]["category"], "other")
        self.assertIn("cannot collect credentials", analysis["message"])

    def test_sign_on_requirement_overrides_public_board_classification(self):
        analysis = analyze_job_source_request(
            "Add https://jobs.lever.co/example-company; this site requires sign-on."
        )

        self.assertFalse(analysis["search_supported"])
        self.assertTrue(analysis["login_required"])
        self.assertIn("cannot collect credentials", analysis["message"])

    def test_unknown_site_is_not_probed_and_login_requirement_stays_unknown(self):
        analysis = analyze_job_source_request("Search jobs at https://careers.example.org/jobs")

        self.assertFalse(analysis["search_supported"])
        self.assertIsNone(analysis["login_required"])
        self.assertEqual(analysis["candidate_resource"]["category"], "other")
        self.assertTrue(
            any("No live request was made" in item for item in analysis["requirements"])
        )
        self.assertIn("cannot be verified", analysis["message"])

    def test_linkedin_is_not_added_as_a_search_adapter(self):
        analysis = analyze_job_source_request("Please search LinkedIn for data engineering roles.")

        self.assertFalse(analysis["search_supported"])
        self.assertTrue(analysis["login_required"])
        self.assertEqual(analysis["candidate_resource"]["category"], "other")
        self.assertIn("cannot sign in", analysis["message"])


class SearchServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_greenhouse_job_ids_remain_distinct(self):
        resource = {"category": "job_board", "id": "gitlab", "adapter": "greenhouse"}
        hits = [
            JobHit(
                company="GitLab",
                title=f"Engineer {index}",
                location="Remote",
                url=f"https://job-boards.greenhouse.io/gitlab/jobs/{job_id}",
                source_id="gitlab",
                source_job_id=job_id,
            )
            for index, job_id in enumerate(("8771512002", "8771512003"), start=1)
        ]
        with patch("job_board_mcp.search_service.search_source", new=AsyncMock(return_value=hits)):
            result = await search_jobs({}, [resource])

        self.assertEqual(result["counts"]["raw"], 2)
        self.assertEqual(result["counts"]["duplicates"], 0)
        self.assertEqual(
            [job["url"] for job in result["results"]],
            [hit.url for hit in hits],
        )

    async def test_clearance_exclusions_and_dc_metro_locations_filter_postings(self):
        profile = {
            "search_criteria": {
                "titles": ["data engineer"],
                "companies": [],
                "locations": [
                    "Washington, DC",
                    "Arlington, VA",
                    "Bethesda, MD",
                    "Rockville, MD",
                ],
                "keywords": [],
            },
            "filters": {
                "must_include": [],
                "must_exclude": ["clearance", "top secret", "public trust", "ts/sci"],
            },
        }
        resource = {"category": "job_board", "id": "test", "adapter": "greenhouse"}
        jobs = [
            {
                "source_id": "test",
                "source": "Test",
                "title": "Data Engineer",
                "company": "Example",
                "location": location,
                "url": f"https://example.com/jobs/{index}",
                "description": description,
                "posting_date": "Unknown",
            }
            for index, (location, description) in enumerate(
                [
                    ("Washington, DC", "Active Top Secret/TS/SCI clearance required."),
                    ("Arlington, VA", "Public Trust clearance required."),
                    ("Bethesda, MD", "No clearance required."),
                    ("Rockville, MD", "Data engineering work."),
                    ("Boston, MA", "Data engineering work."),
                ],
                start=1,
            )
        ]
        with patch(
            "job_board_mcp.search_service._search_resource", new=AsyncMock(return_value=jobs)
        ):
            result = await search_jobs(profile, [resource])

        self.assertEqual(result["counts"]["raw"], 5)
        self.assertEqual(result["counts"]["passed"], 1)
        self.assertEqual(result["counts"]["excluded_by_reason"]["Excluded condition: ts/sci"], 1)
        self.assertEqual(
            result["counts"]["excluded_by_reason"]["Excluded condition: top secret"], 1
        )
        self.assertEqual(
            result["counts"]["excluded_by_reason"]["Excluded condition: public trust"], 1
        )
        self.assertEqual(result["counts"]["excluded_by_reason"]["Excluded condition: clearance"], 3)
        self.assertEqual(
            result["counts"]["excluded_by_reason"]["Location does not match configured locations"],
            1,
        )

    async def test_search_criteria_and_filters_apply_to_separate_job_fields(self):
        profile = {
            "search_criteria": {
                "titles": ["Data Engineer"],
                "companies": ["Acme"],
                "locations": [],
                "keywords": ["Python"],
            },
            "filters": {
                "must_include": ["Python"],
                "must_exclude": ["clearance"],
            },
        }
        resource = {"category": "job_board", "id": "test", "adapter": "greenhouse"}
        jobs = [
            {
                "source_id": "test",
                "source": "Test",
                "title": "Data Engineer",
                "company": "Acme",
                "location": "Remote",
                "url": "https://example.com/jobs/1",
                "description": "Python role; clearance required.",
            },
            {
                "source_id": "test",
                "source": "Test",
                "title": "Data Scientist",
                "company": "Other",
                "location": "Remote",
                "url": "https://example.com/jobs/2",
                "description": "Python role.",
            },
            {
                "source_id": "test",
                "source": "Test",
                "title": "Data Engineer",
                "company": "Acme",
                "location": "Remote",
                "url": "https://example.com/jobs/3",
                "description": "SQL role.",
            },
        ]
        with patch(
            "job_board_mcp.search_service._search_resource",
            new=AsyncMock(return_value=jobs),
        ):
            result = await search_jobs(profile, [resource])

        reasons_by_url = {job["url"]: job["exclusion_reasons"] for job in result["results"]}
        self.assertIn("Excluded condition: clearance", reasons_by_url["https://example.com/jobs/1"])
        self.assertIn("No configured title matched", reasons_by_url["https://example.com/jobs/2"])
        self.assertIn("No configured company matched", reasons_by_url["https://example.com/jobs/2"])
        self.assertIn("No configured keyword matched", reasons_by_url["https://example.com/jobs/3"])
        self.assertIn(
            "Required condition not found: Python",
            reasons_by_url["https://example.com/jobs/3"],
        )

    async def test_result_counts_keep_exclusions_and_deduplicate(self):
        resource = {"category": "job_board", "id": "test", "adapter": "greenhouse"}
        jobs = [
            {
                "source_id": "test",
                "source": "Test",
                "title": "Python Engineer",
                "company": "Example",
                "location": "Boston",
                "url": "https://example.com/jobs/1",
                "description": "Python",
                "posting_date": "Unknown",
                "retrieved_at": "2026-12-01T00:00:00+00:00",
            },
            {
                "source_id": "test",
                "source": "Test",
                "title": "Sales Representative",
                "company": "Example",
                "location": "Boston",
                "url": "https://example.com/jobs/2",
                "description": "Sales",
                "posting_date": "Unknown",
                "retrieved_at": "2026-12-01T00:00:00+00:00",
            },
            {
                "source_id": "test",
                "source": "Test",
                "title": "Duplicate",
                "company": "Example",
                "location": "Boston",
                "url": "https://example.com/jobs/1",
                "description": "Python",
                "posting_date": "Unknown",
                "retrieved_at": "2026-12-01T00:00:00+00:00",
            },
        ]
        with patch(
            "job_board_mcp.search_service._search_resource", new=AsyncMock(return_value=jobs)
        ):
            result = await search_jobs({"include_keywords": ["Python"]}, [resource])

        self.assertEqual(result["counts"]["raw"], 3)
        self.assertEqual(result["counts"]["duplicates"], 1)
        self.assertEqual(result["counts"]["passed"], 1)
        self.assertEqual(
            result["counts"]["excluded_by_reason"]["No configured include keyword matched"], 1
        )
        self.assertEqual(len(result["raw_results"]), 3)

    async def test_source_failure_is_not_reported_as_empty_success(self):
        with patch(
            "job_board_mcp.search_service._search_resource",
            new=AsyncMock(side_effect=OSError("must not be echoed")),
        ):
            result = await search_jobs(
                {},
                [{"category": "job_board", "id": "private", "adapter": "greenhouse"}],
            )

        self.assertFalse(result["complete"])
        self.assertEqual(result["counts"]["raw"], 0)
        self.assertIn("failed", result["source_errors"][0]["message"])
        self.assertNotIn("must not be echoed", json.dumps(result))


class WebAPITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client_context = TestClient(app)
        cls.client = cls.client_context.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client_context.__exit__(None, None, None)

    def setUp(self):
        session = self.client.post("/api/session")
        self.assertEqual(session.status_code, 200)
        self.headers = {"X-Session-Token": session.json()["token"]}

    def test_api_requires_a_valid_ephemeral_session_token(self):
        expired = {"X-Session-Token": "invalid"}
        response = self.client.post(
            "/api/profile/validate",
            headers=expired,
            json={"profile_yaml": "profiles: {sample: {}}"},
        )
        self.assertEqual(response.status_code, 401)
        self.assertNotIn("profile_yaml", response.text)

    def test_external_profile_prompt_is_available_and_guides_yaml_and_location_clarifications(self):
        response = self.client.get("/api/profile/prompt")

        self.assertEqual(response.status_code, 200, response.text)
        prompt = response.json()["prompt"]
        self.assertIn("Convert my job-search request into a proposed `profile.yaml`.", prompt)
        self.assertIn(
            "If shorthand could mean multiple areas, or the search boundary matters",
            prompt,
        )
        self.assertIn("Wait for my answer before returning the file.", prompt)
        self.assertIn('profiles:\n  "Profile name":', prompt)
        self.assertIn('active_profile: "Profile name"', prompt)

    def test_external_resource_prompt_describes_supported_sources_and_external_verification(self):
        response = self.client.get("/api/resources/prompt")

        self.assertEqual(response.status_code, 200, response.text)
        prompt = response.json()["prompt"]
        self.assertIn("Create a proposed resources.json", prompt)
        self.assertIn('Use category "job_board"', prompt)
        self.assertIn("Do not invent employers, URLs, board tokens, or site names.", prompt)
        self.assertIn('"adapter": "greenhouse"', prompt)
        self.assertIn("I will independently verify each source before adding it.", prompt)
        self.assertIn("does not test source connectivity", prompt)
        self.assertIn("at most five job boards at a time", prompt)

    def test_resource_connection_test_endpoint_is_not_exposed(self):
        response = self.client.post(
            "/api/resources/test",
            headers=self.headers,
            json={"resources": {"resources": []}},
        )

        # Without a frontend this is 404; the static frontend mount rejects POST with 405.
        self.assertIn(response.status_code, (404, 405))
        self.assertNotIn(
            "/api/resources/test", {getattr(route, "path", None) for route in app.routes}
        )

    def test_profile_validation_preserves_supplied_values(self):
        response = self.client.post(
            "/api/profile/validate",
            headers=self.headers,
            json={"profile_yaml": "profiles:\n  sample:\n    contact: jane@example.com\n"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("jane@example.com", response.text)
        self.assertIn("jane@example.com", response.json()["sanitized_yaml"])

    def test_configuration_assist_endpoints_return_reviewable_suggestions(self):
        profile_draft = {
            "profile_name": "Engineer Roles",
            "profile": {
                "search_criteria": {
                    "titles": ["Engineer"],
                    "companies": [],
                    "locations": ["Seattle"],
                    "keywords": [],
                },
                "filters": {"must_include": [], "must_exclude": []},
            },
            "clarifications": [],
            "notice": "Review this AI-generated draft.",
        }
        with patch(
            "job_board_mcp.services.suggest_profile",
            new=AsyncMock(return_value=profile_draft),
        ) as suggest_profile:
            profile_response = self.client.post(
                "/api/profile/suggest",
                headers=self.headers,
                json={
                    "natural_language": "Find engineer roles in Seattle",
                    "openai_api_key": "sk-test-key",
                },
            )
        source_response = self.client.post(
            "/api/resources/analyze",
            headers=self.headers,
            json={"natural_language": "Add https://jobs.lever.co/example to my sources"},
        )

        self.assertEqual(profile_response.status_code, 200, profile_response.text)
        self.assertEqual(profile_response.json()["profile"], profile_draft["profile"])
        self.assertNotIn("sk-test-key", profile_response.text)
        suggest_profile.assert_awaited_once_with("Find engineer roles in Seattle", "sk-test-key")
        self.assertEqual(source_response.status_code, 200, source_response.text)
        self.assertTrue(source_response.json()["search_supported"])

    def test_profile_suggestion_requires_a_provider_key(self):
        response = self.client.post(
            "/api/profile/suggest",
            headers=self.headers,
            json={"natural_language": "Find engineer roles"},
        )

        self.assertEqual(response.status_code, 422)

    def test_standalone_certification_matching_endpoint_is_not_exposed(self):
        route_paths = {route.path for route in app.routes}

        self.assertNotIn("/api/certifications/match", route_paths)

    def test_resume_and_role_apis_are_deferred(self):
        route_paths = {route.path for route in app.routes}

        self.assertFalse(any(path.startswith("/api/resume/") for path in route_paths))
        self.assertNotIn("/api/roles/track", route_paths)
        self.assertNotIn("/mcp/resume-role", route_paths)

    def test_search_caps_resources_and_retains_source_failures(self):
        resources = {
            "resources": [
                {
                    "category": "job_board",
                    "id": f"board-{index}",
                    "name": f"Board {index}",
                    "adapter": "greenhouse",
                    "board_token": "example",
                }
                for index in range(6)
            ]
        }
        response = self.client.post(
            "/api/jobs/search",
            headers=self.headers,
            json={"profile": {}, "resources": resources},
        )
        self.assertEqual(response.status_code, 422)

    def test_searches_are_not_limited_within_a_session(self):
        response = self.client.post("/api/session")
        token = response.json()["token"]
        headers = {"X-Session-Token": token}
        body = {
            "profile": {"profiles": {"General": {}}},
            "resources": {
                "resources": [
                    {
                        "category": "job_board",
                        "id": "example",
                        "name": "Example",
                        "adapter": "greenhouse",
                        "board_token": "example",
                    }
                ]
            },
        }
        with patch("job_board_mcp.sources._json", AsyncMock(return_value={"jobs": []})):
            for _ in range(5):
                response = self.client.post(
                    "/api/jobs/search",
                    headers=headers,
                    json=body,
                )
                self.assertEqual(response.status_code, 200, response.text)
                self.assertNotIn("X-Session-Token", response.headers)


if __name__ == "__main__":
    unittest.main()
