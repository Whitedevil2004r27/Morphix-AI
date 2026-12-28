import React, { useState, useEffect, useRef } from "react";
import {
  request,
  capabilities,
  health,
  revokeAnonymousSession,
  createAnonymousSession,
  submitAbuseReport,
} from "./api/client";
import { preferences, resetDrafts } from "./drafts";
import {
  buildCompletionBreakdown,
  deviceLabel,
  formatLiveProgress,
  formatStage,
} from "./processingTelemetry";
import {
  buildDiagnosticsViewModel,
  canRunAbuseReport,
  canRunWorkspaceWrite,
  createRequestGuard,
  executeSessionRevocation,
  hasStoredIssuedSession,
  loadDiagnosticsSnapshot,
} from "./serverStatus";

const active = (x) =>
  ![
    "completed",
    "failed",
    "cancelled",
    "expired",
    "corrupt",
    "missing",
  ].includes(x.state);

export function TimingBreakdown({ job, compact = false }) {
  const { summary, rows } = buildCompletionBreakdown(job);
  if (!rows.length) return null;
  return (
    <details className={"timing-breakdown" + (compact ? " compact" : "")}>
      <summary>
        <span>Timing breakdown</span>
        {summary && <small>{summary}</small>}
      </summary>
      <dl className="timing-grid">
        {rows.map((row) => (
          <React.Fragment key={row.label}>
            <dt>{row.label}</dt>
            <dd>
              <span>{row.value}</span>
              {row.note && <small> · {row.note}</small>}
            </dd>
          </React.Fragment>
        ))}
        <dt>MP4 export</dt>
        <dd>
          <span>Separate step</span>
          <small> · timed in Export Studio</small>
        </dd>
      </dl>
    </details>
  );
}

export function Processing({ p, retry, close }) {
  const [jobs, set] = useState([]),
    [meta, setMeta] = useState(null),
    [error, warn] = useState(""),
    [nowTick, setNowTick] = useState(() => Date.now());
  const seenRef = useRef({});
  useEffect(() => {
    const c = new AbortController();
    let timer;
    async function refresh() {
      let nextDelay = 1500;
      if (document.hidden) {
        nextDelay = 8000;
      } else {
        try {
          const { data } = await request("/workspace", { signal: c.signal });
          const ts = Date.now();
          const nextSeen = {};
          for (const item of data.jobs || []) {
            const sig = [
              item.state,
              item.frames_done ?? "",
              item.frames_total ?? "",
              item.stage_message ?? "",
            ].join("|");
            const prev = seenRef.current[item.id];
            nextSeen[item.id] =
              prev && prev.sig === sig ? prev : { sig, at: ts };
          }
          seenRef.current = nextSeen;
          set(data.jobs);
          setNowTick(ts);
          setMeta({
            active: data.active_jobs,
            maxActive: data.max_active_jobs,
            bytes: data.bytes,
            quota: data.storage_quota_bytes,
            hours: data.hours,
          });
          warn("");
          if (!data.active_jobs) nextDelay = 6000;
        } catch (e) {
          if (!c.signal.aborted) warn(e.message + " Reconnecting…");
        }
      }
      if (!c.signal.aborted) timer = setTimeout(refresh, nextDelay);
    }
    refresh();
    return () => {
      clearTimeout(timer);
      c.abort();
    };
  }, []);
  const queuedIds = jobs
    .filter((x) => x.state === "queued")
    .sort((a, b) => a.created_at.localeCompare(b.created_at))
    .map((x) => x.id);
  return (
    <section className="process">
      <h3>Processing center</h3>
      <p>
        Recent jobs in this workspace · One local worker handles all jobs.
        {meta &&
          ` Active ${meta.active}/${meta.maxActive || 2} · ${(meta.bytes / 1048576).toFixed(1)} MiB used · ${meta.hours}h retention.`}
      </p>
      {error && <p role="alert">{error}</p>}
      {!jobs.length && <p>No jobs found yet.</p>}
      {[...jobs]
        .sort((a, b) => Number(active(b)) - Number(active(a)))
        .map((x) => {
          const live = active(x),
            qPos = x.state === "queued" ? queuedIds.indexOf(x.id) + 1 : 0,
            exp = x.kind === "exports",
            det = x.kind === "detections",
            kind = exp ? "export" : det ? "detection" : "generation";
          const current = det
            ? x.video_id === p.serverVideoId
            : x.project_id === p.serverProjectId;
          const lastChanged = seenRef.current[x.id]?.at ?? nowTick;
          const isStale = Boolean(live && nowTick - lastChanged >= 5000);
          const info = formatLiveProgress(x, {
            kind,
            stale: isStale,
            cancelling: Boolean(x.cancel_requested && live),
            queuePosition: qPos,
          });
          const elapsedSec =
            typeof x.elapsed_ms === "number" && Number.isFinite(x.elapsed_ms) && x.elapsed_ms > 0
              ? (x.elapsed_ms / 1000).toFixed(2)
              : null;
          const providerText =
            x.execution_provider || x.device
              ? deviceLabel(x.device, x.execution_provider)
              : "Provider pending";
          return (
            <article key={x.id} data-stale={isStale ? "true" : undefined}>
              <div className="spread">
                <b>
                  {exp ? "Export (separate)" : det ? "Detection" : "Generation"} ·{" "}
                  {x.id.slice(0, 8)}
                </b>
                <small className={"process-badge" + (isStale ? " is-stale" : "")}>
                  {isStale ? "Stale" : formatStage(x.state)}
                </small>
              </div>
              <div className="process-primary">
                <strong>{info.stageHeadline}</strong>
                <small>
                  {[info.frameLabel, live ? info.etaLabel : null]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
              </div>
              {live && <progress max="1" value={info.progressValue} />}
              <small>
                {live
                  ? [info.rateLabel, info.elapsedLabel, providerText]
                      .filter(Boolean)
                      .join(" · ")
                  : [
                      elapsedSec
                        ? `${exp ? "Exported" : det ? "Analyzed" : "Generated"} in ${elapsedSec} s`
                        : null,
                      typeof x.fps === "number" && x.fps > 0 && elapsedSec
                        ? `${x.fps} ${exp ? "frames/s encode" : det ? "frames/s" : "frames/s avg"}`
                        : null,
                      providerText,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
              </small>
              {x.replaced_frames != null && (
                <small>
                  {x.replaced_frames} replaced · {x.skipped_frames} skipped
                </small>
              )}
              {!!x.restoration_rejected && (
                <small>
                  Detail recovery withheld on {x.restoration_rejected} crops.
                </small>
              )}
              {!!x.uncertain_frames && (
                <small>
                  Tracking uncertain on {x.uncertain_frames} frames. Review
                  those intervals.
                </small>
              )}
              {live && (
                <button
                  onClick={async () => {
                    try {
                      await request("/" + x.kind + "/" + x.id + "/cancel", {
                        method: "POST",
                      });
                    } catch (e) {
                      warn(e.message);
                    }
                  }}
                >
                  Cancel {x.id.slice(0, 8)}
                </button>
              )}
              {exp ? (
                <a href="#export" onClick={close}>
                  Open export history
                </a>
              ) : (
                !live &&
                current &&
                p.consent &&
                ["failed", "cancelled"].includes(x.state) && (
                  <button
                    onClick={() => {
                      close();
                      retry(det);
                    }}
                  >
                    Retry with current settings
                  </button>
                )
              )}
            </article>
          );
        })}
    </section>
  );
}
function saveDiagnostics(s) {
  // Never serialize a workspace response. It contains job and project identifiers.
  const report = {
    version: s.version,
    edition: s.edition,
    api: s.status,
    database: s.database,
    frontend: "loaded",
    cpu: s.cpu,
    installedRam: s.ram_bytes,
    availableRam: s.available_ram_bytes,
    freeDisk: s.disk_free_bytes,
    workspaceBytes: s.bytes,
    gpu: (s.nvidia || []).map(({ name, total_mib, used_mib }) => ({
      name,
      total_mib,
      used_mib,
    })),
    providers: s.execution_providers,
    loaded: s.loaded_provider,
    configured: s.active_execution_provider,
    activeJobs: s.active_jobs,
    models: Object.values(s.models || {}).map(({ name, verified, license }) => ({
      name,
      verified,
      license,
    })),
  };
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(report, null, 2)], { type: "application/json" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = "morphix-diagnostics.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}
export function Diagnostics({ api, initialSnapshot } = {}) {
  const [snapshot, setSnapshot] = useState(() =>
      initialSnapshot === undefined ? null : initialSnapshot,
    ),
    [checking, setChecking] = useState(initialSnapshot === undefined),
    [defaults, change] = useState(preferences),
    [message, tell] = useState(""),
    [revision, refresh] = useState(0);
  const guardRef = useRef(null);
  if (!guardRef.current) guardRef.current = createRequestGuard();
  const readHasIssuedSession = () =>
    api?.hasIssuedSession
      ? Boolean(api.hasIssuedSession())
      : hasStoredIssuedSession();
  const hasIssuedSession = readHasIssuedSession();
  const liveRef = useRef({
    snapshot,
    checking,
    activeJobs: 0,
    mounted: true,
  });

  useEffect(() => {
    if (initialSnapshot !== undefined && revision === 0) return undefined;
    const req = guardRef.current.next();
    setChecking(true);
    loadDiagnosticsSnapshot({
      signal: req.signal,
      fetchHealth: api?.health || health,
      fetchCapabilities: api?.capabilities || capabilities,
      fetchWorkspace:
        api?.fetchWorkspace || ((s) => request("/workspace", { signal: s })),
    }).then((next) => {
      if (!req.isCurrent() || next.aborted) return;
      setSnapshot(next);
      setChecking(false);
    });
    return () => guardRef.current.cancel();
  }, [revision]);

  useEffect(
    () => () => {
      liveRef.current.mounted = false;
    },
    [],
  );

  const vm = buildDiagnosticsViewModel(snapshot, {
    checking,
    hasIssuedSession,
  });
  liveRef.current.snapshot = snapshot;
  liveRef.current.checking = checking;
  liveRef.current.activeJobs = vm.activeJobs;
  const reqFn = api?.request || request;
  const revokeFn = api?.revokeAnonymousSession || revokeAnonymousSession;
  const createSessionFn = api?.createAnonymousSession || createAnonymousSession;
  const reportFn = api?.submitAbuseReport || submitAbuseReport;
  const resetDraftsFn = api?.resetDrafts || resetDrafts;

  async function action(path, method, body) {
    const live = liveRef.current;
    if (!live.mounted || !canRunWorkspaceWrite(live.snapshot, { checking: live.checking })) {
      return;
    }
    try {
      await reqFn(path, { method, body });
      if (!liveRef.current.mounted) return;
      tell(
        body
          ? "Retention saved for future uploads."
          : "Expired files and abandoned temporary uploads checked.",
      );
      refresh((v) => v + 1);
    } catch (e) {
      if (liveRef.current.mounted) tell(e.message);
    }
  }

  const statusMessage =
    message || (snapshot?.status === "offline" ? snapshot.error : "");
  const showWorkspaceControls = Boolean(
    snapshot?.status === "full" && snapshot?.workspace,
  );
  const showSessionControls = Boolean(
    snapshot?.capability?.connected && snapshot?.capability?.supportsSessions,
  );
  const showReportControls = Boolean(
    snapshot?.capability?.connected && snapshot?.capability?.supportsReports,
  );

  return (
    <section className="diagnostics">
      <h3>Morphix AI v1.0.0 · Local Research Preview</h3>
      <p>Studio loaded · {vm.headline}</p>
      {vm.summaryNote && <p>{vm.summaryNote}</p>}
      <button
        onClick={() => {
          tell("");
          refresh((v) => v + 1);
        }}
      >
        Refresh diagnostics
      </button>
      <p role="status">{statusMessage}</p>
      {vm.partialErrorMessages.map((err) => (
        <p key={err} role="alert">
          {err}
        </p>
      ))}
      {snapshot?.capability?.connected && (
        <>
          <dl>
            {vm.rows.map(([key, v]) => (
              <React.Fragment key={key}>
                <dt>{key}</dt>
                <dd>{v}</dd>
              </React.Fragment>
            ))}
          </dl>
          {vm.models && (
            <details>
              <summary>Model verification and licenses</summary>
              {Object.values(vm.models).map((m) => (
                <p key={m.name}>
                  {m.name} · {m.verified ? "Verified" : "Missing or invalid"} ·{" "}
                  {m.license}
                </p>
              ))}
            </details>
          )}
          {vm.canDownloadDiagnostics && vm.downloadPayload && (
            <>
              <button onClick={() => saveDiagnostics(vm.downloadPayload)}>
                Download diagnostics
              </button>
              <p>
                Includes hardware and storage totals. Excludes media, workspace
                keys and project details.
              </p>
            </>
          )}
          <h3>Defaults for new projects</h3>
          {Object.entries({
            device: [
              "auto",
              "cpu",
              ...(vm.dmlVerified ? ["dml"] : []),
              ...(vm.cudaVerified ? ["cuda"] : []),
            ],
            preset: ["balanced", "fast", "high"],
            resolution: ["Original", "480p", "720p", "1080p"],
            compression: ["High", "Standard", "Maximum"],
          }).map(([k, options]) => (
            <label key={k}>
              {k}
              <select
                value={defaults[k] || options[0]}
                onChange={(e) => {
                  const next = { ...defaults, [k]: e.target.value };
                  localStorage.morphixDefaults = JSON.stringify(next);
                  change(next);
                }}
              >
                {options.map((v) => (
                  <option key={v}>{v}</option>
                ))}
              </select>
            </label>
          ))}
          {showWorkspaceControls && (
            <>
              <form
                key={vm.hours}
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!canRunWorkspaceWrite(snapshot, { checking })) return;
                  action("/workspace", "PUT", {
                    hours: Number(e.target.hours.value),
                  });
                }}
              >
                <label>
                  Future upload retention in hours
                  <input
                    name="hours"
                    required
                    type="number"
                    disabled={!vm.canManageWorkspace}
                    defaultValue={vm.hours ?? 168}
                    min="1"
                    max={vm.retentionLimit ?? undefined}
                  />
                </label>
                <button disabled={!vm.canManageWorkspace}>
                  Save retention
                </button>
              </form>
              <button
                disabled={!vm.canManageWorkspace}
                onClick={() => action("/workspace/cleanup", "POST")}
              >
                Run scheduled cleanup now
              </button>
              <p>
                Checks expired server media and temporary uploads older than one
                hour. Browser drafts remain until deleted.
              </p>
            </>
          )}
          {showSessionControls && (
            <details>
              <summary>Anonymous workspace privacy &amp; session control</summary>
              <p>
                Morphix AI requires no login or account. Your browser holds a
                random 256-bit workspace key that isolates your private projects,
                uploads, previews, and exports from every other session. Clearing
                browser storage removes access from this browser (without
                extending cross-device recovery). Revoking the session below
                permanently invalidates this key on the server, erases server
                projects and media for this session, and clears this browser’s
                local drafts and saved preferences.
              </p>
              {vm.sessionRequiresIssue && !vm.hasIssuedSession && (
                <p>
                  No server session has been issued for this browser yet. Your
                  drafts remain local and can be deleted individually in My
                  Projects.
                </p>
              )}
              <button
                disabled={!vm.canManageSession || vm.activeJobs > 0}
                onClick={() =>
                  executeSessionRevocation({
                    getLiveState: () => liveRef.current,
                    getHasIssuedSession: readHasIssuedSession,
                    promptFn: (msg) => window.prompt(msg),
                    revokeFn,
                    resetDraftsFn,
                    createSessionFn,
                    reloadFn: () => location.reload(),
                    onError: tell,
                  })
                }
              >
                Revoke session &amp; start fresh anonymous workspace
              </button>
            </details>
          )}
          {showReportControls && (
            <details>
              <summary>Report misuse or safety concern</summary>
              <p>
                Morphix AI prohibits nonconsensual intimate content, deceptive
                impersonation, fraud, and harassment. Reports are privacy-minimized
                and require no account.
              </p>
              <form
                onSubmit={async (e) => {
                  e.preventDefault();
                  const live = liveRef.current;
                  if (
                    !live.mounted ||
                    !canRunAbuseReport(live.snapshot, { checking: live.checking })
                  ) {
                    return;
                  }
                  const form = e.currentTarget;
                  const fd = new FormData(form);
                  try {
                    const { data } = await reportFn({
                      category: String(fd.get("category") || "other"),
                      resource_kind: "general",
                      summary: String(fd.get("summary") || "").trim(),
                    });
                    if (!liveRef.current.mounted) return;
                    tell(
                      "Abuse report recorded (" + data.id.slice(0, 8) + ").",
                    );
                    form.reset();
                  } catch (err) {
                    if (liveRef.current.mounted) tell(err.message);
                  }
                }}
              >
                <label>
                  Category
                  <select name="category" defaultValue="impersonation">
                    <option value="nonconsensual">Nonconsensual content</option>
                    <option value="impersonation">
                      Unauthorized impersonation
                    </option>
                    <option value="harassment">Harassment</option>
                    <option value="fraud">Fraud</option>
                    <option value="illegal">Illegal content</option>
                    <option value="other">Other safety issue</option>
                  </select>
                </label>
                <label>
                  Details (min 10 characters, do not include private keys)
                  <input
                    name="summary"
                    type="text"
                    minLength={10}
                    maxLength={2000}
                    required
                    placeholder="Describe the concern for operator review"
                  />
                </label>
                <button disabled={!vm.canSubmitReport}>Submit report</button>
              </form>
            </details>
          )}
          {showWorkspaceControls && (
            <details>
              <summary>Reset this workspace</summary>
              <p>
                Close other tabs first. This permanently removes this workspace’s
                server projects, uploads, results, histories, current browser
                drafts and defaults. Downloads and backups remain.
              </p>
              <button
                disabled={!vm.canManageWorkspace || vm.activeJobs > 0}
                onClick={async () => {
                  const before = liveRef.current;
                  if (
                    !before.mounted ||
                    !canRunWorkspaceWrite(before.snapshot, {
                      checking: before.checking,
                    }) ||
                    before.activeJobs > 0
                  ) {
                    return;
                  }
                  if (
                    window.prompt(
                      "Type RESET to delete this workspace’s data.",
                    ) !== "RESET"
                  )
                    return;
                  const afterPrompt = liveRef.current;
                  if (
                    !afterPrompt.mounted ||
                    !canRunWorkspaceWrite(afterPrompt.snapshot, {
                      checking: afterPrompt.checking,
                    }) ||
                    afterPrompt.activeJobs > 0
                  ) {
                    return;
                  }
                  try {
                    await reqFn("/workspace", {
                      method: "DELETE",
                      body: { confirm: "RESET" },
                    });
                    try {
                      await resetDraftsFn();
                    } catch {
                      if (liveRef.current.mounted) {
                        tell(
                          "Server reset complete. Browser cleanup failed. Retry reset in this tab.",
                        );
                      }
                      return;
                    }
                    location.reload();
                  } catch (e) {
                    if (liveRef.current.mounted) tell(e.message);
                  }
                }}
              >
                Reset workspace
              </button>
            </details>
          )}
        </>
      )}
      <p>
        Local research only. InsightFace weights are limited to noncommercial
        research. Commercial rights for the GHOST and SimSwap conversions remain unverified.
      </p>
    </section>
  );
}
