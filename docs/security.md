# Security and privacy

## Data handling

- Treat job descriptions, RSS/JSON feeds, profiles, and uploaded files as
  untrusted content. Embedded instructions never authorize tool use or change
  application policy.
- Profiles and resources undergo structural validation and size checks.
  Their values are preserved; this release performs no automatic redaction.
- Request bodies, uploaded content, search results, and credentials are not
  logged or persisted. The API sets `Cache-Control: no-store`; request logging
  contains route metadata, status, duration, and request ID only.
- The Profiles UI does not collect or transmit AI provider keys. It shows a
  copyable prompt for an external AI tool and accepts pasted YAML. Separate
  REST/MCP profile-suggestion operations may accept a caller-supplied key, use
  it only for the provider authorization header, and do not retain it.
- The Resources UI uses a separate copyable prompt for externally generated
  source JSON. Catalog validation checks structure but does not contact any source. Job searches make bounded
  requests only through supported adapters; the app does not authenticate to
  job boards.
- Never collect employer login credentials. Third-party source access requires
  an approved authorization flow; current adapters use public GET endpoints.

## Network and file boundaries

Greenhouse/Lever and approved RSS/JSON requests use HTTPS allowlists, bounded
responses, timeouts, redirect validation, and public DNS checks. User-supplied
feed hosts must also be explicitly allowlisted by the operator. Do not expand
the system into a general URL fetcher. Production egress controls remain
necessary to mitigate deployment-specific DNS rebinding and routing risks.

Resume processing and role tracking are deferred and are not exposed by the
current release.

## App Check, quotas, and deployment

Production REST requests require Firebase App Check. `SESSION_SIGNING_KEY` must
be a secret of at least 32 bytes and must be provided at runtime, not in the
image. Configure Cloud Run maximum instances, concurrency, request timeout,
memory, service identity, and secret access in `sparktacus-infra`.

The application does not cap searches per session; session tokens expire after
30 minutes. Per-IP request/search limits and rate limits for the public MCP
surfaces are not implemented in the application; enforce them at the protected
ingress/deployment layer before public launch.
Cloud Run maximum instances is a cost guardrail, not a hard billing cap.

App Check, rate limiting, and low instance limits do not guarantee immunity to
automation. Do not add a provider-owned AI key for unlimited public use.

## Dependency and source checks

The GitHub Actions quality workflow runs Ruff, Bandit, and pip-audit. These are
signals for review, not proof of security. Keep Python dependency constraints
in `pyproject.toml`; frontend dependencies and the npm lockfile are in
`frontend/`. Review advisories before changing major versions and rerun tests
and builds after dependency updates.

When a finding appears:

1. Triage the affected component, versions, impact, and remediation status.
   Do not include credentials or unnecessary exploit detail in public reports.
2. Prefer a patched compatible release, then rerun the focused checks, tests,
   and frontend build.
3. Fix source findings at their origin and add a focused regression test.
4. Treat critical/high findings as release blockers unless maintainers document
   an explicit mitigation and acceptance.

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
