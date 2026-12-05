"""Single-process ASGI entry point for REST, MCP, and the bundled web client."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import firebase_admin
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from firebase_admin import app_check
from firebase_admin.exceptions import FirebaseError
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from starlette.staticfiles import StaticFiles

from . import services
from .contracts import MAX_PROFILE_BYTES, MAX_RESOURCES_BYTES, ContractError
from .mcp_api import create_job_search_mcp
from .profile_service import PROFILE_FILE_PROMPT, ProfileSuggestionError
from .sources import RESOURCE_FILE_PROMPT

logger = logging.getLogger("job_board_mcp.requests")
SESSION_TTL_SECONDS = 30 * 60
MAX_REQUEST_BYTES = max(MAX_PROFILE_BYTES, MAX_RESOURCES_BYTES)
APP_ENV = os.environ.get("APP_ENV", "development").lower()
APP_CHECK_REQUIRED = (
    os.environ.get("APP_CHECK_REQUIRED", str(APP_ENV == "production")).lower() == "true"
)
_configured_signing_key = os.environ.get("SESSION_SIGNING_KEY", "")
if APP_ENV == "production" and len(_configured_signing_key.encode()) < 32:
    raise RuntimeError("SESSION_SIGNING_KEY must contain at least 32 bytes in production.")
_SESSION_SIGNING_KEY = (
    _configured_signing_key.encode() if _configured_signing_key else secrets.token_bytes(32)
)
FRONTEND_DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"


class APIModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProfileValidationRequest(APIModel):
    profile_yaml: str


class ResourcesValidationRequest(APIModel):
    resources: dict[str, Any]


class ConfigurationPromptRequest(APIModel):
    natural_language: str = Field(min_length=1, max_length=4096)


class ProfileSuggestionRequest(APIModel):
    natural_language: str = Field(min_length=1, max_length=4096)
    openai_api_key: SecretStr = Field(min_length=1, max_length=512)


class SearchRequest(APIModel):
    profile: dict[str, Any] = Field(default_factory=dict)
    resources: dict[str, Any]
    profile_name: str | None = None
    web_discovery: bool = False


class FilterExplanationRequest(APIModel):
    search_results: list[dict[str, Any]]
    profile: dict[str, Any]
    profile_name: str | None = None


class RequestSizeLimitMiddleware:
    """Bound all request bodies before FastAPI parses them."""

    def __init__(self, application: Any) -> None:
        self.application = application

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.application(scope, receive, send)
            return
        headers = dict(scope.get("headers", []))
        content_length = headers.get(b"content-length")
        if content_length:
            if not content_length.isdigit() or int(content_length) > MAX_REQUEST_BYTES:
                response = JSONResponse(
                    status_code=413,
                    content={"detail": "Request exceeds the configured size limit."},
                )
                await response(scope, receive, send)
                return
        total = 0

        async def limited_receive() -> dict[str, Any]:
            nonlocal total
            message = await receive()
            if message["type"] == "http.request":
                total += len(message.get("body", b""))
                if total > MAX_REQUEST_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail="Request exceeds the configured size limit.",
                    )
            return message

        await self.application(scope, limited_receive, send)


job_search_mcp = create_job_search_mcp()
job_search_asgi = job_search_mcp.streamable_http_app()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    async with job_search_mcp.session_manager.run():
        yield


app = FastAPI(
    title="SPARKTACUS Job Aggregator",
    docs_url=None if APP_ENV == "production" else "/api/docs",
    openapi_url=None if APP_ENV == "production" else "/api/openapi.json",
    lifespan=lifespan,
)

allowed_origins = [
    origin.strip()
    for origin in os.environ.get("CORS_ALLOWED_ORIGINS", "http://localhost:5173").split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Firebase-AppCheck", "X-Session-Token"],
    max_age=300,
)
app.add_middleware(RequestSizeLimitMiddleware)


@app.middleware("http")
async def request_metadata_middleware(request: Request, call_next: Any) -> Response:
    request_id = request.headers.get("X-Cloud-Trace-Context", "").split("/", 1)[0]
    if not request_id or len(request_id) > 128:
        request_id = secrets.token_hex(16)
    started = time.monotonic()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Request-ID"] = request_id
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self' https://www.gstatic.com/recaptcha/ https://www.google.com/recaptcha/; "
            "connect-src 'self' https://www.google.com/recaptcha/ "
            "https://firebaseappcheck.googleapis.com; "
            "frame-src https://www.google.com/recaptcha/ https://recaptcha.google.com/recaptcha/; "
            "object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
        )
        return response
    finally:
        route = request.scope.get("route")
        route_name = getattr(route, "name", None) or "unmatched"
        logger.info(
            "request_complete",
            extra={
                "request_id": request_id,
                "duration_ms": round((time.monotonic() - started) * 1000),
                "status_code": status_code,
                "route": route_name,
            },
        )


@app.exception_handler(RequestValidationError)
async def request_validation_error_handler(
    _request: Request,
    _exc: RequestValidationError,
) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={"detail": "Request did not match the endpoint schema."},
    )


@app.exception_handler(ContractError)
async def contract_error_handler(_request: Request, exc: ContractError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


def _check_app_check(request: Request) -> None:
    if not APP_CHECK_REQUIRED:
        return
    token = request.headers.get("X-Firebase-AppCheck", "")
    if not token:
        raise HTTPException(status_code=401, detail="A valid App Check token is required.")
    try:
        try:
            firebase_app = firebase_admin.get_app()
        except ValueError:
            firebase_app = firebase_admin.initialize_app()
        app_check.verify_token(token, app=firebase_app)
    except FirebaseError as exc:
        logger.info("app_check_rejected", extra={"reason": type(exc).__name__})
        raise HTTPException(
            status_code=401, detail="A valid App Check token is required."
        ) from None


def _decode_session_token(token: str) -> dict[str, Any] | None:
    try:
        encoded, signature = token.split(".", 1)
        expected = hmac.new(_SESSION_SIGNING_KEY, encoded.encode(), hashlib.sha256).digest()
        received = base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))
        if not hmac.compare_digest(expected, received):
            return None
        payload = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
        if not isinstance(payload, dict) or int(payload.get("exp", 0)) <= int(time.time()):
            return None
        return payload
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


def _sign_session_claims(payload: dict[str, Any]) -> str:
    encoded = (
        base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode())
        .decode()
        .rstrip("=")
    )
    signature = hmac.new(_SESSION_SIGNING_KEY, encoded.encode(), hashlib.sha256).digest()
    return encoded + "." + base64.urlsafe_b64encode(signature).decode().rstrip("=")


def _issue_session_token() -> dict[str, Any]:
    expires_at = int(time.time()) + SESSION_TTL_SECONDS
    token = _sign_session_claims({"sid": secrets.token_urlsafe(18), "exp": expires_at})
    return {
        "token": token,
        "expires_at": expires_at,
        "expires_in": SESSION_TTL_SECONDS,
    }


def _consume_session_quota(
    claims: dict[str, Any],
    key: str,
    limit: int,
    response: Response,
) -> None:
    used = claims.get(key, 0)
    if not isinstance(used, int) or used >= limit:
        raise HTTPException(status_code=429, detail="This session has reached its request limit.")
    updated = {**claims, key: used + 1}
    response.headers["X-Session-Token"] = _sign_session_claims(updated)


def _require_session(request: Request) -> dict[str, Any]:
    token = request.headers.get("X-Session-Token", "")
    claims = _decode_session_token(token)
    if claims is None:
        raise HTTPException(status_code=401, detail="Session expired; start a new session.")
    return claims


SESSION_CLAIMS_DEPENDENCY = Depends(_require_session)


def _api_dependencies() -> list[Any]:
    return [Depends(_check_app_check), Depends(_require_session)]


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/session", dependencies=[Depends(_check_app_check)])
async def start_session() -> dict[str, Any]:
    return _issue_session_token()


@app.get("/api/profile/prompt", dependencies=[Depends(_check_app_check)])
async def profile_file_prompt_endpoint() -> dict[str, str]:
    return {"prompt": PROFILE_FILE_PROMPT}


@app.get("/api/resources/prompt", dependencies=[Depends(_check_app_check)])
async def resource_file_prompt_endpoint() -> dict[str, str]:
    return {"prompt": RESOURCE_FILE_PROMPT}


@app.post("/api/profile/validate", dependencies=_api_dependencies())
async def validate_profile_endpoint(body: ProfileValidationRequest) -> dict[str, Any]:
    return services.validate_profile(body.profile_yaml)


@app.post("/api/profile/suggest", dependencies=_api_dependencies())
async def suggest_profile_endpoint(
    body: ProfileSuggestionRequest,
    response: Response,
    claims: dict[str, Any] = SESSION_CLAIMS_DEPENDENCY,
) -> dict[str, Any]:
    try:
        result = await services.suggest_profile(
            body.natural_language,
            body.openai_api_key.get_secret_value(),
        )
        _consume_session_quota(claims, "ai_operations", 5, response)
        return result
    except ProfileSuggestionError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/resources/validate", dependencies=_api_dependencies())
async def validate_resources_endpoint(body: ResourcesValidationRequest) -> dict[str, Any]:
    return services.validate_resources(body.resources)


@app.post("/api/resources/analyze", dependencies=_api_dependencies())
async def analyze_job_source_endpoint(body: ConfigurationPromptRequest) -> dict[str, Any]:
    return services.analyze_job_source(body.natural_language)


@app.post("/api/jobs/search", dependencies=_api_dependencies())
async def search_endpoint(
    body: SearchRequest,
) -> dict[str, Any]:
    profile = body.profile
    if "profiles" in profile:
        from .contracts import select_profile

        _selected_name, profile = select_profile(profile, body.profile_name)
    return await services.search(profile, body.resources, web_discovery=body.web_discovery)


@app.post("/api/jobs/explain-filters", dependencies=_api_dependencies())
async def explain_filters_endpoint(body: FilterExplanationRequest) -> dict[str, Any]:
    profile = body.profile
    if "profiles" in profile:
        from .contracts import select_profile

        _selected_name, profile = select_profile(profile, body.profile_name)
    return services.explain_filter_counts(body.search_results, profile)


app.mount("/mcp/job-search", job_search_asgi, name="job-search-mcp")
if FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
else:

    @app.get("/")
    async def root() -> dict[str, str]:
        return {"name": "SPARKTACUS Job Aggregator", "status": "frontend build unavailable"}
