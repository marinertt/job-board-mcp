"""Request-scoped job discovery, sanitization, deduplication, and filtering."""

from __future__ import annotations

import html
import ipaddress
import os
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
from defusedxml import ElementTree

from .contracts import ContractError
from .public_http import search_public_source
from .sources import SourceUnavailable, safe_get, search_source

MAX_BOARDS = 5
MAX_RESULTS_PER_BOARD = 25
_TAG = re.compile(r"<[^>]*>")


def _feed_host_allowlist() -> frozenset[str]:
    configured = os.environ.get("APPROVED_FEED_HOSTS", "")
    return frozenset(host.strip().lower() for host in configured.split(",") if host.strip())


def _safe_link(value: object) -> str:
    if not isinstance(value, str):
        return ""
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return ""
    try:
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or port not in (None, 443)
        ):
            return ""
        ipaddress.ip_address(parsed.hostname)
        return ""
    except ValueError:
        return value


def _clean_description(value: object) -> str:
    return html.unescape(_TAG.sub(" ", str(value or ""))).strip()


def _record(
    *,
    source_id: str,
    source_name: str,
    title: object,
    company: object,
    location: object,
    url: object,
    description: object,
    posting_date: object = "",
) -> dict[str, object] | None:
    safe_url = _safe_link(url)
    if not safe_url:
        return None
    record = {
        "source_id": source_id,
        "source": source_name,
        "title": str(title or "Unknown"),
        "company": str(company or source_name),
        "location": str(location or "Unknown"),
        "url": safe_url,
        "description": _clean_description(description),
        "posting_date": str(posting_date or "Unknown"),
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
    }
    return record


def _resource_to_adapter(resource: dict[str, object]) -> dict[str, object]:
    adapter = str(resource.get("adapter", ""))
    board = resource.get("board_token") or resource.get("board") or resource.get("site")
    return {
        "id": str(resource.get("id") or resource.get("name") or adapter),
        "name": str(resource.get("name") or resource.get("company") or adapter),
        "company": str(resource.get("company") or resource.get("name") or adapter),
        "adapter": adapter,
        "board": board,
        "enabled": True,
        "region": resource.get("region"),
    }


def _normalize_location(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value).casefold()).strip()


def _location_matches(configured: object, actual: object) -> bool:
    wanted = _normalize_location(configured)
    found = _normalize_location(actual)
    return bool(wanted and wanted in found)


async def _search_feed(resource: dict[str, object]) -> list[dict[str, object]]:
    allowed_hosts = _feed_host_allowlist()
    declared_host = str(resource.get("approved_host") or "").lower()
    if not declared_host or declared_host not in allowed_hosts:
        raise ContractError("The feed host is not in the operator-approved host list.")
    if resource.get("publisher_permits_reuse") is not True:
        raise ContractError("Publisher reuse permission is required for this feed.")
    if not resource.get("attribution_url"):
        raise ContractError("The feed requires an attribution/link-back URL.")
    feed_url = str(resource.get("feed_url") or "")
    parsed = urlsplit(feed_url)
    if parsed.hostname != declared_host:
        raise ContractError("The feed URL must use its exact approved host.")

    response = await safe_get(feed_url, allowed_hosts={declared_host})
    if response.status_code != 200:
        raise SourceUnavailable(f"Approved feed returned HTTP {response.status_code}.")

    source_id = str(resource.get("id") or resource.get("name") or declared_host)
    source_name = str(resource.get("name") or declared_host)
    company = str(resource.get("company") or source_name)
    output: list[dict[str, object]] = []
    if resource.get("adapter") == "json":
        try:
            payload = response.json()
        except ValueError as exc:
            raise SourceUnavailable("Approved JSON feed did not contain valid JSON.") from exc
        items = payload.get("items") if isinstance(payload, dict) else payload
        if not isinstance(items, list):
            raise SourceUnavailable("Approved JSON feed must contain an items array.")
        for item in items[:MAX_RESULTS_PER_BOARD]:
            if not isinstance(item, dict):
                continue
            record = _record(
                source_id=source_id,
                source_name=source_name,
                title=item.get("title"),
                company=item.get("company") or company,
                location=item.get("location"),
                url=item.get("url") or item.get("external_url"),
                description=item.get("content_text")
                or item.get("summary")
                or item.get("content_html"),
                posting_date=item.get("date_published"),
            )
            if record:
                output.append(record)
        return output

    try:
        root = ElementTree.fromstring(response.content)
    except ElementTree.ParseError as exc:
        raise SourceUnavailable("Approved RSS feed could not be parsed.") from exc
    entries = root.findall(".//item") or root.findall(".//{*}entry")
    for item in entries[:MAX_RESULTS_PER_BOARD]:
        title = item.findtext("title") or item.findtext("{*}title")
        link_element = item.find("link")
        link = (
            (link_element.get("href") if link_element is not None else None)
            or (link_element.text if link_element is not None else None)
            or item.findtext("link")
            or item.findtext("{*}link")
        )
        description = (
            item.findtext("description")
            or item.findtext("{*}summary")
            or item.findtext("{*}content")
            or ""
        )
        record = _record(
            source_id=source_id,
            source_name=source_name,
            title=title,
            company=company,
            location=item.findtext("location") or item.findtext("{*}location"),
            url=link,
            description=description,
            posting_date=item.findtext("pubDate") or item.findtext("{*}published"),
        )
        if record:
            output.append(record)
    return output


async def _search_resource(resource: dict[str, object]) -> list[dict[str, object]]:
    adapter = str(resource["adapter"])
    if adapter == "public_http":
        jobs = await search_public_source(resource)
        results = []
        for job in jobs[:MAX_RESULTS_PER_BOARD]:
            record = _record(
                source_id=str(resource.get("id") or resource.get("source_id")),
                source_name=str(resource.get("name") or "Public source"),
                **job,
            )
            if record:
                record["discovery_method"] = "public_http"
                record["evidence_url"] = record["url"]
                record["verification_status"] = "Public listing; application status unverified"
                results.append(record)
        return results
    if adapter in {"greenhouse", "lever"}:
        hits = await search_source(_resource_to_adapter(resource))
        records = []
        for hit in hits[:MAX_RESULTS_PER_BOARD]:
            records.append(
                _record(
                    source_id=hit.source_id,
                    source_name=str(resource.get("name") or hit.source_id),
                    title=hit.title,
                    company=hit.company,
                    location=hit.location,
                    url=hit.url,
                    description=hit.description,
                    posting_date=hit.posting_date,
                )
            )
        return [record for record in records if record is not None]
    return await _search_feed(resource)


def _profile_filter_reasons(job: dict[str, object], profile: dict[str, object]) -> list[str]:
    reasons: list[str] = []
    text = " ".join(
        str(job.get(key) or "") for key in ("title", "company", "location", "description")
    ).casefold()
    search_criteria = profile.get("search_criteria")
    filters = profile.get("filters", {})
    if isinstance(search_criteria, dict):
        title_terms = search_criteria.get("titles", [])
        company_terms = search_criteria.get("companies", [])
        keyword_terms = search_criteria.get("keywords", [])
        locations = search_criteria.get("locations", [])
        if isinstance(title_terms, list) and title_terms:
            title = str(job.get("title") or "").casefold()
            if not any(
                str(term).strip().casefold() in title for term in title_terms if str(term).strip()
            ):
                reasons.append("No configured title matched")
        if isinstance(company_terms, list) and company_terms:
            company = str(job.get("company") or "").casefold()
            if not any(
                str(term).strip().casefold() in company
                for term in company_terms
                if str(term).strip()
            ):
                reasons.append("No configured company matched")
        if isinstance(keyword_terms, list) and keyword_terms:
            if not any(
                str(term).strip().casefold() in text for term in keyword_terms if str(term).strip()
            ):
                reasons.append("No configured keyword matched")
    else:
        include = profile.get("include_keywords", profile.get("keywords", []))
        exclude = profile.get("exclude_keywords", [])
        locations = profile.get("locations", [])
        if isinstance(include, list) and include:
            terms = [str(term).strip().casefold() for term in include if str(term).strip()]
            if terms and not any(term in text for term in terms):
                reasons.append("No configured include keyword matched")
        if isinstance(exclude, list):
            for term in exclude:
                normalized = str(term).strip()
                if normalized and normalized.casefold() in text:
                    reasons.append(f"Excluded keyword: {normalized}")

    if isinstance(locations, list) and locations:
        job_location = str(job.get("location") or "")
        if (
            job_location
            and job_location.casefold() != "unknown"
            and not any(_location_matches(location, job_location) for location in locations)
        ):
            reasons.append("Location does not match configured locations")
    if isinstance(search_criteria, dict) and isinstance(filters, dict):
        required_conditions = filters.get("must_include", [])
        if isinstance(required_conditions, list):
            for condition in required_conditions:
                normalized = str(condition).strip()
                if normalized and normalized.casefold() not in text:
                    reasons.append(f"Required condition not found: {normalized}")
        excluded_conditions = filters.get("must_exclude", [])
        if isinstance(excluded_conditions, list):
            for condition in excluded_conditions:
                normalized = str(condition).strip()
                if normalized and normalized.casefold() in text:
                    reasons.append(f"Excluded condition: {normalized}")
    return reasons


async def search_jobs(
    profile: dict[str, object],
    resources: list[dict[str, object]],
    web_discovery: bool = False,
) -> dict[str, object]:
    """Search up to five explicitly configured sources and return audit counts."""
    boards = [item for item in resources if item.get("category") == "job_board"]
    if web_discovery:
        raise ContractError("Paid web discovery is disabled. Use the free public source adapters.")
    if not boards:
        raise ContractError(
            "No searchable job sources are configured. This catalog contains source references. "
            "Use GlobalJobs or Built In from the catalog, an employer board, or an approved feed."
        )
    if len(boards) > MAX_BOARDS:
        raise ContractError("A search may use at most five job-board resources.")
    raw_results: list[dict[str, object]] = []
    errors: list[dict[str, str]] = []
    for resource in boards:
        source_id = str(resource.get("id") or resource.get("name") or "unknown")
        try:
            results = await _search_resource(resource)
        except (ContractError, SourceUnavailable, httpx.HTTPError, OSError) as exc:
            errors.append(
                {
                    "source_id": source_id,
                    "message": str(exc)
                    if isinstance(exc, SourceUnavailable)
                    else "Source search failed; this source has no confirmed result count.",
                }
            )
            continue
        raw_results.extend(results[:MAX_RESULTS_PER_BOARD])

    deduplicated: list[dict[str, object]] = []
    seen_urls: set[str] = set()
    for result in raw_results:
        url = str(result["url"])
        if url in seen_urls:
            continue
        seen_urls.add(url)
        deduplicated.append(result)

    excluded_by_reason: dict[str, int] = {}
    passed = 0
    needs_review = 0
    for result in deduplicated:
        reasons = _profile_filter_reasons(result, profile)
        if reasons:
            result["filter_status"] = "excluded"
            result["exclusion_reasons"] = reasons
            for reason in reasons:
                excluded_by_reason[reason] = excluded_by_reason.get(reason, 0) + 1
        elif not result.get("location") or result.get("location") == "Unknown":
            result["filter_status"] = "review"
            result["exclusion_reasons"] = []
            needs_review += 1
        else:
            result["filter_status"] = "passed"
            result["exclusion_reasons"] = []
            passed += 1

    return {
        "complete": not errors,
        "raw_results": raw_results,
        "results": deduplicated,
        "source_errors": errors,
        "counts": {
            "raw": len(raw_results),
            "duplicates": len(raw_results) - len(deduplicated),
            "excluded_by_reason": excluded_by_reason,
            "passed": passed,
            "needs_review": needs_review,
        },
    }
