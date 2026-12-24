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

const gb = (n) => (n / 1073741824).toFixed(2) + " GiB";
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
export function Diagnostics() {
  const [state, set] = useState(null),
    [defaults, change] = useState(preferences),
    [message, tell] = useState(""),
    [revision, refresh] = useState(0);
  useEffect(() => {
    const ctrl = new AbortController();
    const s = ctrl.signal;
    Promise.all([
      health(s),
      capabilities(s).catch(() => ({ data: null })),
      request("/workspace", { signal: s }),
    ])
      .then(([a, b, c]) =>
        set({
          ...(b.data || {}),
          ...a.data,
          ...c.data,
          capabilities_restricted: !b.data,
        }),
      )
      .catch((e) => {
        if (!s.aborted) {
          set(null);
          tell(e.message);
        }
      });
    return () => ctrl.abort();
  }, [revision]);
  async function action(path, method, body) {
    try {
      await request(path, { method, body });
      tell(
        body
          ? "Retention saved for future uploads."
          : "Expired files and abandoned temporary uploads checked.",
      );
      refresh((v) => v + 1);
    } catch (e) {
      tell(e.message);
    }
  }
  return (
    <section className="diagnostics">
      <h3>Morphix AI v1.0.0 · Local Research Preview</h3>
      <p>
        Studio loaded ·{" "}
        {state
          ? "Backend connected"
          : message
            ? "Backend unavailable"
            : "Checking backend…"}
      </p>
      <button
        onClick={() => {
          tell("");
          refresh((v) => v + 1);
        }}
      >
        Refresh diagnostics
      </button>
      <p role="status">{message}</p>
      {state && (
        <>
          <dl>
            {Object.entries({
              Connection:
                "Connected · API " +
                state.version +
                " · " +
                (state.deployment_profile === "public"
                  ? "Public profile"
                  : "Local profile") +
                " · DB " +
                state.database,
              "Service availability":
                (state.ai_available
                  ? "AI generation enabled"
                  : "AI generation disabled (public release gate active)") +
                " · Fair-use limits apply equally to all anonymous workspaces",
              "Active jobs":
                state.active_jobs +
                (state.max_active_jobs
                  ? " / " + state.max_active_jobs + " workspace limit"
                  : ""),
              "Release status":
                state.public_release_eligible
                  ? "Public model weights cleared"
                  : "Local noncommercial research only · Public AI blocked (" +
                    (state.public_blocked_models?.length || 3) +
                    " weights uncleared)",
              License:
                "Free & open-source (Apache-2.0 application source); model weights licensed separately",
              ...(state.capabilities_restricted
                ? {
                    Diagnostics:
                      "Hardware and internal telemetry are hidden in public deployment mode",
                  }
                : {
                    Sensors:
                      "CPU temperature and per-process GPU memory unavailable",
                    CPU: state.cpu,
                    RAM:
                      gb(state.ram_bytes) +
                      " installed · " +
                      gb(state.available_ram_bytes) +
                      " available",
                    GPU:
                      (state.nvidia || [])
                        .map(
                          (g) =>
                            g.name +
                            " · " +
                            g.used_mib +
                            " / " +
                            g.total_mib +
                            " MiB device-wide",
                        )
                        .join(", ") || "Telemetry unavailable",
                    Providers: (state.execution_providers || []).join(", "),
                    "Runtime checks":
                      "DirectML " +
                      (state.dml_runtime_verified ? "verified" : "unavailable") +
                      " · CUDA " +
                      (state.cuda_runtime_verified ? "verified" : "unavailable"),
                    Inference:
                      (state.initialized
                        ? "Loaded · " + state.loaded_provider
                        : "Configured · " +
                          state.active_execution_provider +
                          " · waiting for initialization") +
                      " · CPU fallback " +
                      ((state.execution_providers || []).includes(
                        "CPUExecutionProvider",
                      )
                        ? "available"
                        : "unavailable"),
                    ...(state.operational_metrics
                      ? {
                          "API telemetry":
                            state.operational_metrics.requests_total +
                            " req · " +
                            state.operational_metrics.rate_limited_total +
                            " rate-limited · p95 " +
                            state.operational_metrics.latency_p95_ms +
                            " ms",
                        }
                      : {}),
                  }),
              Models: state.capabilities_restricted
                ? state.ai_available
                  ? "Cleared models ready"
                  : "Public AI models unavailable pending licensing clearance"
                : ["Detection", "Landmark", "Replacement"]
                    .map(
                      (x) =>
                        x +
                        " " +
                        (state[x.toLowerCase() + "_available"]
                          ? "ready"
                          : "missing"),
                    )
                    .join(" · "),
              Storage:
                (state.bytes / 1048576).toFixed(2) +
                " MiB media, thumbnails and outputs" +
                (state.storage_quota_bytes
                  ? " (quota " + gb(state.storage_quota_bytes) + ")"
                  : "") +
                (state.disk_free_bytes != null
                  ? " · " + gb(state.disk_free_bytes) + " free"
                  : ""),
              "Anonymous session":
                "No account required · Private workspace isolated by 256-bit session key" +
                (state.session_expires_at
                  ? " · expires " +
                    new Date(state.session_expires_at).toLocaleString()
                  : ""),
            }).map(([key, v]) => (
              <React.Fragment key={key}>
                <dt>{key}</dt>
                <dd>{v}</dd>
              </React.Fragment>
            ))}
          </dl>
          {state.models && (
            <details>
              <summary>Model verification and licenses</summary>
              {Object.values(state.models).map((m) => (
                <p key={m.name}>
                  {m.name} · {m.verified ? "Verified" : "Missing or invalid"} ·{" "}
                  {m.license}
                </p>
              ))}
            </details>
          )}
          {!state.capabilities_restricted && (
            <>
              <button onClick={() => saveDiagnostics(state)}>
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
              ...(state.dml_runtime_verified ? ["dml"] : []),
              ...(state.cuda_runtime_verified ? ["cuda"] : []),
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
          <form
            key={state.hours}
            onSubmit={(e) => {
              e.preventDefault();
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
                defaultValue={state.hours}
                min="1"
                max={state.retention_limit}
              />
            </label>
            <button>Save retention</button>
          </form>
          <button onClick={() => action("/workspace/cleanup", "POST")}>
            Run scheduled cleanup now
          </button>
          <p>
            Checks expired server media and temporary uploads older than one
            hour. Browser drafts remain until deleted.
          </p>
          <details>
            <summary>Anonymous workspace privacy &amp; session control</summary>
            <p>
              Morphix AI requires no login or account. Your browser holds a
              random 256-bit workspace key that isolates your private projects,
              uploads, previews, and exports from every other session. Clearing
              browser storage removes access from this browser (without
              extending cross-device recovery). Revoking the session below
              permanently invalidates this key on the server.
            </p>
            <button
              disabled={state.active_jobs > 0}
              onClick={async () => {
                if (
                  window.prompt(
                    "Type DELETE to revoke this anonymous session and erase its server projects and media.",
                  ) !== "DELETE"
                )
                  return;
                try {
                  await revokeAnonymousSession({
                    deleteData: true,
                    confirm: "DELETE",
                  });
                  await resetDrafts().catch(() => {});
                  await createAnonymousSession().catch(() => {});
                  location.reload();
                } catch (e) {
                  tell(e.message);
                }
              }}
            >
              Revoke session &amp; start fresh anonymous workspace
            </button>
          </details>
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
                const form = e.currentTarget;
                const fd = new FormData(form);
                try {
                  const { data } = await submitAbuseReport({
                    category: String(fd.get("category") || "other"),
                    resource_kind: "general",
                    summary: String(fd.get("summary") || "").trim(),
                  });
                  tell("Abuse report recorded (" + data.id.slice(0, 8) + ").");
                  form.reset();
                } catch (err) {
                  tell(err.message);
                }
              }}
            >
              <label>
                Category
                <select name="category" defaultValue="impersonation">
                  <option value="nonconsensual">Nonconsensual content</option>
                  <option value="impersonation">Unauthorized impersonation</option>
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
              <button>Submit report</button>
            </form>
          </details>
          <details>
            <summary>Reset this workspace</summary>
            <p>
              Close other tabs first. This permanently removes this workspace’s
              server projects, uploads, results, histories, current browser
              drafts and defaults. Downloads and backups remain.
            </p>
            <button
              disabled={state.active_jobs > 0}
              onClick={async () => {
                if (
                  window.prompt(
                    "Type RESET to delete this workspace’s data.",
                  ) !== "RESET"
                )
                  return;
                try {
                  await request("/workspace", {
                    method: "DELETE",
                    body: { confirm: "RESET" },
                  });
                  try {
                    await resetDrafts();
                  } catch {
                    tell(
                      "Server reset complete. Browser cleanup failed. Retry reset in this tab.",
                    );
                    return;
                  }
                  location.reload();
                } catch (e) {
                  tell(e.message);
                }
              }}
            >
              Reset workspace
            </button>
          </details>
        </>
      )}
      <p>
        Local research only. InsightFace weights are limited to noncommercial
        research. Commercial rights for the GHOST and SimSwap conversions remain unverified.
      </p>
    </section>
  );
}
