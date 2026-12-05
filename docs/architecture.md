# Architecture

The deployed service is stateless with respect to user content. The browser
owns the working session; the Python service receives each request's complete
validated inputs and returns structured data or response bytes.

```mermaid
flowchart LR
  Browser["React + TypeScript<br/>tab memory"] -->|REST / JSON| API["Python FastAPI<br/>single Cloud Run service"]
  Browser -->|Streamable HTTP| JobMCP["Job Search MCP"]
  API --> Logic["Shared request-scoped services"]
  JobMCP --> Logic
  Logic --> Boards["Approved Greenhouse / Lever / feed sources"]
```

The Docker image contains both the Python application and production React
build. Firebase Hosting is not part of this deployment model.

## Trust and data boundaries

| Component | State/role |
|---|---|
| Browser | Holds profile, resource catalog, results, and 30-minute timer in tab memory |
| REST API | Validates bounded profile/resource requests and shares service logic with MCP |
| MCP surfaces | Accept validated structured data only; never accept document bytes or retain workflows |
| Adapters | Make bounded HTTPS GET requests to approved hosts; never submit applications |
| Cloud Run | Stateless, scales to zero, low maximum instance count; no user-content database or object store |

No profile, resource, search result, or request content is written to a
database, Cloud Storage, persistent disk, browser localStorage/IndexedDB, task
queue, or logs. Request bodies are excluded from request logging.

## Request flows

1. The browser starts a signed, short-lived working session and supplies
   validated input with each REST or MCP operation.
2. Profile and resource data are validated on both sides. Search requests
   query at most five configured sources, cap results per source, deduplicate,
   apply deterministic filters, and retain counts and source failures.
3. Session expiry or tab closure clears volatile results. The user can
   explicitly download reusable profile/resource files before expiry.

The API is request-scoped: Cloud Run instance memory, affinity, and local files
are not used to preserve state. The signed session token carries a search
counter for the normal browser flow, but is replayable without shared
anti-replay state. Per-IP and public MCP throttling must be enforced at the
deployment layer.

## Current service capabilities

| Surface | Tools/operations |
|---|---|
| Job Search MCP | `validate_profile`, `suggest_profile_from_text`, `analyze_job_source`, `search_jobs`, `explain_filter_counts` |
| REST | Session, profile/resource validation and suggestions, source analysis, search/filter explanations |

Resume processing and role tracking are deferred to a later release; no related
REST routes, MCP tools, or UI are shipped now. Profile drafting is available
with a user-supplied OpenAI API key. Deterministic search does not require AI.

Natural-language profile and source inputs produce drafts only; the user must
review and explicitly accept before updating the in-memory configuration.
Profile drafting uses a dedicated system prompt and a user-supplied OpenAI key;
the key is forwarded only as authorization and not retained. Profile drafts
separate general search criteria from include/exclude filters. Source analysis
never probes arbitrary websites or attempts sign-in. Unknown or login-required
sources can be retained only as manual links. Certification inventories are
held inside each named profile rather than in a separate panel or file.

See [`tech_spec.md`](../tech_spec.md) for all contracts and limits.

## Free public HTTP retrieval

Run Search uses no paid discovery provider. GlobalJobs (`globaljobs`) and Built In
(`builtin_jobs`) from the source catalog are normalized to `public_http` resources.
Their fixed public RSS/HTML endpoints require no API keys. Other catalog entries
retain their connection requirements as references. Direct Greenhouse/Lever and
approved feeds continue to work. Each source is capped at 25 listings before
filtering; results are not exhaustive or proof of application availability.

The adapters check robots rules, validate public DNS and redirects, and bound
response size and request duration. No login or access-control workaround is used.
Paid `web_discovery: true` requests are rejected before network activity.
Behave `@live_public` checks both real public sources without credentials.
