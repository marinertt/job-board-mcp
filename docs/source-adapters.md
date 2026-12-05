# Job source adapters

The browser keeps the user-controlled `resources.json` catalog and sends only
its `job_board` entries to the search endpoint. Other resource categories are
not needed for job searches and should not be included in that request.
Resources are validated and are never saved by the service.

The app starts with [`job-source-resource-profiles.json`](../job-source-resource-profiles.json).
Its `profiles` envelope is accepted by catalog validation and converted to
`resources`, preserving all metadata and the original `source_category`.
Unconnected entries are `other` references with explicit connection requirements.
The UI lists their links and reports searchable versus reference counts.
This catalog currently has no configured direct API sources: ATS URLs contain
employer placeholders, some APIs require credentials, and browser sources have
no direct API adapter. Use GlobalJobs and Built In for free public retrieval, or add an employer board or approved feed.
GlobalJobs and Built In are executable free HTTP sources. Catalogs containing only references return a configuration error.

## Source prompt and catalog validation

The Resources panel exposes a copyable prompt for an external AI tool. Users
verify sources independently, paste the returned JSON into the import field,
and explicitly add it to the in-memory catalog. The app validates structure
and merges non-duplicate entries; it does not probe sources during catalog
validation. Catalogs allow up to 50 entries, while each search accepts at most
five `job_board` resources.

The FastMCP `resources://schema` resource describes the catalog shape; it does
not contain or retrieve a user's catalog. Since the service is stateless, the
caller supplies the selected job-board entries as search input.
MCP callers should pass those entries through `job_board_resources`, not send
the entire catalog to `search_jobs`.

## Greenhouse and Lever

Greenhouse and Lever `job_board` resources use `adapter: "greenhouse"` or
`adapter: "lever"`, require an `id` and `name`, and supply their public board
identifier as `board_token`. Searches call only the corresponding public
job-board endpoint; catalog validation itself makes no network requests.

Example:

```json
{
  "resources": [
    {
      "category": "job_board",
      "id": "sample-greenhouse",
      "name": "Example employer",
      "adapter": "greenhouse",
      "board_token": "replace-with-an-approved-board-token"
    }
  ]
}
```

Replace the placeholder before searching. A search accepts at most five job
boards and caps each source at 25 results. The service reports source failures
explicitly and does not turn failed/blocked requests into confirmed empty
results.

## RSS and JSON feeds

Feed resources require all of the following:

- `category: "job_board"`, an `id`, and a `name`
- `adapter: "rss"` or `adapter: "json"`
- `approved_host` exactly matching the feed URL hostname
- `publisher_permits_reuse: true`
- an `attribution_url`
- an operator allowlist entry in `APPROVED_FEED_HOSTS`

Publisher permission and attribution are operational requirements, not
technical guesses. Do not configure feeds until both are confirmed. Feed hosts
are fixed to the operator allowlist; arbitrary user URLs are rejected.

## Unsupported sources

LinkedIn and Indeed are not queried or scraped. They may be represented as
link-out/reference resources, but never as executable adapters. Do not
implement login, CAPTCHA, robots-policy, or access-control bypasses.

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
