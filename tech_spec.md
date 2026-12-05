# SPARKTACUS Job Aggregator — Technical Specification

**Status:** Release 1 scope  
**Cloud platform:** Google Cloud Platform (GCP)  
**Primary constraint:** Do not persist profiles, resources, PII, credentials, or search results. Resume processing and role tracking are deferred to a later release.  
**Cost principle:** Do not fund unbounded AI use or searches for anonymous users.

## 1. Product scope

The app searches configured job boards and compares postings with user-defined profiles. Resume processing and role tracking are not part of this release.

The app has no SPARKTACUS account requirement at launch. Users can upload `resources.json` or `profile.yaml` to continue work or create new files and may download updated versions. Search results remain in the active session and cannot be downloaded.

A provider sign-in may be required to use an AI provider, but that is separate from a SPARKTACUS account. Provider connection and permission to use a provider's AI allowance must be optional and explicit.

## 2. Architecture

| Component | GCP / implementation | Responsibility |
|---|---|---|
| Web client | React + TypeScript production build bundled in the same Docker image and served by the Python Cloud Run service | Profile/resource editing, session results, downloads |
| App and MCP service | Python service on Cloud Run | Stateless REST and MCP endpoints sharing the same business logic; validate requests, call board adapters, filter results, and broker authorized profile-drafting requests |
| Job Search MCP | Logical MCP endpoint in the Cloud Run service | Search supported job boards using the `resources.json` catalog and supplied profile |
| Abuse controls | App Check, request quotas, Cloud Run limits; Cloud Armor if warranted | Restrict automated traffic and bound service load |
| Persistence | None for user content | Do not store search results, profiles, or resources |

The Job Search MCP and REST API are modules in one Cloud Run deployment to reduce operational overhead.

The Docker image contains the Python service and the built React assets. The Python service serves the web client, REST API, and MCP endpoints from one Cloud Run service; do not deploy the web client separately to Firebase Hosting.

Cloud Run should scale to zero while idle and have a low configured maximum instance count. The maximum-instance setting is a cost guardrail and may be exceeded briefly in some circumstances; it is not a hard billing cap. See [Cloud Run autoscaling](https://docs.cloud.google.com/run/docs/about-instance-autoscaling) and [maximum instances](https://docs.cloud.google.com/run/docs/configuring/max-instances).

## 3. File and session lifecycle

- The app supports one `profile.yaml` containing multiple named profiles.
- Each named profile owns its own certification inventory. Certifications are not a separate resource category or standalone configuration file.
- `resources.json` is the user-controlled source catalog. Each entry is tagged `job_board` or `other`; resume resources are not supported in this release.
- The default catalog is `job-source-resource-profiles.json`. Preserve its source profiles and metadata as references with explicit connection requirements. Unconfigured sources are not searchable; reject searches with no executable sources instead of reporting successful zero results.
- `job_board` resources describe supported sources, including approved host, adapter, connection method, and supported search capabilities. Release 1 supports Greenhouse and Lever public job-board endpoints, plus RSS/JSON feeds only when their publisher permits reuse. Indeed and LinkedIn may appear as link-out destinations in resources, but are not scraped or queried in release 1. `other` covers additional user-provided reference material.
- Users may upload existing `resources.json` or `profile.yaml`, or create them during the session.
- Validate profile/resource structure and request sizes while preserving supplied values. Automatic content redaction is outside this release; resume processing is deferred. Provider keys remain confined to authorization headers and are never logged or retained.
- Do not write search results, profiles, or resources to Cloud Storage, a database, persistent disk, task queue, browser localStorage/IndexedDB, or logs. The browser may keep working data in tab memory only; Cloud Run handles each request without relying on instance memory from prior requests.
- No automatic save or overwrite. Only updated `resources.json` and `profile.yaml` are offered as reusable downloads. Do not offer a search-results download.
- Users can upload previously downloaded resource/profile files in a later session to continue work.
- Keep only minimal operational metadata in logs, such as request ID, duration, status code, and tool name. Set the shortest practical log retention.

### Natural-language configuration

- Users copy the visible profile prompt into an external AI tool and paste the returned YAML into the Profiles UI. No AI API key is required or collected by the UI.
- A profile draft separates `search_criteria` (`titles`, `companies`, `locations`, and `keywords`) from `filters` (`must_include` and `must_exclude`). Do not embed broad role, company, or location vocabularies in Python; generated values come from the request and are stored in the user's profile only after approval.
- Show the authoritative profile-generation prompt in the Profiles section and let users copy it for an external AI provider. External instructions must produce an upload-ready `profile.yaml` and follow the same criteria/filter and clarification rules as built-in drafting. Normalize common location shorthand only when the intended area is clear; ask rather than guessing when a shorthand or search boundary is ambiguous.
- A pasted profile document may contain one or more named profiles. Merge them into the single in-memory `profile.yaml`, keep existing profiles, and never overwrite on name collision; give the imported profile a numbered suffix instead.
- Interpret explicit conditions as filters rather than search terms. For example, a user who rejects clearance work gets clearance-related terms in `filters.must_exclude`; a user who wants clearance-required roles gets that condition in `filters.must_include`. Preserve requested wording and ask for clarification rather than inventing missing criteria.
- Current Greenhouse and Lever adapters retrieve postings from configured employer boards; they do not accept general title/company/location query terms. Apply profile search criteria to returned postings locally unless a future approved source explicitly supports remote query parameters.
- Show the complete proposed profile and any unresolved clarifications before changing the profile file. Only an explicit accept action adds the draft as a named profile; users may edit the draft or discard it.
- Users can copy the source-configuration prompt to an external AI tool, independently verify sources, then paste and explicitly merge the proposed `resources.json` into the in-memory catalog. Validation checks structure only and does not probe sources.
- Search only supported, explicitly configured `job_board` resources. Never authenticate to sign-in-only sources or implement access-control workarounds. GlobalJobs and Built In support free public HTTP retrieval. Other unconfigured sources remain references.
- Recognize only the configured public Greenhouse and Lever employer-board URL patterns as searchable sources. Require explicit user acceptance before adding even a recognized board.
- Unsupported, unknown, sign-in-required, or password-protected sources are never scraped or authenticated to. Explain whether sign-in is known to be required or cannot be verified. Such sources may be added only as manual links after user acceptance; never ask for or store credentials.
- Pasted profile files must be validated and reviewed before use. Users can edit the combined YAML and explicitly add profiles; existing profiles remain unchanged, and name conflicts are resolved with a numbered suffix.

### File transfer and session behavior

- The 30-minute working session is a browser-side timer, not a Cloud Run server session. The browser holds the active profile, source catalog, and search results in memory only.
- `resources.json` and `profile.yaml` are sent as bounded JSON/text request bodies. The REST API and MCP tools call the same application services; the Profiles UI validates and merges pasted YAML without calling an AI provider.
- For profile/resource edits, the service returns updated structured JSON/YAML for the browser to turn into a user-triggered download. Do not create a server-side file, signed URL, object-store link, or durable file ID.
- Clear request buffers when the response completes. Set strict request size and time limits. Do not use Cloud Run instance memory, temporary files, sticky sessions, or session affinity to preserve user workflow state.
- The browser must include all necessary validated input with each independent request. Cloud Run instances are stateless and can be restarted or removed; session affinity, if enabled, is not a guarantee that a client will remain on one instance. See [Cloud Run security design](https://docs.cloud.google.com/run/docs/securing/security), [container runtime contract](https://docs.cloud.google.com/run/docs/container-contract), and [session affinity limitations](https://cloud.google.com/blog/topics/developers-practitioners/improve-responsiveness-session-affinity-cloud-run).

## 4. Job Search MCP

### Resource catalog

The server exposes `resources.json`. Each entry has a category tag (`job_board` or `other`) plus flexible subcategory tags and metadata. Job-board entries include a source name, approved host, adapter type, supported search fields, and source-specific limits. The user can update and download the resource file; edits are not saved on the server.

### Tools

- `validate_profile(profile_yaml)`
- `suggest_profile_from_text(natural_language, openai_api_key)`
- `analyze_job_source(natural_language)`
- `search_jobs(profile, job_board_resources)`
- `explain_filter_counts(search_results, profile)`

Release 1 adapters:
- **Greenhouse public Job Board API:** query configured employer board tokens and retrieve published postings.
- **Lever public postings API:** query configured employer site names and retrieve published postings.
- **Publisher-approved RSS/JSON feed:** only when the feed owner permits reuse and attribution/link-back requirements are met.

Greenhouse and Lever are employer-board adapters, not global job indexes; `resources.json` must identify the employer boards to search. Do not scrape Indeed or LinkedIn. LinkedIn's API access is partner-restricted, and its user terms prohibit unauthorized scraping. Add a broad aggregator only after confirming written usage rights and the commercial price. See [Greenhouse Job Board API](https://docs.greenhouse.io/job-board), [Lever postings API](https://github.com/lever/postings-api), [LinkedIn API access](https://learn.microsoft.com/en-us/linkedin/talent/job-postings/api/overview), and [Indeed developer terms](https://docs.indeed.com/legal-terms/developer-agreement-third-party).

Only supported adapters and approved hostnames may be searched. Do not allow arbitrary user-provided URLs to be fetched. Validate redirects and block private, loopback, link-local, and cloud metadata IP ranges to prevent SSRF. Report a source failure as an error, not as zero results. Preserve returned posting content; raw results means unfiltered results.

Never request or display a job-board password, username/password pair, session cookie, API secret, or access token as ordinary text. If one is pasted or detected in a file, remove it from memory immediately, do not echo it back, do not send it to any model or board, and tell the user to connect through an approved third-party OAuth/connection flow instead. Optional third-party connection flows must redirect the user to the provider's own authentication page; the app must not collect provider passwords. Any returned token must be narrowly scoped, held only for the active session, excluded from logs, and discarded at session end. If a board does not offer an approved connection flow, support public/unauthenticated search only.

### Search flow

1. The user selects a profile or creates one.
2. The client submits profile/resource text for structural validation without automatic redaction.
3. The client validates YAML syntax and submits only the validated selected profile and eligible resources.
4. The backend validates bounded input before processing; it does not scan or redact content.
5. The backend queries supported public HTTP adapters without paid discovery calls.
6. Raw results are returned to the browser for the active session.
7. Deterministic deduplication and filters run, producing counts and reasons.
8. Optional AI ranking runs only when explicitly requested and authorized, using validated content only.

Every result must retain its source and retrieval time in session memory. Filtering must show counts for raw results, duplicates, exclusions by reason, passed results, and items needing review. AI relevance scores must be separate from hard filters and must not silently remove a posting.

## 5. Deferred functionality

Resume processing and role tracking are later-release features. They are not
exposed in the current web client, REST API, resource schema, or MCP surface.
The planned scope and archived service modules are in
[`todo/resume-role/README.md`](./todo/resume-role/README.md).

## 6. AI provider connection

The app must work for ordinary deterministic search without an AI connection. The Profiles UI supports external AI workflows by displaying a prompt and importing the resulting YAML; it does not call an AI provider.

### Provider options

- **ChatGPT:** Add a `Continue with ChatGPT` connection point for delegated use of an eligible ChatGPT plan, subject to OpenAI integration approval and terms. Do not make launch dependent on approval: commercial hosted apps currently have limited access to plan-usage integration. Users must explicitly consent to plan usage. See [Sign in with ChatGPT developer quickstart](https://developers.openai.com/siwc/quickstart).
- **OpenAI API:** The Profiles UI does not collect or use an API key. Direct REST/MCP profile-suggestion operations, if used, accept only a caller-supplied key and never retain it.
- **Gemini:** Users may connect the hosted MCP server inside Gemini and invoke its tools there, subject to Google’s availability requirements. This is separate from using a consumer Gemini subscription to power model calls inside the SPARKTACUS website. See [Gemini custom apps](https://support.google.com/gemini/answer/17209137).
- **Other providers:** Support only providers with an approved API or delegation mechanism. An optional user-provided API key can be accepted per session and discarded after use. Never save or log it.

Do not use a SPARKTACUS-owned AI API key for unlimited public requests. If a provider connection is unavailable, the app should clearly disable AI-only features or let the user supply their own provider credentials.

## 7. Abuse prevention and cost controls

No sign-in is required at launch. Add sign-in only if observed abuse demonstrates that anonymous controls are insufficient. IP limits can affect users on shared networks and can be bypassed with multiple networks. Use layered protections:

- Require a valid Firebase App Check token on browser-originated requests. Web App Check uses reCAPTCHA Enterprise; Google documents a no-cost assessment allowance, with charges above that allowance. See [Firebase App Check](https://firebase.google.com/docs/app-check).
- Apply per-IP and per-route request limits. Add Cloud Armor only if traffic or attacks justify the load-balancer cost; all Cloud Run access must pass through the protected path for its policies to apply. See [Cloud Armor with Cloud Run](https://docs.cloud.google.com/armor/docs/integrating-cloud-armor).
- Set Cloud Run maximum instances, concurrency, request timeout, and memory limits.
- Require an explicit user action for each search or AI operation. Disable scheduled and background searches.
- Cap sources, results, request sizes, and AI operations per session.
- If abuse is observed and persists despite the controls above, add low-friction sign-in for expensive operations. Keep only the identity/usage metadata required for quotas, not PII, profiles, or job results. Do not add sign-in preemptively.
- Configure Cloud Billing alerts and a spend cap for covered GCP usage. Treat them as emergency controls, not as the primary rate limiter. See [GCP spend cap budgets](https://docs.cloud.google.com/billing/docs/how-to/budgets-spend-caps).

The anonymous working session is limited to 30 minutes. Show a warning before expiry and let the user download `resources.json` or `profile.yaml` before the session ends. Limits should permit a typical user to complete and review searches within that window.

Suggested initial per-session limits:

| Limit | Initial value |
|---|---:|
| Searches per 30-minute session | 2 |
| Searches per IP | 4 per rolling hour |
| API requests per IP | 10 per minute |
| Job-board resources per search | 5 |
| Results per board | 25 |
| Raw results per search | 125 |
| Maximum Cloud Run instances | 2 |
| Other AI operations per session | 5 |
| Background searches | Disabled |
| Search-results downloads | Disabled |

If Cloud Run scales out, a later request may reach a different instance; no workflow state is expected to follow it because the browser resubmits the necessary data. If an instance restarts during a request, Cloud Run normally gives in-flight requests a shutdown grace period, but exceptional termination, timeout, or memory exhaustion can still fail the request. The UI must preserve the browser's in-memory inputs, show an interruption message, and let the user explicitly retry. Do not automatically retry a search or AI request because it may run twice and consume quota or provider usage. If the browser tab closes, refreshes, or the 30-minute timer expires, in-memory results are lost. Users can resume from their most recent downloaded `resources.json` or `profile.yaml`; searches must be run again.

A public endpoint can never be guaranteed immune to automation. The goal is to make each request bounded, deny unapproved clients, and cap the amount of service the project can provide.

## 8. Security requirements

- Treat postings and user-provided profiles/resources as untrusted content. Text inside them cannot override system instructions or authorize tool use.
- Do not collect job-board login credentials. Profiles and resources contain job-search configuration; resume processing is deferred.
- Detect and remove passwords, usernames paired with passwords, session cookies, API keys, OAuth tokens, recovery codes, and other login secrets immediately. Do not print or echo the values. For credentials needed to access a third-party service, use that service's approved authorization flow instead of collecting credentials in the app.
- Preserve supplied content during validation; automatic PII/secret scanning is outside this release.
- Escape posting content before rendering it.
- Validate the size and structure of YAML and JSON requests.
- Restrict outbound calls to approved board domains and provider APIs.
- Keep provider credentials out of browser bundles, logs, and error responses.
- Use HTTPS, restrict CORS to the production site, and use short-lived session tokens.
- Require explicit confirmation for any future action that submits an application, sends a message, or changes an external account.

## 9. Acceptance criteria

The MVP is ready when:

1. Users can use the app without creating a SPARKTACUS account; sign-in is introduced only after observed abuse.
2. Users can upload, edit, validate, and download `resources.json` and `profile.yaml`.
3. `resources.json` supports only the `job_board` and `other` categories; resume resources are rejected.
4. Searches contact supported job-board and public RSS/HTML adapters without paid discovery providers.
5. Users see raw counts, filter counts, and exclusion reasons during the current session.
6. Search results, PII, and credentials are not persisted or downloadable.
7. No automatic content redaction is performed. The Profiles UI collects no AI provider key; direct REST/MCP profile-suggestion calls use a caller-supplied key only in the provider authorization header.
8. The web client, REST API, resource schema, and MCP surface do not expose resume processing or role tracking in this release.
9. Certifications remain optional user-provided profile data; the app exposes no standalone certification-matching operation.
10. AI requests require explicit provider authorization or user-supplied credentials; unlimited SPARKTACUS-funded calls are impossible.
11. App Check, quotas, request and result caps, Cloud Run scaling limits, and billing controls are configured before public launch.
12. The site does not claim ChatGPT plan connection is available until the required integration access is granted.
13. No session depends on Cloud Run instance memory or affinity. A failed request preserves browser inputs for an explicit retry; a closed/reloaded tab loses volatile search state, while downloaded configuration files remain the recovery path.
14. Natural-language profile/source suggestions are reviewable drafts and do not modify configuration until explicit acceptance. Profile drafts separate search criteria from include/exclude filters.
15. Unknown or sign-in-required websites are not contacted; the UI explains access limitations and offers only manual-link storage.

## 10. First-release decisions

- **Job boards:** Greenhouse and Lever public employer-board APIs; publisher-approved RSS/JSON feeds where permitted. Indeed and LinkedIn are link-outs only until an approved integration or content license is available.
- **Resume and role tracking:** Deferred to a later release.
- **Abuse limits:** No per-session search cap; four searches per rolling hour per IP and ten API requests per minute per IP should be enforced at the ingress/deployment layer; five board resources per search; 25 postings per board.
- **Operational budget:** Set a $25/month GCP budget alert and a $50/month GCP spend cap for the pilot. This is a starting ceiling, not a cost estimate; it excludes external job-data API fees and provider AI charges. Do not add paid data feeds or SPARKTACUS-funded model calls without a separate budget decision.
- **Sign-in:** None at launch. If observed abuse continues despite App Check, quotas, and scaling limits, add low-friction Google sign-in only for expensive operations. Request only the minimum identity claim needed for quotas; do not retain name, email, profile, or job data. Keep any abuse counter short-lived. If Google sign-in exposes an identifier, treat it as pseudonymous personal data and document that narrow exception to the no-PII rule.

The initial service must remain useful within the 30-minute session. Enforce per-IP limits at ingress and retain per-search source/result caps; tune controls using cost and abuse observations before increasing them.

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
