# Later release: resume and role features

Resume processing and role tracking are deferred; they are not part of the
current release and must not be imported, served, or included in its UI.

The following implementation modules are archived here for a later release:

- `resume_service.py`: bounded DOCX/PDF parsing, validation, redaction, and rendering.
- `resume.ts`: browser-local parsing and clean DOCX/PDF generation.
- `privacy.py` and `privacy.ts`: resume-only redaction helpers.
- `services.py`: archived resume and role business-logic entry points.

When resuming this work, restore the modules under `job_board_mcp/` and
`frontend/src/`, then implement and test the REST and MCP interfaces, UI, and
release documentation. Reintroduce only the document dependencies required by
the chosen implementation.

Later-release scope:

- Reviewable, PII-conscious resume import, editing, and downloads.
- Resume formatting, proofreading, and role-specific tailoring.
- Session-only role tracking.
- Explicit provider authorization, bounded inputs, and no server-side content
  persistence.
