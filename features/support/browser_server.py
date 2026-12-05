"""Isolated browser-test server: real REST/services, deterministic ATS transport."""

import sys

import uvicorn

from job_board_mcp import sources
from job_board_mcp.web import app


async def fixture_board_json(url):
    expected = "https://boards-api.greenhouse.io/v1/boards/browser-fixture/jobs?content=true"
    if url != expected:
        raise AssertionError(f"Unexpected browser-test provider request: {url}")
    return {
        "jobs": [
            {
                "id": 123,
                "internal_job_id": 456,
                "title": "Data Engineer",
                "location": {"name": "Remote"},
                "absolute_url": "https://job-boards.greenhouse.io/browser-fixture/jobs/123",
                "content": "Python and SQL",
            }
        ]
    }


async def fixture_public_source(resource):
    return [
        {
            "title": "Catalog Data Engineer",
            "company": "Example",
            "location": "Remote",
            "url": "https://builtin.com/job/catalog-data-engineer/123456",
            "description": "Python",
            "posting_date": "Unknown",
        }
    ]


if __name__ == "__main__":
    import job_board_mcp.search_service as search_service

    sources._json = fixture_board_json
    search_service.search_public_source = fixture_public_source
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
