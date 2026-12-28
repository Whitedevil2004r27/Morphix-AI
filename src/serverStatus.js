export const CONTROL_PLANE_MODE = "control_plane";
const FULL_BACKEND_MODES = new Set([undefined, null, "", "full"]);
const ISSUED_SESSION_STORAGE_KEY = "morphix.session_issued.v1";

const gb = (n) => (n / 1073741824).toFixed(2) + " GiB";
const mib = (n) => (n / 1048576).toFixed(2) + " MiB";
const isFiniteNumber = (value) =>
  typeof value === "number" && Number.isFinite(value);

function isAbortError(error, signal) {
  return Boolean(
    signal?.aborted ||
      error?.name === "AbortError" ||
      error?.code === "ABORT_ERR",
  );
}

export function hasStoredIssuedSession() {
  try {
    return (
      typeof localStorage !== "undefined" &&
      localStorage.getItem(ISSUED_SESSION_STORAGE_KEY) === "1"
    );
  } catch {
    return false;
  }
}

export function isValidHealthPayload(data) {
  if (!data || typeof data !== "object" || Array.isArray(data)) return false;
  if (data.status !== "ok") return false;
  if ("database" in data && data.database !== "ok") return false;
  if ("mode" in data && data.mode !== null && data.mode !== undefined) {
    if (typeof data.mode !== "string") return false;
    if (data.mode !== CONTROL_PLANE_MODE && !FULL_BACKEND_MODES.has(data.mode)) {
      return false;
    }
  }
  return true;
}

/**
 * Classify backend capabilities solely from a validated /health payload.
 * Uses the explicit `control_plane` mode and never infers slim mode from
 * 404/503 responses, `ai_available: false`, or `deployment_profile: "public"`.
 * Valid legacy full-backend responses that omit `mode` remain full-backend;
 * any unknown explicit `mode` fails closed without enabling writes.
 */
export function classifyHealth(data) {
  if (!isValidHealthPayload(data)) {
    const unknownMode =
      Boolean(
        data &&
          typeof data === "object" &&
          !Array.isArray(data) &&
          data.status === "ok" &&
          typeof data.mode === "string" &&
          data.mode !== CONTROL_PLANE_MODE &&
          !FULL_BACKEND_MODES.has(data.mode),
      );
    return {
      valid: false,
      connected: false,
      mode: unknownMode ? "unsupported" : "invalid",
      isControlPlane: false,
      isFullBackend: false,
      aiAvailable: false,
      supportsWorkspace: false,
      supportsServerCopies: false,
      supportsCapabilities: false,
      supportsSessions: false,
      supportsReports: false,
      health: null,
    };
  }
  const isControlPlane = data.mode === CONTROL_PLANE_MODE;
  const isFullBackend = !isControlPlane;
  return {
    valid: true,
    connected: true,
    mode: isControlPlane ? CONTROL_PLANE_MODE : "full",
    isControlPlane,
    isFullBackend,
    aiAvailable: Boolean(data.ai_available),
    supportsWorkspace: isFullBackend,
    supportsServerCopies: isFullBackend,
    supportsCapabilities: isFullBackend,
    supportsSessions: true,
    supportsReports: data.abuse_reporting !== false,
    health: data,
  };
}

/**
 * Tracks monotonic request generations and cancels superseded/unmounted work
 * so stale async responses can never overwrite newer UI state.
 */
export function createRequestGuard() {
  let seq = 0;
  let activeController = null;

  return {
    next() {
      if (activeController) activeController.abort();
      const id = ++seq;
      const controller = new AbortController();
      activeController = controller;
      return {
        id,
        signal: controller.signal,
        isCurrent: () => id === seq && !controller.signal.aborted,
      };
    },
    cancel() {
      seq += 1;
      if (activeController) {
        activeController.abort();
        activeController = null;
      }
    },
  };
}

export function requiresIssuedSession(snapshot) {
  const h = snapshot?.health;
  if (!h) return true;
  if (h.deployment_profile === "public") return true;
  if (h.strict_sessions === false) return false;
  return true;
}

export function canRunWorkspaceWrite(snapshot, { checking = false } = {}) {
  return Boolean(
    !checking &&
      snapshot?.status === "full" &&
      snapshot?.capability?.supportsWorkspace &&
      snapshot?.workspace,
  );
}

export function canRunServerCopyWrite(snapshot, { checking = false } = {}) {
  return Boolean(
    !checking &&
      snapshot?.status === "full" &&
      snapshot?.capability?.supportsServerCopies,
  );
}

export function canRunSessionControl(
  snapshot,
  { checking = false, hasIssuedSession = false } = {},
) {
  if (
    checking ||
    !snapshot?.capability?.connected ||
    !snapshot?.capability?.supportsSessions
  ) {
    return false;
  }
  if (requiresIssuedSession(snapshot) && !hasIssuedSession) {
    return false;
  }
  return true;
}

export function canRunAbuseReport(snapshot, { checking = false } = {}) {
  return Boolean(
    !checking &&
      snapshot?.capability?.connected &&
      snapshot?.capability?.supportsReports,
  );
}

export const SESSION_REVOKE_PROMPT =
  "Type DELETE to revoke this anonymous server session, erase its server projects and media, and delete this browser's local drafts and saved preferences.";

/**
 * Executes session revocation only after checking live component & issued-session
 * state both before opening the confirmation prompt and again immediately after
 * confirmation. Never touches local drafts or creates a replacement session if
 * blocked, cancelled, mistyped, or if the DELETE request fails.
 */
export async function executeSessionRevocation({
  getLiveState,
  getHasIssuedSession,
  promptFn,
  revokeFn,
  resetDraftsFn,
  createSessionFn,
  reloadFn,
  onError,
}) {
  const canProceed = () => {
    const live = getLiveState();
    const issued = Boolean(getHasIssuedSession());
    return Boolean(
      live &&
        live.mounted !== false &&
        (live.activeJobs ?? 0) === 0 &&
        canRunSessionControl(live.snapshot, {
          checking: live.checking,
          hasIssuedSession: issued,
        }),
    );
  };

  if (!canProceed()) return { status: "blocked" };

  if (promptFn(SESSION_REVOKE_PROMPT) !== "DELETE") {
    return { status: "cancelled" };
  }

  // Re-verify live mode, checking state, active jobs, and latest issued-session marker
  // after confirmation so a stale prompt or cross-tab session change cannot mutate.
  if (!canProceed()) return { status: "blocked" };

  try {
    await revokeFn({ deleteData: true, confirm: "DELETE" });
  } catch (error) {
    if (getLiveState()?.mounted !== false && typeof onError === "function") {
      onError(error?.message || "Unable to revoke session.");
    }
    return { status: "error", error };
  }

  await Promise.resolve(resetDraftsFn()).catch(() => {});
  await Promise.resolve(createSessionFn()).catch(() => {});
  if (typeof reloadFn === "function") reloadFn();
  return { status: "revoked" };
}

/**
 * Wraps an asynchronous or modal-captured action so it always re-checks live
 * component state (not stale closure state captured when a dialog opened).
 */
export function guardLiveServerCopyAction(getLiveState, run, onBlocked) {
  return (...args) => {
    const live = getLiveState();
    if (
      !live ||
      live.mounted === false ||
      live.working ||
      !canRunServerCopyWrite(live.snapshot, { checking: live.checking })
    ) {
      if (typeof onBlocked === "function") onBlocked(live);
      return Promise.resolve(false);
    }
    return run(...args);
  };
}

async function fetchValidatedHealth({
  signal,
  fetchHealth,
  timeoutMs = 0,
  offlineMessage = "Backend unavailable.",
  timeoutMessage = "Backend check timed out. Browser drafts still work.",
} = {}) {
  if (typeof fetchHealth !== "function") {
    throw new TypeError("fetchHealth function is required");
  }
  if (signal?.aborted) return { aborted: true };

  let requestSignal = signal;
  let internal = null;
  let timedOut = false;
  let onParentAbort = null;
  let timer = null;

  if (timeoutMs > 0) {
    internal = new AbortController();
    requestSignal = internal.signal;
    if (signal) {
      onParentAbort = () => internal.abort(signal.reason);
      signal.addEventListener("abort", onParentAbort, { once: true });
    }
    timer = setTimeout(() => {
      timedOut = true;
      internal.abort(new Error(timeoutMessage));
    }, timeoutMs);
  }

  try {
    const response = await fetchHealth(requestSignal);
    if (signal?.aborted) return { aborted: true };
    const capability = classifyHealth(response?.data);
    if (!capability.valid) {
      return {
        aborted: false,
        ok: false,
        capability,
        error:
          capability.mode === "unsupported"
            ? "Backend reported an unsupported mode."
            : "Backend returned an invalid health response.",
      };
    }
    return { aborted: false, ok: true, capability, error: "" };
  } catch (error) {
    if (isAbortError(error, signal)) return { aborted: true };
    return {
      aborted: false,
      ok: false,
      capability: classifyHealth(null),
      error: timedOut ? timeoutMessage : error?.message || offlineMessage,
    };
  } finally {
    if (timer !== null) clearTimeout(timer);
    if (signal && onParentAbort) {
      signal.removeEventListener("abort", onParentAbort);
    }
  }
}

export async function loadDiagnosticsSnapshot({
  signal,
  fetchHealth,
  fetchCapabilities,
  fetchWorkspace,
} = {}) {
  const checked = await fetchValidatedHealth({
    signal,
    fetchHealth,
    offlineMessage: "Backend unavailable.",
  });
  if (checked.aborted) return { aborted: true };
  if (!checked.ok) {
    return {
      aborted: false,
      status: "offline",
      capability: checked.capability,
      health: null,
      workspace: null,
      capabilities: null,
      capabilitiesRestricted: true,
      error: checked.error,
      partialErrors: [],
    };
  }

  const { capability } = checked;
  if (capability.isControlPlane) {
    return {
      aborted: false,
      status: "control_plane",
      capability,
      health: capability.health,
      workspace: null,
      capabilities: null,
      capabilitiesRestricted: true,
      error: "",
      partialErrors: [],
    };
  }

  const [capResult, wsResult] = await Promise.allSettled([
    typeof fetchCapabilities === "function"
      ? fetchCapabilities(signal)
      : Promise.resolve({ data: null }),
    typeof fetchWorkspace === "function"
      ? fetchWorkspace(signal)
      : Promise.reject(new Error("Workspace status is unavailable.")),
  ]);

  if (signal?.aborted) return { aborted: true };

  const partialErrors = [];
  let capsData = null;
  if (
    capResult.status === "fulfilled" &&
    capResult.value?.data &&
    typeof capResult.value.data === "object"
  ) {
    capsData = capResult.value.data;
  } else if (capResult.status === "rejected") {
    if (isAbortError(capResult.reason, signal)) return { aborted: true };
    if (capResult.reason?.status !== 403) {
      partialErrors.push({
        feature: "capabilities",
        message:
          capResult.reason?.message ||
          "Hardware capabilities could not be loaded.",
      });
    }
  }

  let workspaceData = null;
  if (
    wsResult.status === "fulfilled" &&
    wsResult.value?.data &&
    typeof wsResult.value.data === "object"
  ) {
    workspaceData = wsResult.value.data;
  } else if (wsResult.status === "rejected") {
    if (isAbortError(wsResult.reason, signal)) return { aborted: true };
    partialErrors.push({
      feature: "workspace",
      message:
        wsResult.reason?.message || "Workspace status could not be loaded.",
    });
  } else {
    partialErrors.push({
      feature: "workspace",
      message: "Workspace returned an invalid response.",
    });
  }

  return {
    aborted: false,
    status: "full",
    capability,
    health: capability.health,
    workspace: workspaceData,
    capabilities: capsData,
    capabilitiesRestricted: !capsData,
    error: "",
    partialErrors,
  };
}

export async function loadServerCopiesSnapshot({
  offset = 0,
  signal,
  fetchHealth,
  fetchProjects,
} = {}) {
  const checked = await fetchValidatedHealth({
    signal,
    fetchHealth,
    offlineMessage: "Local API unavailable.",
  });
  if (checked.aborted) return { aborted: true };
  if (!checked.ok) {
    return {
      aborted: false,
      status: "offline",
      capability: checked.capability,
      items: [],
      error: checked.error,
    };
  }

  const { capability } = checked;
  if (capability.isControlPlane) {
    return {
      aborted: false,
      status: "control_plane",
      capability,
      items: [],
      error: "",
    };
  }

  try {
    if (typeof fetchProjects !== "function") {
      throw new Error("Server copy listing is unavailable.");
    }
    const projectResponse = await fetchProjects(signal, offset);
    if (signal?.aborted) return { aborted: true };
    const items = Array.isArray(projectResponse?.data)
      ? projectResponse.data
      : [];
    return {
      aborted: false,
      status: "full",
      capability,
      items,
      error: "",
    };
  } catch (error) {
    if (isAbortError(error, signal)) return { aborted: true };
    return {
      aborted: false,
      status: "partial_error",
      capability,
      items: [],
      error: error?.message || "Server copies could not be loaded.",
    };
  }
}

export async function loadCopyActionStatus({
  signal,
  fetchHealth,
  timeoutMs = 5000,
} = {}) {
  const checked = await fetchValidatedHealth({
    signal,
    fetchHealth,
    timeoutMs,
    offlineMessage: "Local API offline. Browser drafts still work.",
  });
  if (checked.aborted) return { aborted: true };
  if (!checked.ok) {
    return {
      aborted: false,
      status: "offline",
      capability: checked.capability,
      health: null,
      error: checked.error,
    };
  }
  const { capability } = checked;
  return {
    aborted: false,
    status: capability.isControlPlane ? "control_plane" : "full",
    capability,
    health: capability.health,
    error: "",
  };
}

export function buildDiagnosticsViewModel(
  snapshot,
  { checking = false, hasIssuedSession = false } = {},
) {
  if (!snapshot || snapshot.status === "offline" || !snapshot.capability?.connected) {
    return {
      headline: checking ? "Checking backend…" : "Backend unavailable",
      summaryNote: "",
      rows: [],
      partialErrorMessages: [],
      canDownloadDiagnostics: false,
      canManageWorkspace: false,
      canManageSession: false,
      sessionRequiresIssue: false,
      hasIssuedSession: Boolean(hasIssuedSession),
      canSubmitReport: false,
      activeJobs: 0,
      hours: null,
      retentionLimit: null,
      dmlVerified: false,
      cudaVerified: false,
      models: null,
      downloadPayload: null,
    };
  }

  const h = snapshot.health || {};
  const ws = snapshot.workspace || null;
  const caps = snapshot.capabilities || null;
  const isControlPlane = snapshot.status === "control_plane";
  const rows = [];

  const connectionParts = [
    isControlPlane ? "Control plane connected" : "Connected",
  ];
  if (typeof h.version === "string" && h.version) {
    connectionParts.push("API " + h.version);
  }
  if (h.deployment_profile === "public" || h.deployment_profile === "local") {
    connectionParts.push(
      h.deployment_profile === "public" ? "Public profile" : "Local profile",
    );
  }
  if (typeof h.database === "string" && h.database) {
    connectionParts.push("DB " + h.database);
  }
  rows.push(["Connection", connectionParts.join(" · ")]);

  if (isControlPlane) {
    const reportingText =
      h.abuse_reporting === false
        ? "Anonymous sessions active"
        : "Anonymous sessions and abuse reporting active";
    rows.push([
      "Service availability",
      "AI processing and server copies require the full local backend · " +
        reportingText,
    ]);
  } else {
    rows.push([
      "Service availability",
      (h.ai_available
        ? "AI generation enabled"
        : "AI generation disabled (public release gate active)") +
        " · Fair-use limits apply equally to all anonymous workspaces",
    ]);
  }

  if (!isControlPlane && ws && isFiniteNumber(ws.active_jobs)) {
    rows.push([
      "Active jobs",
      ws.active_jobs +
        (isFiniteNumber(ws.max_active_jobs) && ws.max_active_jobs > 0
          ? " / " + ws.max_active_jobs + " workspace limit"
          : ""),
    ]);
  }

  const blockedCount = Array.isArray(h.public_blocked_models)
    ? h.public_blocked_models.length
    : null;
  rows.push([
    "Release status",
    h.public_release_eligible
      ? "Public model weights cleared"
      : blockedCount !== null
        ? "Local noncommercial research only · Public AI blocked (" +
          blockedCount +
          " weights uncleared)"
        : "Local noncommercial research only · Public AI disabled",
  ]);

  rows.push([
    "License",
    "Free & open-source (Apache-2.0 application source); model weights licensed separately",
  ]);

  if (!isControlPlane) {
    if (snapshot.capabilitiesRestricted || !caps) {
      rows.push([
        "Diagnostics",
        h.deployment_profile === "public"
          ? "Hardware and internal telemetry are hidden in public deployment mode"
          : "Hardware and internal telemetry are unavailable",
      ]);
    } else {
      rows.push([
        "Sensors",
        "CPU temperature and per-process GPU memory unavailable",
      ]);
      if (caps.cpu) rows.push(["CPU", caps.cpu]);
      if (
        isFiniteNumber(caps.ram_bytes) &&
        isFiniteNumber(caps.available_ram_bytes)
      ) {
        rows.push([
          "RAM",
          gb(caps.ram_bytes) +
            " installed · " +
            gb(caps.available_ram_bytes) +
            " available",
        ]);
      }
      rows.push([
        "GPU",
        (Array.isArray(caps.nvidia) ? caps.nvidia : [])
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
      ]);
      if (Array.isArray(caps.execution_providers)) {
        rows.push(["Providers", caps.execution_providers.join(", ")]);
      }
      rows.push([
        "Runtime checks",
        "DirectML " +
          (caps.dml_runtime_verified ? "verified" : "unavailable") +
          " · CUDA " +
          (caps.cuda_runtime_verified ? "verified" : "unavailable"),
      ]);
      const configuredProvider =
        h.active_execution_provider || caps.active_execution_provider;
      const inferenceLead = ws?.initialized
        ? "Loaded · " + (ws.loaded_provider || configuredProvider || "active")
        : configuredProvider
          ? "Configured · " +
            configuredProvider +
            " · waiting for initialization"
          : "Waiting for initialization";
      rows.push([
        "Inference",
        inferenceLead +
          " · CPU fallback " +
          ((caps.execution_providers || []).includes("CPUExecutionProvider")
            ? "available"
            : "unavailable"),
      ]);
      if (caps.operational_metrics) {
        rows.push([
          "API telemetry",
          caps.operational_metrics.requests_total +
            " req · " +
            caps.operational_metrics.rate_limited_total +
            " rate-limited · p95 " +
            caps.operational_metrics.latency_p95_ms +
            " ms",
        ]);
      }
    }

    const hasModelFlags =
      "detection_available" in h ||
      "landmark_available" in h ||
      "replacement_available" in h;
    rows.push([
      "Models",
      snapshot.capabilitiesRestricted || !hasModelFlags
        ? h.ai_available
          ? "Cleared models ready"
          : "Public AI models unavailable pending licensing clearance"
        : ["Detection", "Landmark", "Replacement"]
            .map(
              (x) =>
                x +
                " " +
                (h[x.toLowerCase() + "_available"] ? "ready" : "missing"),
            )
            .join(" · "),
    ]);

    if (ws && isFiniteNumber(ws.bytes)) {
      rows.push([
        "Storage",
        mib(ws.bytes) +
          " media, thumbnails and outputs" +
          (isFiniteNumber(ws.storage_quota_bytes) && ws.storage_quota_bytes > 0
            ? " (quota " + gb(ws.storage_quota_bytes) + ")"
            : "") +
          (caps && isFiniteNumber(caps.disk_free_bytes)
            ? " · " + gb(caps.disk_free_bytes) + " free"
            : ""),
      ]);
    }
  }

  rows.push([
    "Anonymous session",
    "No account required · Private workspace isolated by 256-bit session key" +
      (ws?.session_expires_at
        ? " · expires " + new Date(ws.session_expires_at).toLocaleString()
        : ""),
  ]);

  const partialErrorMessages = (snapshot.partialErrors || []).map((entry) =>
    entry.feature === "workspace"
      ? "Workspace status unavailable (" +
        entry.message +
        "). Retention, cleanup and reset actions are disabled until refresh succeeds."
      : "Hardware capabilities unavailable (" + entry.message + ").",
  );

  const sessionRequiresIssue = requiresIssuedSession(snapshot);

  return {
    headline: checking
      ? "Checking backend…"
      : isControlPlane
        ? "Control plane connected"
        : "Backend connected",
    summaryNote: isControlPlane
      ? "AI processing and server copies require the full local backend. Browser drafts still work locally."
      : "",
    rows,
    partialErrorMessages,
    canDownloadDiagnostics: Boolean(
      !checking && !isControlPlane && !snapshot.capabilitiesRestricted && caps,
    ),
    canManageWorkspace: canRunWorkspaceWrite(snapshot, { checking }),
    canManageSession: canRunSessionControl(snapshot, {
      checking,
      hasIssuedSession,
    }),
    sessionRequiresIssue,
    hasIssuedSession: Boolean(hasIssuedSession),
    canSubmitReport: canRunAbuseReport(snapshot, { checking }),
    activeJobs: isFiniteNumber(ws?.active_jobs) ? ws.active_jobs : 0,
    hours: isFiniteNumber(ws?.hours) ? ws.hours : null,
    retentionLimit: isFiniteNumber(ws?.retention_limit)
      ? ws.retention_limit
      : null,
    dmlVerified: Boolean(caps?.dml_runtime_verified),
    cudaVerified: Boolean(caps?.cuda_runtime_verified),
    models: !isControlPlane && caps?.models ? caps.models : null,
    downloadPayload:
      !isControlPlane && !snapshot.capabilitiesRestricted && caps
        ? { ...caps, ...h, ...(ws || {}) }
        : null,
  };
}

export function buildServerCopiesViewModel(
  snapshot,
  { checking = false, working = false, offset = 0, actionStatus = "" } = {},
) {
  if (checking && !snapshot) {
    return {
      statusText: "Checking backend…",
      isError: false,
      canRetry: false,
      canInteract: false,
      items: [],
      showPrevious: false,
      showNext: false,
    };
  }

  if (!snapshot || snapshot.status === "offline") {
    return {
      statusText:
        snapshot?.error ||
        "Backend unavailable. Browser drafts still work locally.",
      isError: true,
      canRetry: !checking && !working,
      canInteract: false,
      items: [],
      showPrevious: false,
      showNext: false,
    };
  }

  if (snapshot.status === "control_plane") {
    return {
      statusText:
        "Control plane connected. Server copies require the full local backend; browser drafts still work locally.",
      isError: false,
      canRetry: false,
      canInteract: false,
      items: [],
      showPrevious: false,
      showNext: false,
    };
  }

  if (snapshot.status === "partial_error") {
    return {
      statusText:
        "Backend connected, but server copies could not be loaded: " +
        (snapshot.error || "Request failed."),
      isError: true,
      canRetry: !checking && !working,
      canInteract: false,
      items: [],
      showPrevious: false,
      showNext: false,
    };
  }

  const items = Array.isArray(snapshot.items) ? snapshot.items : [];
  const canInteract = canRunServerCopyWrite(snapshot, { checking }) && !working;
  const statusText = checking
    ? "Checking backend…"
    : actionStatus || (items.length ? "" : "No server copies on this page.");

  return {
    statusText,
    isError: false,
    canRetry: false,
    canInteract,
    items,
    showPrevious: offset > 0,
    showNext: items.length === 25,
  };
}

export function buildCopyActionViewModel(
  snapshot,
  { checking = false, busy = false, saved = false, actionStatus = "" } = {},
) {
  if (checking && !snapshot) {
    return {
      eyebrow: "Checking backend",
      description:
        "Checking whether this backend supports local server copies.",
      statusText: "Checking backend…",
      showSnapshotNote: false,
      canSave: false,
      canRetry: false,
    };
  }

  if (!snapshot || snapshot.status === "offline") {
    return {
      eyebrow: "Backend unavailable",
      description:
        "Local API is currently offline. Browser drafts still work locally.",
      statusText:
        actionStatus ||
        snapshot?.error ||
        "Local API offline. Browser drafts still work.",
      showSnapshotNote: false,
      canSave: false,
      canRetry: !checking && !busy,
    };
  }

  if (snapshot.status === "control_plane") {
    return {
      eyebrow: "Control plane connected",
      description:
        "AI processing and server copies require the full local backend. Browser drafts still work locally.",
      statusText:
        actionStatus ||
        "Server copies are unavailable in control-plane mode.",
      showSnapshotNote: false,
      canSave: false,
      canRetry: false,
    };
  }

  const info = snapshot.health || {};
  const eyebrow = info.replacement_available
    ? "Local AI engine online"
    : info.detection_available
      ? "Detection online · Replacement offline"
      : "Local backend connected · AI unavailable";
  const description = info.replacement_available
    ? "Use Generate Video in the Studio to render an AI preview, or save a separate copy of your project and media to the local API below."
    : info.detection_available
      ? "Video analysis, face detection, tracking, and portrait validation run locally. AI face replacement requires verified replacement models. Server copies remain available."
      : "AI processing is currently unavailable on this backend, but you can still save a separate copy of your project and media to the server below.";

  return {
    eyebrow,
    description,
    statusText: checking ? "Checking backend…" : actionStatus,
    showSnapshotNote: !saved && !checking,
    canSave: canRunServerCopyWrite(snapshot, { checking }) && !saved,
    canRetry: false,
  };
}

export function canRunStudioProcessing(snapshot, { checking = false } = {}) {
  return Boolean(
    !checking &&
      snapshot?.status === "full" &&
      snapshot?.capability?.connected &&
      snapshot?.capability?.isFullBackend,
  );
}

export function canRequestStudioEstimate(
  snapshot,
  {
    checking = false,
    native512 = false,
    hasVideo = false,
    genBusy = false,
    hasGeneratedJob = false,
  } = {},
) {
  return Boolean(
    canRunStudioProcessing(snapshot, { checking }) &&
      !native512 &&
      hasVideo &&
      !genBusy &&
      !hasGeneratedJob,
  );
}

/**
 * Resolve Studio backend connectivity and optional capabilities without
 * issuing /workspace or /projects calls. In control_plane or offline/invalid
 * states, /system/capabilities is skipped entirely. On a full backend, a
 * failed/restricted capabilities call preserves the valid health connection.
 */
export async function loadStudioStatus({
  signal,
  fetchHealth,
  fetchCapabilities,
  timeoutMs = 5000,
} = {}) {
  const checked = await fetchValidatedHealth({
    signal,
    fetchHealth,
    timeoutMs,
    offlineMessage: "Local API unavailable. Your browser draft is unaffected.",
  });
  if (checked.aborted) return { aborted: true };
  if (!checked.ok) {
    return {
      aborted: false,
      status: "offline",
      capability: checked.capability,
      health: null,
      capabilities: null,
      capabilitiesRestricted: true,
      capabilitiesError: "",
      error: checked.error,
    };
  }

  const { capability } = checked;
  if (capability.isControlPlane) {
    return {
      aborted: false,
      status: "control_plane",
      capability,
      health: capability.health,
      capabilities: null,
      capabilitiesRestricted: true,
      capabilitiesError: "",
      error: "",
    };
  }

  if (typeof fetchCapabilities !== "function") {
    return {
      aborted: false,
      status: "full",
      capability,
      health: capability.health,
      capabilities: null,
      capabilitiesRestricted: true,
      capabilitiesError: "",
      error: "",
    };
  }

  try {
    const capResponse = await fetchCapabilities(signal);
    if (signal?.aborted) return { aborted: true };
    const capsData =
      capResponse?.data && typeof capResponse.data === "object"
        ? capResponse.data
        : null;
    return {
      aborted: false,
      status: "full",
      capability,
      health: capability.health,
      capabilities: capsData,
      capabilitiesRestricted: !capsData,
      capabilitiesError: capsData
        ? ""
        : "Engine capabilities returned an invalid response.",
      error: "",
    };
  } catch (error) {
    if (isAbortError(error, signal)) return { aborted: true };
    return {
      aborted: false,
      status: "full",
      capability,
      health: capability.health,
      capabilities: null,
      capabilitiesRestricted: true,
      capabilitiesError:
        error?.status === 403
          ? ""
          : error?.message || "Hardware capabilities unavailable.",
      error: "",
    };
  }
}

export function buildStudioStatusViewModel(
  snapshot,
  { checking = false, native512 = false, has512 = false } = {},
) {
  if (checking && !snapshot) {
    return {
      state: "checking",
      badgeLabel: "Checking backend…",
      bannerMessage: "",
      engineStatus: "Checking replacement engine…",
      readinessOverride: "Checking local engine…",
      canRunProcessing: false,
      canGenerateEngine: false,
      showRecheck: false,
      recheckLabel: "Recheck backend",
    };
  }

  if (!snapshot || snapshot.status === "offline" || !snapshot.capability?.connected) {
    return {
      state: "offline",
      badgeLabel: checking ? "Checking backend…" : "Backend unavailable",
      bannerMessage: checking
        ? ""
        : snapshot?.error ||
          "Local backend unavailable. Browser drafts still work locally.",
      engineStatus: checking
        ? "Checking replacement engine…"
        : "Local backend offline",
      readinessOverride: checking
        ? "Checking local engine…"
        : "Local backend offline",
      canRunProcessing: false,
      canGenerateEngine: false,
      showRecheck: !checking,
      recheckLabel: "Reconnect engine",
    };
  }

  if (snapshot.status === "control_plane") {
    return {
      state: "control_plane",
      badgeLabel: checking ? "Checking backend…" : "Control plane connected",
      bannerMessage:
        "Control plane connected. Use the full local backend for processing. Browser drafts are available.",
      engineStatus:
        "Control plane connected. Processing requires the full local backend.",
      readinessOverride:
        "Control plane connected. Use the full local backend for processing. Browser drafts are available.",
      canRunProcessing: false,
      canGenerateEngine: false,
      showRecheck: !checking,
      recheckLabel: "Recheck backend",
    };
  }

  const h = snapshot.health || {};
  const caps = snapshot.capabilities || null;
  const canProcess = canRunStudioProcessing(snapshot, { checking });

  if (!caps) {
    const replacementAvailable = Boolean(
      h.replacement_available || h.ai_available,
    );
    const hasCapError = Boolean(snapshot.capabilitiesError);
    return {
      state: "partial",
      badgeLabel: checking ? "Checking backend…" : "Backend connected",
      bannerMessage: hasCapError
        ? "Backend connected, but engine capabilities are unavailable (" +
          snapshot.capabilitiesError +
          ")."
        : "",
      engineStatus: hasCapError
        ? "Backend connected · Capabilities unavailable (" +
          snapshot.capabilitiesError +
          ")"
        : replacementAvailable
          ? "Local noncommercial research only"
          : "Backend connected · AI processing unavailable",
      readinessOverride: checking
        ? "Checking local engine…"
        : replacementAvailable
          ? null
          : "Backend connected · AI processing unavailable",
      canRunProcessing: canProcess,
      canGenerateEngine: Boolean(canProcess && replacementAvailable),
      showRecheck: !checking && hasCapError,
      recheckLabel: "Recheck backend",
    };
  }

  const replacementAvailable = Boolean(
    caps.replacement_available ?? h.replacement_available ?? h.ai_available,
  );
  return {
    state: "full",
    badgeLabel: "",
    bannerMessage: "",
    engineStatus: replacementAvailable
      ? native512 && !has512
        ? "SimSwap files unavailable. Select GHOST or verify both local models."
        : "Local noncommercial research only"
      : "Backend connected · Replacement model unavailable",
    readinessOverride: checking
      ? "Checking local engine…"
      : replacementAvailable
        ? null
        : "Replacement model unavailable",
    canRunProcessing: canProcess,
    canGenerateEngine: Boolean(canProcess && replacementAvailable),
    showRecheck: false,
    recheckLabel: "Reconnect engine",
  };
}

/**
 * Defers automatic pending-job recovery until a compatible full backend is
 * confirmed, skips operations actively owned by an in-flight request BEFORE
 * consuming a claim, and ensures each restored pending operation is claimed
 * at most once across rerenders or reconnects without replaying unconfirmed POSTs.
 */
export function createPendingRecoveryTracker() {
  const claimed = new Set();

  return {
    claim(
      snapshot,
      draft,
      {
        checking = false,
        activeDetection = false,
        activeGeneration = false,
      } = {},
    ) {
      if (!draft || !canRunStudioProcessing(snapshot, { checking })) {
        return [];
      }
      const draftKey = draft.id || "active";
      const actions = [];

      if (!activeDetection) {
        if (draft.pendingDetection) {
          const key = `detection:${draftKey}:${draft.pendingDetection}`;
          if (!claimed.has(key)) {
            claimed.add(key);
            actions.push({
              kind: "detection",
              key,
              resumeId: draft.pendingDetection,
            });
          }
        } else if (draft.pendingScan) {
          const key = `scan:${draftKey}:${JSON.stringify(draft.pendingScan)}`;
          if (!claimed.has(key)) {
            claimed.add(key);
            actions.push({ kind: "scan", key, resumeId: null });
          }
        }
      }

      if (!activeGeneration) {
        if (draft.pendingGeneration) {
          const key = `generation:${draftKey}:${draft.pendingGeneration}`;
          if (!claimed.has(key)) {
            claimed.add(key);
            actions.push({
              kind: "generation",
              key,
              resumeId: draft.pendingGeneration,
            });
          }
        } else if (draft.submittingProject) {
          const key = `submission:${draftKey}:${draft.submittingProject}`;
          if (!claimed.has(key)) {
            claimed.add(key);
            actions.push({
              kind: "submission",
              key,
              projectId: draft.submittingProject,
            });
          }
        }
      }

      return actions;
    },
    hasClaimed(key) {
      return claimed.has(key);
    },
  };
}

/**
 * Evaluates active operation ownership before claiming restored pending work
 * and dispatches only unclaimed restored operations.
 */
export function dispatchPendingRecovery({
  tracker,
  snapshot,
  draft,
  checking = false,
  activeDetection = false,
  activeGeneration = false,
  onAnalyze,
  onGenerate,
  onRecoverSubmission,
}) {
  const actions = tracker.claim(snapshot, draft, {
    checking,
    activeDetection,
    activeGeneration,
  });
  for (const act of actions) {
    if ((act.kind === "detection" || act.kind === "scan") && onAnalyze) {
      onAnalyze(act.resumeId);
    } else if (act.kind === "generation" && onGenerate) {
      onGenerate(act.resumeId);
    } else if (act.kind === "submission" && onRecoverSubmission) {
      onRecoverSubmission();
    }
  }
  return actions;
}

/**
 * Recovers a restored ambiguous generation submission via GET /workspace
 * without replacing an active generation/recovery AbortController or updating
 * state after unmount or draft switch. Resumes only a unique matching job.
 */
export async function runStudioSubmissionRecovery({
  projectId,
  draftId,
  getLiveState,
  setRecovering,
  setAbortController,
  getAbortController,
  fetchWorkspace,
  onStart,
  onResumeJob,
  onUnconfirmed,
  onBlocked,
}) {
  const live = getLiveState();
  if (!live || live.mounted === false) return { status: "unmounted" };
  if (!canRunStudioProcessing(live.snapshot, { checking: live.checking })) {
    if (typeof onBlocked === "function") onBlocked(live.snapshot);
    return { status: "blocked" };
  }
  if (
    !projectId ||
    live.submitting ||
    live.recovering ||
    live.genBusy ||
    getAbortController()
  ) {
    return { status: "active_operation" };
  }

  const ctrl = new AbortController();
  setRecovering(true);
  setAbortController(ctrl);
  if (typeof onStart === "function") onStart();

  const stillCurrent = () => {
    const cur = getLiveState();
    return Boolean(
      !ctrl.signal.aborted &&
        cur &&
        cur.mounted !== false &&
        cur.draftId === draftId,
    );
  };

  let matchedJobId = null;
  try {
    const { data } = await fetchWorkspace(ctrl.signal);
    if (!stillCurrent()) return { status: "aborted" };
    const jobs = Array.isArray(data?.jobs) ? data.jobs : [];
    const matches = jobs.filter(
      (j) => j.kind === "jobs" && j.project_id === projectId,
    );
    if (matches.length !== 1 || !matches[0]?.id) {
      if (typeof onUnconfirmed === "function") onUnconfirmed();
      return {
        status: matches.length === 0 ? "missing" : "ambiguous",
        matchCount: matches.length,
      };
    }
    matchedJobId = matches[0].id;
  } catch {
    if (stillCurrent() && typeof onUnconfirmed === "function") {
      onUnconfirmed();
    }
    return { status: ctrl.signal.aborted ? "aborted" : "error" };
  } finally {
    setRecovering(false);
    if (getAbortController() === ctrl) {
      setAbortController(null);
    }
  }

  if (!stillCurrent()) return { status: "aborted" };
  await onResumeJob(matchedJobId);
  return { status: "resumed", jobId: matchedJobId };
}
