import { useEffect, useMemo, useState, type FormEvent } from "react";
import {
  appCheckConfigured,
  request,
  watchSessionToken,
} from "./api";
import { ProjectOverview, ProjectSetup } from "./ProjectStory";
import initialResources from "../../job-source-resource-profiles.json";
import { dump } from "js-yaml";
import { resultsCsv, resultsWorkbook } from "./resultsExport";

interface Session {
  token: string;
  expires_at: number;
  expires_in: number;
}

interface ProfileValidation {
  valid: boolean;
  profile: Record<string, unknown>;
  sanitized_yaml: string;
}

interface ResourceValidation {
  valid: boolean;
  resources: { resources: Array<Record<string, unknown>> };
}

interface Job {
  source_id: string;
  source: string;
  title: string;
  company: string;
  location: string;
  url: string;
  description: string;
  posting_date: string;
  filter_status: "passed" | "excluded" | "review";
  exclusion_reasons: string[];
  verification_status?: string;
  evidence_url?: string;
  retrieved_at?: string;
}

interface SearchResponse {
  complete: boolean;
  raw_results: Job[];
  results: Job[];
  source_errors: Array<{ source_id: string; message: string }>;
  counts: {
    raw: number;
    duplicates: number;
    excluded_by_reason: Record<string, number>;
    passed: number;
    needs_review: number;
  };
}

const INITIAL_RESOURCES = JSON.stringify(initialResources, null, 2);

interface NamedProfile {
  name: string;
  profile: Record<string, unknown>;
}

function asRecord(value: unknown): Record<string, unknown> | undefined {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : undefined;
}

function getNamedProfiles(document: Record<string, unknown>): NamedProfile[] {
  const profiles = document.profiles;
  if (Array.isArray(profiles)) {
    return profiles.map((value) => {
      const record = asRecord(value);
      if (!record || typeof record.name !== "string") {
        throw new Error("Every profile in the pasted file must have a name.");
      }
      const profile = { ...record };
      delete profile.name;
      return { name: record.name, profile };
    });
  }
  const profileMap = asRecord(profiles);
  if (profileMap) {
    return Object.entries(profileMap).map(([name, value]) => {
      const profile = asRecord(value);
      if (!profile) throw new Error(`Profile "${name}" must be a mapping.`);
      return { name, profile };
    });
  }
  throw new Error("The YAML must contain a profiles mapping or list.");
}

function mergeProfileDocuments(
  existing: Record<string, unknown> | undefined,
  incoming: Record<string, unknown>,
): {
  document: Record<string, unknown>;
  addedNames: string[];
  renamedNames: string[];
  activeProfile: string;
} {
  const mergedProfiles = new Map<string, Record<string, unknown>>();
  for (const entry of existing ? getNamedProfiles(existing) : []) {
    if (mergedProfiles.has(entry.name)) {
      throw new Error(`The current profile file contains duplicate name "${entry.name}".`);
    }
    mergedProfiles.set(entry.name, entry.profile);
  }

  const incomingProfiles = getNamedProfiles(incoming);
  const addedNames: string[] = [];
  const renamedNames: string[] = [];
  const resolvedNames = new Map<string, string>();
  for (const entry of incomingProfiles) {
    let name = entry.name;
    let suffix = 2;
    while (mergedProfiles.has(name)) name = `${entry.name} (${suffix++})`;
    if (name !== entry.name) renamedNames.push(`${entry.name} → ${name}`);
    mergedProfiles.set(name, entry.profile);
    addedNames.push(name);
    if (!resolvedNames.has(entry.name)) resolvedNames.set(entry.name, name);
  }

  const requestedActive = typeof incoming.active_profile === "string"
    ? incoming.active_profile
    : incomingProfiles[0]?.name;
  const activeProfile = requestedActive
    ? resolvedNames.get(requestedActive) ?? addedNames[0]
    : addedNames[0];
  if (!activeProfile) throw new Error("The pasted file contains no profiles to add.");

  return {
    document: {
      ...(existing ?? {}),
      profiles: Object.fromEntries(mergedProfiles),
      active_profile: activeProfile,
    },
    addedNames,
    renamedNames,
    activeProfile,
  };
}

function downloadText(name: string, text: string, type: string) {
  downloadBlob(name, new Blob([text], { type }));
}

function downloadBlob(name: string, blob: Blob) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const PAGE_TABS = [
  { id: "overview", label: "What this is" },
  { id: "workbench", label: "Job workbench" },
  { id: "setup", label: "How it’s set up" },
] as const;
type PageTab = typeof PAGE_TABS[number]["id"];

function App() {
  const [activeTab, setActiveTab] = useState<PageTab>("overview");
  const [session, setSession] = useState<Session>();
  const [remainingSeconds, setRemainingSeconds] = useState(0);
  const [profileYaml, setProfileYaml] = useState("");
  const [profileImportYaml, setProfileImportYaml] = useState("");
  const [resourcesJson, setResourcesJson] = useState(INITIAL_RESOURCES);
  const [resourceImportJson, setResourceImportJson] = useState("");
  const [profileValidation, setProfileValidation] = useState<ProfileValidation>();
  const [resourceValidation, setResourceValidation] = useState<ResourceValidation>();
  const [profilesExpanded, setProfilesExpanded] = useState(true);
  const [resourcesExpanded, setResourcesExpanded] = useState(true);
  const [selectedProfile, setSelectedProfile] = useState("");
  const [profileFilePrompt, setProfileFilePrompt] = useState("");
  const [profileFilePromptLoading, setProfileFilePromptLoading] = useState(true);
  const [profileFilePromptError, setProfileFilePromptError] = useState("");
  const [resourceFilePrompt, setResourceFilePrompt] = useState("");
  const [resourceFilePromptLoading, setResourceFilePromptLoading] = useState(true);
  const [resourceFilePromptError, setResourceFilePromptError] = useState("");
  const [search, setSearch] = useState<SearchResponse>();
  const [jobFilter, setJobFilter] = useState("all");
  const [exportFormat, setExportFormat] = useState<"xlsx" | "csv">("xlsx");
  const [exportScope, setExportScope] = useState("visible");
  const [searchProfileName, setSearchProfileName] = useState("Everything");
  const [searchCompletedAt, setSearchCompletedAt] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [canReconnectSession, setCanReconnectSession] = useState(false);
  const [busy, setBusy] = useState(false);

  const profileNames = useMemo(() => {
    const profiles = profileValidation?.profile.profiles;
    if (profiles && !Array.isArray(profiles)) return Object.keys(profiles);
    if (Array.isArray(profiles)) {
      return profiles
        .map((profile) => (typeof profile.name === "string" ? profile.name : ""))
        .filter(Boolean);
    }
    return [];
  }, [profileValidation]);

  async function loadProfileFilePrompt() {
    setProfileFilePromptLoading(true);
    setProfileFilePromptError("");
    try {
      const result = await request<{ prompt: string }>("/api/profile/prompt");
      if (!result.prompt.trim()) throw new Error("The external profile prompt was empty.");
      setProfileFilePrompt(result.prompt);
    } catch (reason) {
      setProfileFilePromptError(
        reason instanceof Error ? reason.message : "Could not load the external profile prompt.",
      );
    } finally {
      setProfileFilePromptLoading(false);
    }
  }

  async function copyProfileFilePrompt() {
    try {
      if (!navigator.clipboard?.writeText) {
        throw new Error("Clipboard access is unavailable in this browser.");
      }
      await navigator.clipboard.writeText(profileFilePrompt);
      setNotice("Profile prompt copied. Paste it into your external AI tool.");
    } catch (reason) {
      handleError(reason);
    }
  }

  async function loadResourceFilePrompt() {
    setResourceFilePromptLoading(true);
    setResourceFilePromptError("");
    try {
      const result = await request<{ prompt: string }>("/api/resources/prompt");
      if (!result.prompt.trim()) throw new Error("The external resource prompt was empty.");
      setResourceFilePrompt(result.prompt);
    } catch (reason) {
      setResourceFilePromptError(
        reason instanceof Error ? reason.message : "Could not load the external resource prompt.",
      );
    } finally {
      setResourceFilePromptLoading(false);
    }
  }

  async function copyResourceFilePrompt() {
    try {
      if (!navigator.clipboard?.writeText) {
        throw new Error("Clipboard access is unavailable in this browser.");
      }
      await navigator.clipboard.writeText(resourceFilePrompt);
      setNotice("Resource prompt copied. Paste it into your external AI tool.");
    } catch (reason) {
      handleError(reason);
    }
  }

  async function beginSession() {
    setBusy(true);
    setError("");
    try {
      const newSession = await request<Session>("/api/session", { method: "POST" });
      setSession(newSession);
      setRemainingSeconds(newSession.expires_in);
      setCanReconnectSession(false);
      setNotice("Private session started. Work stays in this tab and expires in 30 minutes.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not start a private session.");
    } finally {
      setBusy(false);
    }
  }

  function clearSessionData() {
    setSession(undefined);
    setRemainingSeconds(0);
    setCanReconnectSession(false);
    setProfileYaml("");
    setProfileImportYaml("");
    setResourcesJson(INITIAL_RESOURCES);
    setResourceImportJson("");
    setProfileValidation(undefined);
    setResourceValidation(undefined);
    setSelectedProfile("");
    setSearch(undefined);
  }

  useEffect(() => {
    void beginSession();
  }, []);

  useEffect(() => {
    void loadProfileFilePrompt();
  }, []);

  useEffect(() => {
    void loadResourceFilePrompt();
  }, []);

  useEffect(
    () =>
      watchSessionToken((token) =>
        setSession((current) => (current ? { ...current, token } : current)),
      ),
    [],
  );

  useEffect(() => {
    if (!session) return;
    const timer = window.setInterval(() => {
      const seconds = Math.max(0, session.expires_at - Math.floor(Date.now() / 1000));
      setRemainingSeconds(seconds);
      if (seconds === 0) {
        clearSessionData();
        setNotice("The session expired. In-memory work was cleared.");
      }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [session]);

  function handleError(reason: unknown) {
    const message = reason instanceof Error ? reason.message : "The request could not be completed.";
    setError(message);
    setCanReconnectSession(
      /session expired|failed to fetch|network error|network request failed|load failed/i.test(
        message,
      ),
    );
  }

  async function validateProfileText(raw: string): Promise<ProfileValidation> {
    if (!session) throw new Error("Session expired; start a new session.");
    const result = await request<ProfileValidation>(
      "/api/profile/validate",
      { method: "POST", body: JSON.stringify({ profile_yaml: raw }) },
      session.token,
    );
    return result;
  }

  async function applyProfileYaml(raw: string, preferredName: string, successNotice: string) {
    if (!session) return;
    const result = await validateProfileText(raw);
    const profiles = result.profile.profiles;
    const profileNames = profiles && Array.isArray(profiles)
      ? profiles.map((profile) => String(profile.name ?? ""))
      : Object.keys((profiles as Record<string, unknown>) ?? {});
    const selected = profileNames.includes(preferredName)
      ? preferredName
      : typeof result.profile.active_profile === "string"
        ? result.profile.active_profile
        : profileNames[0] ?? "";
    setProfileValidation(result);
    setProfileYaml(result.sanitized_yaml);
    setSelectedProfile(selected);
    setNotice(successNotice);
  }

  async function validateProfile(event: FormEvent) {
    event.preventDefault();
    if (!session) return;
    setBusy(true);
    setError("");
    try {
      await applyProfileYaml(
        profileYaml,
        selectedProfile,
        "Profile validated.",
      );
    } catch (reason) {
      handleError(reason);
    } finally {
      setBusy(false);
    }
  }

  async function importProfiles(event: FormEvent) {
    event.preventDefault();
    if (!session || !profileImportYaml.trim()) return;
    setBusy(true);
    setError("");
    try {
      const imported = await validateProfileText(profileImportYaml);
      const existing = profileYaml.trim()
        ? await validateProfileText(profileYaml)
        : undefined;
      const merged = mergeProfileDocuments(existing?.profile, imported.profile);
      const renamedNotice = merged.renamedNames.length > 0
        ? ` Name conflicts were preserved as: ${merged.renamedNames.join(", ")}.`
        : "";
      await applyProfileYaml(
        dump(merged.document, { noRefs: true, lineWidth: 100 }),
        merged.activeProfile,
        `Added ${merged.addedNames.length} profile${merged.addedNames.length === 1 ? "" : "s"} to the combined file.${renamedNotice}`,
      );
      setProfileImportYaml("");
    } catch (reason) {
      handleError(reason);
    } finally {
      setBusy(false);
    }
  }

  async function validateResources(event: FormEvent) {
    event.preventDefault();
    if (!session) return;
    setBusy(true);
    setError("");
    try {
      const resources = JSON.parse(resourcesJson) as Record<string, unknown>;
      const result = await request<ResourceValidation>(
        "/api/resources/validate",
        { method: "POST", body: JSON.stringify({ resources }) },
        session.token,
      );
      setResourceValidation(result);
      setResourcesJson(JSON.stringify(result.resources, null, 2));
      setNotice("Resource catalog validated. Add only sources you are authorized to use.");
    } catch (reason) {
      handleError(reason);
    } finally {
      setBusy(false);
    }
  }

  async function addResources(event: FormEvent) {
    event.preventDefault();
    if (!session) return;
    setBusy(true);
    setError("");
    try {
      const candidate = asRecord(JSON.parse(resourceImportJson));
      if (!candidate || (!Array.isArray(candidate.resources) && !Array.isArray(candidate.profiles))) {
        throw new Error("Paste a JSON object containing a resources or source profiles array.");
      }
      const imported = await request<ResourceValidation>(
        "/api/resources/validate",
        { method: "POST", body: JSON.stringify({ resources: candidate }) },
        session.token,
      );
      const currentValidation = await request<ResourceValidation>(
        "/api/resources/validate",
        { method: "POST", body: JSON.stringify({ resources: JSON.parse(resourcesJson) }) },
        session.token,
      );
      const current = currentValidation.resources;
      const existingResources = current.resources;
      const additions = imported.resources.resources.filter((candidateResource) =>
        !existingResources.some((existingResource) =>
          (
            typeof candidateResource.id === "string" &&
            existingResource.id === candidateResource.id
          ) ||
          (
            candidateResource.category === "job_board" &&
            existingResource.category === "job_board" &&
            existingResource.adapter === candidateResource.adapter &&
            (
              (
                typeof candidateResource.board_token === "string" &&
                existingResource.board_token === candidateResource.board_token
              ) ||
              (
                typeof candidateResource.feed_url === "string" &&
                existingResource.feed_url === candidateResource.feed_url
              )
            )
          ),
        ),
      );
      if (additions.length === 0) {
        setNotice("All pasted resources are already in your catalog.");
        return;
      }
      const merged = {
        ...current,
        resources: [...existingResources, ...additions],
      };
      const result = await request<ResourceValidation>(
        "/api/resources/validate",
        { method: "POST", body: JSON.stringify({ resources: merged }) },
        session.token,
      );
      setResourceValidation(result);
      setResourcesJson(JSON.stringify(result.resources, null, 2));
      setResourceImportJson("");
      setNotice(
        `${additions.length} resource${additions.length === 1 ? "" : "s"} added to your catalog.`,
      );
    } catch (reason) {
      handleError(reason);
    } finally {
      setBusy(false);
    }
  }

  async function downloadProfile() {
    if (!session) return;
    setBusy(true);
    try {
      const result = await request<ProfileValidation>(
        "/api/profile/validate",
        { method: "POST", body: JSON.stringify({ profile_yaml: profileYaml }) },
        session.token,
      );
      setProfileYaml(result.sanitized_yaml);
      downloadText("profile.yaml", result.sanitized_yaml, "text/yaml");
    } catch (reason) {
      handleError(reason);
    } finally {
      setBusy(false);
    }
  }

  async function downloadResources() {
    if (!session) return;
    setBusy(true);
    try {
      const resources = JSON.parse(resourcesJson) as Record<string, unknown>;
      const result = await request<ResourceValidation>(
        "/api/resources/validate",
        { method: "POST", body: JSON.stringify({ resources }) },
        session.token,
      );
      const validatedJson = JSON.stringify(result.resources, null, 2);
      setResourcesJson(validatedJson);
      downloadText("resources.json", validatedJson, "application/json");
    } catch (reason) {
      handleError(reason);
    } finally {
      setBusy(false);
    }
  }

  async function exportWorkingFiles() {
    await downloadProfile();
    await downloadResources();
  }

  async function runSearch() {
    if (!session || (profileYaml.trim() && !profileValidation) || !resourceValidation) return;
    setBusy(true);
    setError("");
    setSearch(undefined);
    try {
      const jobBoardResources = resourceValidation.resources.resources.filter(
        (resource) => resource.category === "job_board",
      );
      if (jobBoardResources.length === 0) {
        setSearch(undefined);
        throw new Error(
          "No searchable job sources are configured. Use GlobalJobs or Built In from the catalog, an employer board, or an approved feed.",
        );
      }
      const result = await request<SearchResponse>(
        "/api/jobs/search",
        {
          method: "POST",
          body: JSON.stringify({
            profile: profileYaml.trim() ? profileValidation!.profile : {},
            resources: { resources: jobBoardResources },
            profile_name: profileYaml.trim() ? selectedProfile || undefined : undefined,
          }),
        },
        session.token,
      );
      setSearchProfileName(profileYaml.trim() ? selectedProfile || "Selected profile" : "Everything");
      setSearchCompletedAt(new Date().toISOString());
      setSearch(result);
      setNotice(result.complete
        ? "Search completed using free public sources. Application status is unverified."
        : "Search incomplete. Review the source errors below; failed sources have no confirmed result count.");
    } catch (reason) {
      handleError(reason);
    } finally {
      setBusy(false);
    }
  }

  const searchableSourceCount = resourceValidation?.resources.resources.filter(
    (resource) => resource.category === "job_board",
  ).length ?? 0;

  const visibleJobs = (search?.results ?? []).filter(
    (job) => jobFilter === "all" || job.filter_status === jobFilter,
  );
  async function downloadResults() {
    if (!search || !session || busy) return;
    const rows = exportScope === "all" ? search.results : visibleJobs;
    if (!rows.length) return;
    setBusy(true);
    setError("");
    try {
      const exportedAt = new Date().toISOString();
      const name = `job-results-${exportScope}-${exportedAt.replace(/[:.]/g, "-")}`;
      if (exportFormat === "csv") {
        downloadText(`${name}.csv`, resultsCsv(rows), "text/csv;charset=utf-8");
      } else {
        const blob = await resultsWorkbook(rows, {
          profile: searchProfileName, completedAt: searchCompletedAt, exportedAt,
          scope: exportScope === "all" ? "All deduplicated results" : `Current view: ${jobFilter}`,
          complete: search.complete, counts: search.counts, sourceErrors: search.source_errors,
        });
        downloadBlob(`${name}.xlsx`, blob);
      }
      setNotice(`Downloaded ${rows.length} result${rows.length === 1 ? "" : "s"}. Open in Excel or import the file into Google Sheets.`);
    } catch (reason) {
      handleError(reason);
    } finally {
      setBusy(false);
    }
  }

  const sessionTime = `${String(Math.floor(remainingSeconds / 60)).padStart(2, "0")}:${String(
    remainingSeconds % 60,
  ).padStart(2, "0")}`;

  return (
    <main className="shell">
      <header className="topbar">
        <a className="brand" href="#top" aria-label="SPARKTACUS home">
          SPARKTACUS<span>JOB WORKBENCH</span>
        </a>
        <div className="session-state">
          <span className={session ? "status-dot live" : "status-dot"} />
          <span>{session ? `PRIVATE SESSION · ${sessionTime}` : "SESSION OFFLINE"}</span>
          {!session && (
            <button className="button button-small" disabled={busy} onClick={() => void beginSession()}>
              Start session
            </button>
          )}
        </div>
      </header>

      <div className="page-tabs" role="tablist" aria-label="Explore SPARKTACUS">
        {PAGE_TABS.map((tab, index) => (
          <button key={tab.id} id={`tab-${tab.id}`} role="tab" type="button"
            aria-selected={activeTab === tab.id} aria-controls={`page-${tab.id}`}
            tabIndex={activeTab === tab.id ? 0 : -1}
            onClick={() => setActiveTab(tab.id)}
            onKeyDown={(event) => {
              let next = index;
              if (event.key === "ArrowRight") next = (index + 1) % PAGE_TABS.length;
              else if (event.key === "ArrowLeft") next = (index + PAGE_TABS.length - 1) % PAGE_TABS.length;
              else if (event.key === "Home") next = 0;
              else if (event.key === "End") next = PAGE_TABS.length - 1;
              else return;
              event.preventDefault();
              setActiveTab(PAGE_TABS[next].id);
              document.getElementById(`tab-${PAGE_TABS[next].id}`)?.focus();
            }}
          >{tab.label}</button>
        ))}
      </div>
      <section id="page-overview" role="tabpanel" aria-labelledby="tab-overview" hidden={activeTab !== "overview"} tabIndex={0}>
        <ProjectOverview openWorkbench={() => { setActiveTab("workbench"); document.getElementById("tab-workbench")?.focus(); }} />
      </section>
      <section id="page-setup" role="tabpanel" aria-labelledby="tab-setup" hidden={activeTab !== "setup"} tabIndex={0}>
        <ProjectSetup />
      </section>
      <section id="page-workbench" role="tabpanel" aria-labelledby="tab-workbench" hidden={activeTab !== "workbench"} tabIndex={0}>
      <section className="hero" id="top">
        <div>
          <p className="eyebrow">JOB WORKBENCH</p>
          <h1>Search jobs</h1>
          <p className="hero-copy">
            Search approved job sources and manage your profiles without an account, database,
            or content history.
          </p>
        </div>
        <div className="hero-mark" aria-hidden="true">S.</div>
      </section>

      <aside className="privacy-banner">
        <div className="privacy-icon">◈</div>
        <div>
          <strong>Tab-only session · auto expires in 30 minutes</strong>
          <p>
            Profiles and source catalogs stay in this tab and are sent to the service for validation
            and searching. The service does not store their content.
          </p>
        </div>
        <span className="privacy-chip">NO CONTENT STORAGE</span>
      </aside>

      {!appCheckConfigured() && (
        <div className="config-banner">
          App Check is not configured in this frontend build. Local development works when the
          backend does not require it; production requires the Firebase public client settings.
        </div>
      )}
      {session && remainingSeconds <= 300 && remainingSeconds > 0 && (
        <div className="config-banner" role="status">
          This session ends in {Math.ceil(remainingSeconds / 60)} minutes. Download any reusable
          profile or resource files before expiry.
        </div>
      )}
      {notice && <div className="notice" role="status">{notice}</div>}
      {error && (
        <div className="error" role="alert">
          <span>{error}</span>
          {canReconnectSession && (
            <button
              className="button button-secondary"
              disabled={busy}
              onClick={() => void beginSession()}
            >Start a new session and keep this tab's work</button>
          )}
        </div>
      )}

      <section className="workbench-grid">
        <article className="panel profile-panel">
          <button
            className="panel-heading panel-heading-toggle"
            type="button"
            aria-expanded={profilesExpanded}
            aria-controls="profiles-panel-content"
            aria-label={`${profilesExpanded ? "Collapse" : "Expand"} Profiles section`}
            onClick={() => setProfilesExpanded((expanded) => !expanded)}
          >
            <span className="step">01</span>
            <span className="panel-heading-copy">
              <span className="eyebrow">SEARCH SETUP</span>
              <span className="panel-heading-title" role="heading" aria-level={2}>Profiles</span>
            </span>
            <span className="panel-tag">YAML</span>
            <span className="panel-toggle-icon" aria-hidden="true">{profilesExpanded ? "−" : "+"}</span>
          </button>
          <div className="panel-content" id="profiles-panel-content" hidden={!profilesExpanded}>
          <p className="panel-copy">Separate job-search details from conditions that include or exclude postings.</p>
          <div className="external-prompt">
            <div className="button-row external-prompt-heading">
              <label htmlFor="external-profile-prompt">Prompt for Gemini or another AI tool</label>
              <button
                className="button button-small button-secondary"
                type="button"
                disabled={profileFilePromptLoading || Boolean(profileFilePromptError)}
                onClick={() => void copyProfileFilePrompt()}
              >Copy prompt</button>
            </div>
            {profileFilePromptError && (
              <div className="error" role="alert">
                <span>Could not load the external prompt: {profileFilePromptError}</span>
                <button
                  className="button button-secondary"
                  type="button"
                  onClick={() => void loadProfileFilePrompt()}
                >Retry</button>
              </div>
            )}
            <textarea
              id="external-profile-prompt"
              className="external-prompt-area"
              aria-describedby="external-profile-prompt-help"
              readOnly
              value={profileFilePromptLoading ? "Loading prompt…" : profileFilePrompt}
              spellCheck={false}
            />
            <p className="hint" id="external-profile-prompt-help">
              Copy this prompt into another AI tool and send your job-search request. Review that
              provider's privacy settings before sharing personal details. After any clarification,
              paste the returned YAML into the field below to add it to this file.
            </p>
          </div>
          <form onSubmit={(event) => void importProfiles(event)}>
            <label htmlFor="profile-import-yaml">Paste generated profile.yaml to add profile(s)</label>
            <textarea
              id="profile-import-yaml"
              className="short-area"
              spellCheck={false}
              value={profileImportYaml}
              onChange={(event) => setProfileImportYaml(event.target.value)}
              placeholder="Paste the YAML returned by your AI tool here"
              maxLength={64 * 1024}
            />
            <p className="hint">
              Existing profiles are kept in the combined file. Duplicate names are imported with a
              numbered suffix instead of replacing existing profiles.
            </p>
            <button
              className="button button-primary"
              disabled={!session || busy || !profileImportYaml.trim()}
            >Add profile(s) to combined file</button>
          </form>
          <form onSubmit={(event) => void validateProfile(event)}>
            <label htmlFor="profile-yaml">Combined profile.yaml</label>
            <p className="hint">Leave blank to search all jobs in your configured sources. Empty criteria apply no restrictions.</p>
            <label className="file-picker">
              <span>Upload profile.yaml</span>
              <input
                type="file"
                accept=".yaml,.yml,text/yaml,text/plain"
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  if (file) {
                    void file.text().then((text) => {
                      setProfileYaml(text);
                      setProfileValidation(undefined);
                    }).catch(handleError);
                  }
                }}
              />
            </label>
            <textarea
              id="profile-yaml"
              spellCheck={false}
              value={profileYaml}
              onChange={(event) => {
                setProfileYaml(event.target.value);
                setProfileValidation(undefined);
              }}
            />
            <div className="button-row">
              <button className="button button-primary" disabled={!session || busy}>Validate profile</button>
              <button
                className="button button-secondary"
                type="button"
                disabled={!session || busy || !profileYaml.trim()}
                onClick={() => void downloadProfile()}
              >Download YAML</button>
            </div>
          </form>
          {profileValidation && profileNames.length > 1 && (
            <label className="select-label">
              Active profile
              <select
                value={selectedProfile}
                onChange={(event) => setSelectedProfile(event.target.value)}
              >
                {profileNames.map((name) => <option key={name}>{name}</option>)}
              </select>
            </label>
          )}
          {profileValidation && <p className="success-line">✓ Profile is ready for search.</p>}
          </div>
        </article>

        <article className="panel resources-panel">
          <button
            className="panel-heading panel-heading-toggle"
            type="button"
            aria-expanded={resourcesExpanded}
            aria-controls="resources-panel-content"
            aria-label={`${resourcesExpanded ? "Collapse" : "Expand"} Resources section`}
            onClick={() => setResourcesExpanded((expanded) => !expanded)}
          >
            <span className="step">02</span>
            <span className="panel-heading-copy">
              <span className="eyebrow">SOURCE CATALOG</span>
              <span className="panel-heading-title" role="heading" aria-level={2}>Resources</span>
            </span>
            <span className="panel-tag">JSON</span>
            <span className="panel-toggle-icon" aria-hidden="true">{resourcesExpanded ? "−" : "+"}</span>
          </button>
          <div className="panel-content" id="resources-panel-content" hidden={!resourcesExpanded}>
          <p className="panel-copy">
            The default catalog includes free Built In and GlobalJobs retrieval. Other sources remain references
            until a supported adapter is configured. Only resources marked <code>job_board</code> are searched.
          </p>
          <div className="external-prompt">
            <div className="button-row external-prompt-heading">
              <label htmlFor="external-resource-prompt">Prompt for Gemini or another AI tool</label>
              <button
                className="button button-small button-secondary"
                type="button"
                disabled={resourceFilePromptLoading || Boolean(resourceFilePromptError)}
                onClick={() => void copyResourceFilePrompt()}
              >Copy prompt</button>
            </div>
            {resourceFilePromptError && (
              <div className="error" role="alert">
                <span>Could not load the external prompt: {resourceFilePromptError}</span>
                <button
                  className="button button-secondary"
                  type="button"
                  onClick={() => void loadResourceFilePrompt()}
                >Retry</button>
              </div>
            )}
            <textarea
              id="external-resource-prompt"
              className="external-prompt-area"
              aria-describedby="external-resource-prompt-help"
              readOnly
              value={resourceFilePromptLoading ? "Loading prompt…" : resourceFilePrompt}
              spellCheck={false}
            />
            <p className="hint" id="external-resource-prompt-help">
              Copy this prompt to an external AI tool to prepare your source catalog. Verify sources
              independently before adding them; this step validates JSON only. Sources are contacted
              when you search for jobs.
            </p>
          </div>
          <form onSubmit={(event) => void addResources(event)}>
            <label htmlFor="resource-import-json">Paste externally verified resources.json</label>
            <textarea
              id="resource-import-json"
              className="short-area"
              spellCheck={false}
              value={resourceImportJson}
              onChange={(event) => setResourceImportJson(event.target.value)}
              placeholder={'{"resources":[{"category":"job_board","id":"greenhouse-example","name":"Example employer","adapter":"greenhouse","board_token":"example"}]}'}
              maxLength={2 * 1024 * 1024}
            />
            <button
              className="button button-secondary"
              disabled={!session || busy || !resourceImportJson.trim()}
            >Add to catalog</button>
          </form>
          <form onSubmit={(event) => void validateResources(event)}>
            <label htmlFor="resources-json">resources.json</label>
            <label className="file-picker">
              <span>Upload resources.json</span>
              <input
                type="file"
                accept=".json,application/json"
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  if (file) {
                    void file.text().then((text) => {
                      setResourcesJson(text);
                      setResourceValidation(undefined);
                    }).catch(handleError);
                  }
                }}
              />
            </label>
            <textarea
              id="resources-json"
              className="code-area"
              spellCheck={false}
              value={resourcesJson}
              onChange={(event) => {
                setResourcesJson(event.target.value);
                setResourceValidation(undefined);
              }}
            />
            <div className="button-row">
              <button className="button button-primary" disabled={!session || busy}>Validate catalog JSON</button>
              <button
                className="button button-secondary"
                type="button"
                disabled={!session || busy}
                onClick={() => void downloadResources()}
              >Download JSON</button>
            </div>
          </form>
          <p className="hint">Catalog validation checks structure only. Searches support free Built In and GlobalJobs retrieval, Greenhouse and Lever employer boards, and operator-approved RSS/JSON feeds with publisher permission and attribution.</p>
          {resourceValidation && (
            <>
              <p className="success-line">Catalog validated: {searchableSourceCount} searchable sources · {resourceValidation.resources.resources.length - searchableSourceCount} source references.</p>
              {searchableSourceCount === 0 && <p className="hint">Use GlobalJobs or Built In from the catalog, or add an employer board for free direct searches.</p>}
              <ul>
                {resourceValidation.resources.resources.map((resource, index) => {
                  const sourceUrl = resource.site_url ?? resource.current_openings_url ?? resource.docs_url ?? resource.endpoint;
                  const url = typeof sourceUrl === "string" && /^https:\/\//i.test(sourceUrl)
                    ? sourceUrl : undefined;
                  return (
                    <li key={String(resource.id ?? index)}>
                      {url ? <a href={url} target="_blank" rel="noreferrer">{String(resource.name ?? resource.id)}</a> : String(resource.name ?? resource.id)}
                      {" — "}{resource.category === "job_board" ? "Searchable" : String(resource.connection_status ?? "Reference only")}
                    </li>
                  );
                })}
              </ul>
            </>
          )}
          </div>
        </article>
      </section>

      <section className="panel search-panel">
        <div className="panel-heading">
          <span className="step">03</span>
          <div><p className="eyebrow">DISCOVERY</p><h2>Search jobs</h2></div>
        </div>
        <div className="search-controls">
          <div>
            <p>Search free public RSS/HTML sources and configured employer boards. Up to five sources and 25 listings per source; profile filters apply to that sample.</p>
            <p className="hint">No search-provider API key or paid model calls. Sources without a supported public adapter remain reference links.</p>
          </div>
          <button
            className="button button-primary button-search"
            disabled={!session || (Boolean(profileYaml.trim()) && !profileValidation) || !resourceValidation || busy}
            onClick={() => void runSearch()}
          >{busy ? "Working…" : "Run private search"} <span>↗</span></button>
        </div>
        {search && (
          <>
            <div className="count-grid">
              <Count value={search.counts.raw} label="RAW RESULTS" />
              <Count value={search.counts.duplicates} label="DUPLICATES" />
              <Count value={search.counts.passed} label="PASSED FILTERS" />
              <Count value={search.counts.needs_review} label="NEEDS REVIEW" />
            </div>
            {Object.entries(search.counts.excluded_by_reason).length > 0 && (
              <div className="excluded-counts">
                {Object.entries(search.counts.excluded_by_reason).map(([reason, count]) => (
                  <span key={reason}>{reason}: <b>{count}</b></span>
                ))}
              </div>
            )}
            {search.source_errors.length > 0 && (
              <div className="source-errors">
                {search.source_errors.map((source) => (
                  <p key={source.source_id}>{source.source_id}: {source.message}</p>
                ))}
              </div>
            )}
            <div className="results-toolbar">
              <h3>{visibleJobs.length} deduplicated roles</h3>
              <select aria-label="Filter results" value={jobFilter} onChange={(event) => setJobFilter(event.target.value)}>
                <option value="all">All results</option>
                <option value="passed">Passed</option>
                <option value="review">Needs review</option>
                <option value="excluded">Excluded</option>
              </select>
            </div>
            <section className="results-export" aria-label="Download search results">
              <h4>Download results</h4>
              <div className="export-controls">
                <label>Export rows
                  <select aria-label="Export rows" value={exportScope} disabled={busy} onChange={(event) => setExportScope(event.target.value)}>
                    <option value="visible">Current view ({visibleJobs.length})</option>
                    <option value="all">All results ({search.results.length})</option>
                  </select>
                </label>
                <label>File format
                  <select aria-label="Export format" value={exportFormat} disabled={busy} onChange={(event) => setExportFormat(event.target.value as "xlsx" | "csv")}>
                    <option value="xlsx">Excel workbook (.xlsx)</option>
                    <option value="csv">Google Sheets / CSV (.csv)</option>
                  </select>
                </label>
                <button className="button button-secondary" type="button" disabled={!session || busy || !(exportScope === "all" ? search.results.length : visibleJobs.length)} onClick={() => void downloadResults()}>Download spreadsheet</button>
              </div>
              <p className="hint">Files are created in this browser. Open .xlsx in Excel, or use File → Import → Upload in Google Sheets. Excel includes a search-summary sheet; CSV contains the selected job rows.</p>
              {!search.complete && <p className="hint">This search is incomplete. Downloads contain available results; the Excel summary lists source errors.</p>}
            </section>
            <div className="job-list">
              {visibleJobs.map((job) => (
                <article className="job-card" key={`${job.source_id}-${job.url}`}>
                  <div className="job-card-main">
                    <span className={`result-state ${job.filter_status}`}>{job.filter_status}</span>
                    <h3>{job.title}</h3>
                    <p>{job.company} <span>·</span> {job.location}</p>
                    <small>{job.source} · {job.posting_date}</small>
                    {job.verification_status && <small>{job.verification_status}</small>}
                    {job.exclusion_reasons.length > 0 && <small className="reasons">{job.exclusion_reasons.join(" · ")}</small>}
                  </div>
                  <div className="job-actions">
                    <a href={job.url} target="_blank" rel="noreferrer">View posting ↗</a>
                  </div>
                </article>
              ))}
              {visibleJobs.length === 0 && <p className="empty-state">No roles match this view.</p>}
            </div>
          </>
        )}
      </section>

      <footer className="footer">
        <p>SPARKTACUS <span>·</span> PRIVATE JOB SEARCH WORKBENCH</p>
        <div className="footer-actions">
          <button
            className="text-button"
            disabled={!session || busy || !profileYaml.trim()}
            onClick={() => void exportWorkingFiles()}
          >
            Export working files
          </button>
          <button className="text-button" disabled={busy} onClick={() => {
            clearSessionData();
            setNotice("Session ended. In-memory work was cleared.");
            void beginSession();
          }}>Clear &amp; restart</button>
        </div>
      </footer>
      </section>
    </main>
  );
}

function Count({ value, label }: { value: number; label: string }) {
  return <div className="count-card"><strong>{value}</strong><span>{label}</span></div>;
}

export { App };
