import type { CSSProperties } from "react";

type FlowStep = { title: string; detail: string };

function Flow({ label, steps }: { label: string; steps: FlowStep[] }) {
  return <ol className="architecture-flow" aria-label={label} style={{ "--flow-columns": steps.length } as CSSProperties}>
    {steps.map((step) => <li key={step.title}><strong>{step.title}</strong><small>{step.detail}</small></li>)}
  </ol>;
}

export function ProjectOverview({ openWorkbench }: { openWorkbench: () => void }) {
  return (
    <div className="project-story">
      <section className="hero story-hero">
        <div>
          <p className="eyebrow">SPARKTACUS / JOB AGGREGATOR</p>
          <h1>Search jobs across<br /><em>supported sources</em></h1>
          <p className="hero-copy">Choose sources, apply your criteria, and export results to Excel or Google Sheets</p>
          <button className="button button-primary story-cta" onClick={openWorkbench}>Open the job workbench ↗</button>
        </div>
      </section>
      <section className="panel story-section" aria-labelledby="workflow-heading">
        <h2 id="workflow-heading">How to use it</h2>
        <Flow label="Job search workflow" steps={[
          { title: "Choose sources", detail: "Validate the catalog" },
          { title: "Set criteria", detail: "Blank profile = Everything" },
          { title: "Search and export", detail: "Review matches and download XLSX or CSV" },
        ]} />
        <dl className="question-grid">
          <div><dt>Which sites can I search?</dt><dd>Built In, GlobalJobs, Greenhouse and Lever employer boards, and operator-approved feeds</dd></div>
          <div><dt>Can I add a site?</dt><dd>Edit the catalog; retrieval requires a supported adapter and approved destination, otherwise the site stays a reference link</dd></div>
          <div><dt>Does it cost anything?</dt><dd>Search uses no paid AI or discovery API; hosting and external AI tools may have their own costs</dd></div>
          <div><dt>Where does my data go?</dt><dd>Profiles and catalogs are sent to the service for processing, without content storage; tab state clears on reload or session expiry</dd></div>
          <div><dt>Why might results be missing?</dt><dd>Search samples up to five sources and 25 listings per source before filtering; source failures and exclusions are shown</dd></div>
          <div><dt>Does it apply for me?</dt><dd>No applications, resume uploads, or background searches; open the source posting to apply</dd></div>
        </dl>
      </section>
      <section className="panel story-section" aria-labelledby="ai-heading">
        <p className="eyebrow">DEVELOPMENT</p><h2 id="ai-heading">How I use AI</h2>
        <p>I define requirements and review the results; AI helps draft specifications, implement changes, and investigate failures</p>
        <Flow label="AI development process" steps={[
          { title: "Define", detail: "Requirements and concerns" },
          { title: "Build", detail: "Specs and implementation" },
          { title: "Verify", detail: "Tests, logs, and scans" },
        ]} />
        <dl className="example-list">
          <div><dt>Technical specifications</dt><dd>Turned privacy and cost requirements into a stateless service, editable catalogs, and acceptance criteria</dd></div>
          <div><dt>Design changes</dt><dd>Replaced paid discovery with direct Python HTTP adapters for Built In and GlobalJobs</dd></div>
          <div><dt>Debugging and tests</dt><dd>Added Behave browser checks for the failed search button; diagnosed the MCP v2 import failure and restored the compatible v1 dependency</dd></div>
          <div><dt>Security review</dt><dd>Mapped concerns to CWE weaknesses and remediated 59 HIGH scan matches through runtime and dependency changes</dd></div>
        </dl>
        <p className="story-note">Search runs without model calls; optional prompts help you prepare profiles and catalogs in your own AI tool for review and validation</p>
      </section>
      <p className="story-footnote">Early demonstrator · See “How it’s set up” for architecture, deployment requirements, and known gaps</p>
    </div>
  );
}

export function ProjectSetup() {
  return (
    <div className="project-story">
      <section className="hero story-hero"><div><p className="eyebrow">IMPLEMENTATION</p><h1>Architecture and setup</h1><p className="hero-copy">React interface and Python APIs packaged in one Docker image for Cloud Run</p></div></section>
      <nav className="project-links" aria-label="GitHub repositories">
        <a href="https://github.com/marinertt/job-board-mcp" target="_blank" rel="noreferrer">Application repository ↗</a>
        <a href="https://github.com/marinertt/sparktacus-infra" target="_blank" rel="noreferrer">Infrastructure repository ↗</a>
      </nav>
      <section className="panel story-section" aria-labelledby="architecture-heading">
        <h2 id="architecture-heading">Architecture</h2>
        <Flow label="Search request architecture" steps={[
          { title: "Clients", detail: "Browser → REST / MCP client → MCP" },
          { title: "Python service", detail: "FastAPI and shared search services" },
          { title: "Sources", detail: "HTTPX adapters → public APIs, RSS, HTML" },
        ]} />
        <Flow label="Search result processing" steps={[
          { title: "Validate", detail: "Profile and source policy" },
          { title: "Retrieve", detail: "Bounded source requests" },
          { title: "Filter", detail: "Deduplicate and apply criteria" },
          { title: "Return", detail: "Jobs, counts, and errors" },
        ]} />
        <h3>Data handling</h3>
        <div className="boundary-grid" aria-label="Data storage boundaries">
          <div><strong>Browser tab</strong><span>Working inputs and results</span><small>Lost on reload or session expiry</small></div>
          <div><strong>Service</strong><span>Request processing</span><small>No profile or result content storage</small></div>
          <div><strong>Your downloads</strong><span>YAML, JSON, XLSX, CSV</span><small>Retained wherever you save them</small></div>
        </div>
      </section>
      <section className="panel story-section" aria-labelledby="setup-heading">
        <h2 id="setup-heading">Setup</h2>
        <Flow label="Container deployment process" steps={[
          { title: "Build", detail: "Compile React and install Python dependencies" },
          { title: "Configure", detail: "Secrets, App Check, and approved hosts" },
          { title: "Deploy", detail: "Cloud Run target · port 8080 · non-root user" },
        ]} />
        <div className="story-columns"><div><h3>Local development</h3><p>Python 3.11+ and Node.js 24.12+</p><details className="setup-details"><summary>Install and run commands</summary><pre><code>{'python3 -m venv .venv\n.venv/bin/pip install -e ".[quality,test]"\nnpm --prefix frontend ci\nnpm --prefix frontend run build\n.venv/bin/uvicorn job_board_mcp.web:app --reload --port 8000'}</code></pre><p>For UI development, also run <code>npm --prefix frontend run dev</code></p></details></div><div><h3>Before public deployment</h3><ul><li>Signing secret of at least 32 bytes</li><li>Firebase App Check settings and verification identity</li><li>Approved feed hosts and publisher permission</li><li>Ingress quotas, scaling limits, and billing controls</li></ul></div></div>
      </section>
      <section className="panel story-section" aria-labelledby="hardening-heading">
        <h2 id="hardening-heading">Hardening and known gaps</h2>
        <p>CWE maps application weaknesses; CVE identifies published component vulnerabilities</p>
        <div className="security-grid">
          <article><h3>Outbound requests</h3><small>CWE-918 / CWE-367</small><p><strong>Current:</strong> fixed endpoints, approved hosts, public DNS checks, redirect validation</p><p><strong>Gap:</strong> DNS validation/connection race and independent egress enforcement</p></article>
          <article><h3>Access and quotas</h3><small>CWE-306 / CWE-799 / CWE-770</small><p><strong>Current:</strong> REST session checks, production App Check, expiring tokens, bounded requests</p><p><strong>Gap:</strong> MCP access policy, shared replay-resistant counters, and verified ingress throttling</p></article>
          <article><h3>Untrusted content</h3><small>CWE-79 / CWE-1427 / CWE-1236</small><p><strong>Current:</strong> text rendering, security headers, hardened XML parsing, spreadsheet formula protection</p><p><strong>Gap:</strong> broader adversarial browser and parser coverage</p></article>
          <article><h3>Runtime dependencies</h3><p><strong>Current:</strong> patched Alpine, non-root execution, dependency minimums, no runtime build tools</p><p><strong>Gap:</strong> verification of deployed image digests and replacement of older deployments</p></article>
        </div>
        <p className="story-note"><strong>December 6, 2026 candidate:</strong> 59 HIGH matches → 0 HIGH/CRITICAL matches in Trivy 0.77.0; this scan does not certify a deployed service or resolve the application gaps above</p>
      </section>
      <section className="panel story-section" aria-labelledby="monitoring-heading">
        <h2 id="monitoring-heading">Tests and vulnerability monitoring</h2>
        <Flow label="Continuous verification and response" steps={[
          { title: "Check", detail: "Push / pull request / daily container scan" },
          { title: "Report", detail: "Test results, CodeQL, audits, Trivy SBOM" },
          { title: "Respond", detail: "Fail HIGH/CRITICAL gate; track advisory issues" },
        ]} />
        <dl className="example-list">
          <div><dt>Behavior</dt><dd>Unit tests and Behave component, browser, and opt-in live-dependency scenarios</dd></div>
          <div><dt>Future findings</dt><dd>Daily Trivy scans include unfixed findings; trusted default-branch runs create or update issues</dd></div>
          <div><dt>Updates</dt><dd>Weekly Dependabot proposals; advisory issues stay open until deployment exposure is reviewed</dd></div>
        </dl>
      </section>
    </div>
  );
}
