"""Deferred resume and role business logic; restore dependencies before use."""

from __future__ import annotations

from typing import Any

from job_board_mcp.contracts import ContractError
from .privacy import redact_value
from job_board_mcp.resume_service import normalize_resume


class AIUnavailable(RuntimeError):
    """An optional provider-backed operation has no authorized provider."""


def format_resume(
    resume_content: dict[str, Any],
    format_options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    options = format_options or {}
    font_size = options.get("font_size", 10)
    if not isinstance(font_size, (int, float)) or not 8 <= font_size <= 12:
        raise ContractError("font_size must be between 8 and 12.")
    return {
        "resume_content": normalize_resume(resume_content),
        "format_options": {"font_size": font_size},
    }


def proofread_resume(_resume_content: dict[str, Any], _instructions: str) -> dict[str, Any]:
    raise AIUnavailable("Proofreading is disabled until an authorized AI provider is connected.")


def edit_resume(_resume_content: dict[str, Any], _requested_edits: str) -> dict[str, Any]:
    raise AIUnavailable("AI editing is disabled until an authorized AI provider is connected.")


def tailor_application_materials(
    _job_posting: str,
    sanitized_resume_content: dict[str, Any],
    _certification_inventory: list[dict[str, Any]],
) -> dict[str, Any]:
    normalize_resume(sanitized_resume_content)
    raise AIUnavailable(
        "AI tailoring is disabled until an authorized AI provider is connected."
    )


def track_role(role: dict[str, Any], status: str, notes: str = "") -> dict[str, Any]:
    allowed_statuses = {"interested", "applied", "interviewing", "offer", "declined"}
    if status not in allowed_statuses:
        raise ContractError(
            "Role status must be interested, applied, interviewing, offer, or declined."
        )
    sanitized, _redactions = redact_value({"role": role, "notes": notes})
    return {
        **sanitized,
        "status": status,
        "notice": "This role entry is returned to the caller and is not retained by the service.",
    }
