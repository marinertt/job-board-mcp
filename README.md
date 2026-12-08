# SPARKTACUS Job Aggregator

A privacy-first job-search workbench packaged as **one Docker image**. A Python
Cloud Run service serves the React/TypeScript interface, REST endpoints, and
the Job Search MCP surface. User profiles and search results are not persisted
by the service.

The project is an early demonstrator, not a production-ready public service.
Review the limitations below and configure the deployment controls in
[`tech_spec.md`](./tech_spec.md) before exposing it publicly.

## Interface tabs

- **What this is:** project overview and specific examples of AI-assisted specification,
  design decisions, regression testing, pipeline diagnosis, and vulnerability remediation.
- **Job workbench:** the profile, source catalog, search, and spreadsheet download workflow.
- **How it’s set up:** request flow, local/container setup, implemented and remaining
  hardening controls, and automated vulnerability monitoring.

The overview opens first. Tabs support arrow keys, Home and End; switching tabs
preserves the workbench's in-memory inputs and results until session expiry or reload.

## What it does

- An empty profile searches all jobs from the configured sources. Omitted criteria
  and empty lists impose no restrictions; nonempty profile edits require validation.
- Searches explicitly configured Greenhouse and Lever boards, plus RSS/JSON
  feeds only when operator-approved and permitted by the publisher.
- Validates bounded `profile.yaml` and `resources.json` input and applies
  deterministic filters with visible counts and exclusion reasons.
- Provides a copyable prompt for external AI tools, accepts pasted profile YAML,
  and combines multiple named profiles into one file without overwriting existing
  profiles. A separate copyable source prompt creates proposed resources JSON;
  supported public boards are tested before explicit addition.
- Stores certification inventories within named profiles rather than in a
  separate certification configuration.
- Keeps profile and source data in tab memory and provides explicit downloads.

No scraping is implemented for LinkedIn or Indeed. The service does not submit
applications or perform background searches. Resume processing and role
tracking are deferred to a later release; see
[`todo/resume-role/README.md`](./todo/resume-role/README.md).

The default source catalog is [`job-source-resource-profiles.json`](./job-source-resource-profiles.json).
All source profiles are retained with connection requirements and links.
GlobalJobs and Built In use free public HTTP adapters; the other sources remain
references until a supported adapter is configured. Greenhouse and Lever
need employer board tokens; browser-only sites remain manual links. Generic
profile and resource examples remain in [`examples/`](./examples).

## Local development

Python 3.11+ and Node.js 24.12+ are required.

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[quality,test]"
.venv/bin/python -m unittest discover -s tests -v

cd frontend
npm ci
npm run build
```

Run the API and frontend in separate terminals:

```bash
.venv/bin/uvicorn job_board_mcp.web:app --reload --port 8000
```

```bash
cd frontend
npm run dev
```

Vite proxies `/api` and `/mcp` to the local Python service. Firebase App Check
is optional in development and required by default when `APP_ENV=production`.
Use [`frontend/.env.example`](./frontend/.env.example) to configure the
public Firebase Web App/App Check client values; these are public client
configuration, not server secrets.

## Build and run the single image

Build the frontend into the same image as the Python service:

```bash
docker build \
  --build-arg VITE_FIREBASE_API_KEY=... \
  --build-arg VITE_FIREBASE_APP_ID=... \
  --build-arg VITE_FIREBASE_PROJECT_ID=... \
  --build-arg VITE_RECAPTCHA_ENTERPRISE_SITE_KEY=... \
  -t sparktacus-job-aggregator .
```

At runtime, provide `SESSION_SIGNING_KEY` as a secret with at least 32 bytes.
Do not put it in the image or commit it. The production service also needs
Cloud Run Application Default Credentials to verify Firebase App Check tokens.
Set `APPROVED_FEED_HOSTS` only for feed hosts whose reuse permission and
attribution requirements have been confirmed.

The image excludes `.local`, virtual environments, databases, exports, and
generated frontend files from the build context. It listens on port 8080 and
runs as a non-root user.

## API and MCP surfaces

- REST: `/api/session`, `/api/profile/prompt`, `/api/profile/validate`, `/api/resources/validate`,
  `/api/profile/suggest`, `/api/resources/analyze`,
  `/api/jobs/search`, `/api/jobs/explain-filters`
- Job Search MCP: `/mcp/job-search`

The Job Search MCP also exposes `suggest_profile_from_text` and
`analyze_job_source`. REST requests use bounded JSON bodies, and MCP tools accept
structured content. Each independent request includes its complete validated
input, so no workflow depends on Cloud Run instance memory or session affinity.
Source analysis does not probe sites or attempt sign-in. Run Search uses free public HTTP adapters; it does not call an AI/search provider.

The Profiles UI does not request an API key or call an AI provider. Copy its
prompt into an external AI tool, then paste the returned YAML into the import
field. Imported profiles are merged into the current `profile.yaml`; existing
profiles remain intact, and duplicate names receive a numbered suffix. Direct
REST/MCP profile-suggestion operations remain available to clients that supply
their own provider key.

## Important limitations before launch

- Proofreading, AI editing, tailoring, and AI ranking are unavailable until an
  approved provider and explicit authorization flow are implemented.
- Searches are not capped per session; sessions expire after 30 minutes.
  Per-IP request/search limits and public MCP abuse controls still require
  deployment-layer rate limiting (for example Cloud Armor or shared
  short-lived quota metadata).
- This repository does not provision Firebase, Cloud Run, IAM, secrets,
  Cloud Armor, budgets, or CI/CD. Those deployment resources belong in the
  separate `sparktacus-infra` repository.

See [`tech_spec.md`](./tech_spec.md) for the full product contract,
privacy rules, resource formats, operating limits, and acceptance criteria.
See [`docs/architecture.md`](./docs/architecture.md) and
[`docs/security.md`](./docs/security.md) for implementation boundaries.

## Component and live dependency tests

Behave scenarios live in `features/`. Existing unit tests remain in `tests/`.
Install the `test` extra, then run the offline component suite:

```bash
.venv/bin/python -m behave
# Or select explicitly:
.venv/bin/python -m behave --tags=@component
```

Component scenarios exercise validation, adapters and search aggregation with
mocked provider responses, plus REST session enforcement. Unexpected outbound
HTTP requests fail these scenarios. CI runs them with the unit suite.

Live scenarios make real read-only calls through the Greenhouse and Lever
adapters, including DNS/TLS, response parsing and search normalization. Set
approved public employer board tokens explicitly; these are board identifiers,
not credentials:

```bash
export LIVE_GREENHOUSE_BOARD_TOKEN=your-approved-greenhouse-board
export LIVE_LEVER_BOARD_TOKEN=your-approved-lever-board
export LIVE_LEVER_REGION=us # or eu
.venv/bin/python -m behave --tags=@live
```

Live tests are excluded by default. Explicit live runs fail on missing board
configuration or dependency errors; they do not silently skip or treat an outage
as an empty successful response. Zero open jobs is valid. These checks do not
exercise Firebase or OpenAI. The Tests workflow also supports a manual live run
with board tokens and the Lever region supplied as inputs.

## Run Search browser regression tests

Behave uses Playwright Chromium to click the real React controls against the
local FastAPI service. Only the external ATS transport uses fixture data; session
creation, profile/catalog validation, search handling and rendering run normally.
Coverage includes selected-profile submission, excluding informational resources,
displayed results/counts, invalidating edited configuration, and retry after an
HTTP failure. CI runs this suite in a separate browser job.

```bash
.venv/bin/pip install -e ".[test,browser]"
.venv/bin/python -m playwright install chromium
npm --prefix frontend ci
npm --prefix frontend run build
.venv/bin/python -m behave --tags=@browser
```

Browser scenarios are excluded from the default component run. The fixture server
starts on a temporary loopback port and shuts down automatically after the suite.

## Free public HTTP search

The default catalog now includes two working no-key adapters: GlobalJobs RSS and
Built In's server-rendered structured HTML. Validate the catalog and click Run
Search; a blank profile applies no restrictions. Each source returns up to 25
current listings, then the app deduplicates and filters that sample. The remaining
catalog sources stay visible as references until an adapter is configured.

No search-provider key or paid model call is used. The paid discovery implementation
has been removed; legacy `web_discovery: true` requests are explicitly rejected.
Existing optional profile drafting is a separate operation and is never invoked by
Run Search. Sources are attributed with links; application status remains unverified.

HTTP retrieval uses fixed allowlisted endpoints, public-DNS and redirect checks,
response-size limits and timeouts. The public adapters check robots rules before
fetching. Blocked responses and changed page formats are explicit source errors;
there is no login, CAPTCHA bypass or browser-session reuse.

Run the real no-key dependency checks:

```bash
.venv/bin/python -m behave --tags=@live_public
```

These opt-in live tests cover both GlobalJobs and Built In. The Tests workflow
also offers a manual `live_public` run without credentials. Component fixtures
cover RSS/HTML normalization, source failures, robots restrictions and rejection
of paid discovery. Chromium tests verify the actual Run Search click and rendering.

## Download search results

Use **Download results** beneath the search counts to choose the current view or
all results, then download an Excel workbook (.xlsx) or CSV. Open XLSX in Excel,
or import either file in Google Sheets with **File → Import → Upload**. The Excel
file includes a search-summary tab with counts and source errors. Exports are
created in your browser only; no Google sign-in or automatic cloud upload is used.
