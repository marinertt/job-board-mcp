"""Shared request-scoped business logic for REST and MCP transports."""

from __future__ import annotations

import json
from typing import Any

import yaml

from .contracts import (
    ContractError,
    select_profile,
    validate_profile_yaml,
    validate_resources_json,
)
from .profile_service import suggest_profile_from_text
from .search_service import _profile_filter_reasons
from .search_service import search_jobs as discover_jobs
from .sources import analyze_job_source_request


async def suggest_profile(natural_language: str, openai_api_key: str) -> dict[str, Any]:
    return await suggest_profile_from_text(natural_language, openai_api_key)


def analyze_job_source(natural_language: str) -> dict[str, Any]:
    return analyze_job_source_request(natural_language)


def validate_profile(profile_yaml: str) -> dict[str, Any]:
    parsed = validate_profile_yaml(profile_yaml)
    return {
        "valid": True,
        "profile": parsed,
        "sanitized_yaml": yaml.safe_dump(parsed, sort_keys=False, allow_unicode=True),
    }


def validate_resources(resources: dict[str, Any] | str) -> dict[str, Any]:
    raw = resources if isinstance(resources, str) else json.dumps(resources)
    parsed = validate_resources_json(raw)
    return {"valid": True, "resources": parsed}


def _selected_profile(profile: dict[str, Any]) -> dict[str, Any]:
    if "profiles" not in profile:
        if not isinstance(profile, dict):
            raise ContractError("Profile must be an object.")
        return dict(profile)
    _, selected = select_profile(profile)
    if not isinstance(selected, dict):
        raise ContractError("Selected profile must be an object.")
    return dict(selected)


async def search(
    profile: dict[str, Any],
    resources: dict[str, Any] | list[dict[str, Any]],
    web_discovery: bool = False,
) -> dict[str, Any]:
    selected = _selected_profile(profile)
    if isinstance(resources, dict):
        validated = validate_resources(resources)
        entries = validated["resources"]["resources"]
    else:
        validated = validate_resources({"resources": resources})
        entries = validated["resources"]["resources"]
    return await discover_jobs(selected, entries, web_discovery=web_discovery)


def explain_filter_counts(
    search_results: list[dict[str, Any]],
    profile: dict[str, Any],
) -> dict[str, Any]:
    """Apply deterministic filters while retaining excluded entries and reasons."""
    selected = _selected_profile(profile)
    excluded_by_reason: dict[str, int] = {}
    passed = 0
    needs_review = 0
    annotated: list[dict[str, Any]] = []
    seen: set[str] = set()
    duplicates = 0
    for source_result in search_results:
        if not isinstance(source_result, dict):
            continue
        result = dict(source_result)
        url = str(result.get("url") or "")
        if url and url in seen:
            duplicates += 1
            continue
        if url:
            seen.add(url)
        reasons = _profile_filter_reasons(result, selected)
        result["exclusion_reasons"] = reasons
        if reasons:
            result["filter_status"] = "excluded"
            for reason in reasons:
                excluded_by_reason[reason] = excluded_by_reason.get(reason, 0) + 1
        elif not result.get("location") or result.get("location") == "Unknown":
            result["filter_status"] = "review"
            needs_review += 1
        else:
            result["filter_status"] = "passed"
            passed += 1
        annotated.append(result)
    return {
        "results": annotated,
        "counts": {
            "raw": len(search_results),
            "duplicates": duplicates,
            "excluded_by_reason": excluded_by_reason,
            "passed": passed,
            "needs_review": needs_review,
        },
    }
