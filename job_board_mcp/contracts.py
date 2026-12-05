"""Stateless request validation for profiles and user-controlled resources."""

from __future__ import annotations

import json
from typing import Any

import yaml
from yaml.events import AliasEvent

MAX_PROFILE_BYTES = 64 * 1024
MAX_RESOURCES_BYTES = 2 * 1024 * 1024
MAX_RESOURCES = 50
MAX_RESOURCE_BYTES = 512 * 1024
RESOURCE_CATEGORIES = {"job_board", "other"}
SUPPORTED_ADAPTERS = {"greenhouse", "lever", "rss", "json", "public_http"}


class ContractError(ValueError):
    """A bounded request payload does not match the public file contract."""


def _validate_profile_shape(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ContractError("Profile YAML must contain a mapping.")
    profiles = value.get("profiles")
    if isinstance(profiles, dict):
        if not profiles or not all(isinstance(item, dict) for item in profiles.values()):
            raise ContractError("profiles must map names to profile objects.")
    elif isinstance(profiles, list):
        if not profiles or not all(
            isinstance(item, dict) and isinstance(item.get("name"), str) for item in profiles
        ):
            raise ContractError("profiles must be a non-empty list of named profile objects.")
    else:
        raise ContractError("Profile YAML must contain a profiles mapping or list.")
    profile_items = profiles.values() if isinstance(profiles, dict) else profiles
    for profile in profile_items:
        search_criteria = profile.get("search_criteria", {})
        filters = profile.get("filters", {})
        if "search_criteria" in profile or "filters" in profile:
            if not isinstance(search_criteria, dict) or not isinstance(filters, dict):
                raise ContractError(
                    "Each profile must define search_criteria and filters together."
                )
            profile["search_criteria"] = search_criteria
            profile["filters"] = filters
            for field in ("titles", "companies", "locations", "keywords"):
                values = search_criteria.setdefault(field, [])
                if (
                    not isinstance(values, list)
                    or len(values) > 20
                    or any(
                        not isinstance(value, str) or not value.strip() or len(value) > 160
                        for value in values
                    )
                ):
                    raise ContractError(
                        f"Profile search_criteria.{field} must be a list of up to 20 strings."
                    )
            for field in ("must_include", "must_exclude"):
                values = filters.setdefault(field, [])
                if (
                    not isinstance(values, list)
                    or len(values) > 20
                    or any(
                        not isinstance(value, str) or not value.strip() or len(value) > 160
                        for value in values
                    )
                ):
                    raise ContractError(
                        f"Profile filters.{field} must be a list of up to 20 strings."
                    )
        certifications = profile.get("certifications", [])
        if not isinstance(certifications, list) or len(certifications) > 100:
            raise ContractError(
                "Each profile's certifications must be a list of at most 100 items."
            )
        for certification in certifications:
            if isinstance(certification, str) and certification.strip():
                continue
            if (
                not isinstance(certification, dict)
                or not isinstance(certification.get("name"), str)
                or not certification["name"].strip()
            ):
                raise ContractError(
                    "Each profile certification must be a non-empty name or an object with a name."
                )
    return value


def validate_profile_yaml(raw: str) -> dict[str, Any]:
    """Parse bounded safe YAML, validate its profile registry, and preserve values."""
    if len(raw.encode("utf-8")) > MAX_PROFILE_BYTES:
        raise ContractError("Profile YAML exceeds the 64 KiB limit.")
    if not raw.strip():
        return {"profiles": {"Everything": {}}, "active_profile": "Everything"}
    try:
        if any(isinstance(event, AliasEvent) for event in yaml.parse(raw)):
            raise ContractError("YAML aliases are not supported.")
        parsed = yaml.safe_load(raw)
    except (yaml.YAMLError, UnicodeError) as exc:
        raise ContractError("Profile YAML is invalid or uses unsupported YAML features.") from exc
    valid = _validate_profile_shape(parsed)
    return valid


def select_profile(document: dict[str, Any], name: str | None = None) -> tuple[str, dict[str, Any]]:
    profiles = document["profiles"]
    if isinstance(profiles, dict):
        selected_name = name or str(document.get("active_profile") or next(iter(profiles)))
        profile = profiles.get(selected_name)
    else:
        selected = next(
            (item for item in profiles if item.get("name") == name),
            profiles[0] if name is None else None,
        )
        selected_name = str(selected.get("name", "")) if selected else ""
        profile = selected
    if not isinstance(profile, dict):
        raise ContractError(f"Unknown profile: {name or ''}".rstrip())
    return selected_name, profile


def _connection_profile_resource(profile: dict[str, Any]) -> dict[str, Any]:
    """Keep catalog metadata without treating API templates as executable boards."""
    connector = str(profile.get("connector_type", ""))
    source_id = str(profile.get("source_id") or profile.get("name") or "unknown")
    if source_id in {"globaljobs", "builtin_jobs"}:
        return {
            **profile,
            "id": source_id,
            "source_category": profile.get("category"),
            "category": "job_board",
            "adapter": "public_http",
            "connection_status": "Free public HTTP retrieval; no API key required.",
        }
    if profile.get("adapter") in SUPPORTED_ADAPTERS:
        return {
            **profile,
            "id": source_id,
            "source_category": profile.get("category"),
            "category": "job_board",
        }
    if source_id in {"greenhouse_public_job_board", "lever_public_postings"}:
        status = "Add an employer board token to enable this API."
    elif connector == "hosted_mcp_streamable_http":
        status = "Requires an MCP source adapter; not connected."
    elif source_id == "usajobs_api":
        status = "Requires a USAJOBS adapter and operator API key; not connected."
    elif source_id == "reliefweb_jobs_api":
        status = "Requires a ReliefWeb adapter and approved appname; not connected."
    elif connector == "public_api":
        status = "Requires a supported adapter and a specific employer board; not connected."
    else:
        status = "Open this source manually; automated search is not configured."
    return {
        **profile,
        "id": source_id,
        "source_category": profile.get("category"),
        "category": "other",
        "connection_status": status,
    }


def validate_resources_json(raw: str | bytes) -> dict[str, Any]:
    """Validate a flexible resource catalog while enforcing bounded known fields."""
    encoded = raw.encode("utf-8") if isinstance(raw, str) else raw
    if len(encoded) > MAX_RESOURCES_BYTES:
        raise ContractError("resources.json exceeds the 2 MiB limit.")
    try:
        parsed = json.loads(encoded)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ContractError("resources.json is not valid JSON.") from exc
    if (
        isinstance(parsed, dict)
        and "resources" not in parsed
        and isinstance(parsed.get("profiles"), list)
    ):
        if len(parsed["profiles"]) > MAX_RESOURCES:
            raise ContractError("A source catalog may contain at most 50 profiles.")
        if not all(isinstance(profile, dict) for profile in parsed["profiles"]):
            raise ContractError("Each source profile must be a JSON object.")
        parsed = {
            **{key: value for key, value in parsed.items() if key != "profiles"},
            "resources": [_connection_profile_resource(profile) for profile in parsed["profiles"]],
        }
    if not isinstance(parsed, dict) or not isinstance(parsed.get("resources"), list):
        raise ContractError("resources.json must contain a resources array.")
    resources = parsed["resources"]
    if len(resources) > MAX_RESOURCES:
        raise ContractError("resources.json may contain at most 50 resources.")
    for resource in resources:
        if not isinstance(resource, dict):
            raise ContractError("Each resource must be a JSON object.")
        if resource.get("category") not in RESOURCE_CATEGORIES:
            raise ContractError("Each resource category must be job_board or other.")
        if len(json.dumps(resource, ensure_ascii=False).encode("utf-8")) > MAX_RESOURCE_BYTES:
            raise ContractError("A resource exceeds the 512 KiB limit.")
        if resource["category"] == "job_board":
            adapter = resource.get("adapter")
            if adapter not in SUPPORTED_ADAPTERS:
                raise ContractError("Job-board resource uses an unsupported adapter.")
            if not isinstance(resource.get("name"), str) or not resource["name"].strip():
                raise ContractError("Job-board resources require a source name.")
    return parsed
