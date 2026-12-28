import test, { after, before } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";
import {
  buildCopyActionViewModel,
  buildDiagnosticsViewModel,
  buildServerCopiesViewModel,
  buildStudioStatusViewModel,
  canRequestStudioEstimate,
  canRunAbuseReport,
  canRunServerCopyWrite,
  canRunSessionControl,
  canRunStudioProcessing,
  canRunWorkspaceWrite,
  classifyHealth,
  createPendingRecoveryTracker,
  createRequestGuard,
  dispatchPendingRecovery,
  executeSessionRevocation,
  guardLiveServerCopyAction,
  isValidHealthPayload,
  loadCopyActionStatus,
  loadDiagnosticsSnapshot,
  loadServerCopiesSnapshot,
  loadStudioStatus,
  requiresIssuedSession,
  runStudioSubmissionRecovery,
  SESSION_REVOKE_PROMPT,
} from "./serverStatus.js";

const SLIM_HEALTH = {
  status: "ok",
  version: "1.0.0",
  mode: "control_plane",
  deployment_profile: "public",
  database: "ok",
  ai_available: false,
  public_release_eligible: false,
  abuse_reporting: true,
};

const FULL_PUBLIC_AI_OFF_HEALTH = {
  status: "ok",
  version: "1.0.0",
  deployment_profile: "public",
  database: "ok",
  ai_available: false,
  public_release_eligible: false,
  abuse_reporting: true,
};

const FULL_LOCAL_HEALTH = {
  status: "ok",
  version: "1.0.0",
  edition: "Local Research Preview",
  deployment_profile: "local",
  database: "ok",
  detection_available: true,
  landmark_available: true,
  replacement_available: false,
  ai_available: false,
  public_release_eligible: false,
  public_blocked_models: ["ghost_1_256", "simswap_unofficial_512"],
  active_device: "cpu",
  active_execution_provider: "CPUExecutionProvider",
  strict_sessions: false,
  abuse_reporting: true,
};

const FULL_WORKSPACE = {
  active_jobs: 0,
  jobs: [],
  bytes: 1048576,
  storage_quota_bytes: 2147483648,
  max_active_jobs: 2,
  retention_limit: 168,
  hours: 24,
  session_expires_at: "2027-01-01T00:00:00Z",
  initialized: false,
  loaded_provider: null,
};

const FULL_CAPABILITIES = {
  cpu: "Synthetic Test CPU",
  ram_bytes: 17179869184,
  available_ram_bytes: 8589934592,
  disk_free_bytes: 107374182400,
  nvidia: [],
  execution_providers: ["CPUExecutionProvider"],
  dml_runtime_verified: false,
  cuda_runtime_verified: false,
  models: {
    yunet: { name: "YuNet", verified: true, license: "MIT" },
  },
};

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

let viteServer = null;
let StudioTools = null;
let ServerCopiesMod = null;

before(async () => {
  const server = await createServer({
    server: { middlewareMode: true },
    appType: "custom",
    logLevel: "silent",
  });
  viteServer = server;
  try {
    StudioTools = await server.ssrLoadModule("/src/StudioTools.jsx");
    ServerCopiesMod = await server.ssrLoadModule("/src/ServerCopies.jsx");
  } catch (err) {
    viteServer = null;
    await server.close();
    throw err;
  }
});

after(async () => {
  const server = viteServer;
  viteServer = null;
  if (server) {
    try {
      await server.close();
    } finally {
      StudioTools = null;
      ServerCopiesMod = null;
    }
  }
});

test("classifyHealth uses explicit control_plane mode, preserves legacy full responses, and rejects unknown modes", () => {
  const slim = classifyHealth(SLIM_HEALTH);
  assert.equal(slim.valid, true);
  assert.equal(slim.connected, true);
  assert.equal(slim.isControlPlane, true);
  assert.equal(slim.isFullBackend, false);
  assert.equal(slim.supportsWorkspace, false);
  assert.equal(slim.supportsServerCopies, false);
  assert.equal(slim.supportsCapabilities, false);
  assert.equal(slim.supportsSessions, true);
  assert.equal(slim.supportsReports, true);

  // Full backend in public profile with ai_available:false and omitted mode stays full-backend
  const fullPublic = classifyHealth(FULL_PUBLIC_AI_OFF_HEALTH);
  assert.equal(fullPublic.valid, true);
  assert.equal(fullPublic.isControlPlane, false);
  assert.equal(fullPublic.isFullBackend, true);
  assert.equal(fullPublic.aiAvailable, false);
  assert.equal(fullPublic.supportsWorkspace, true);
  assert.equal(fullPublic.supportsServerCopies, true);
  assert.equal(fullPublic.supportsCapabilities, true);

  // Legacy full backend with local profile and omitted mode stays full-backend
  const fullLocal = classifyHealth(FULL_LOCAL_HEALTH);
  assert.equal(fullLocal.valid, true);
  assert.equal(fullLocal.isControlPlane, false);
  assert.equal(fullLocal.isFullBackend, true);
  assert.equal(fullLocal.supportsServerCopies, true);

  // Explicit mode:"full" is also accepted as full-backend
  const explicitFull = classifyHealth({ ...FULL_LOCAL_HEALTH, mode: "full" });
  assert.equal(explicitFull.valid, true);
  assert.equal(explicitFull.isFullBackend, true);

  // Unknown explicit modes must NEVER enable writes by default
  for (const unknownMode of ["read_only", "maintenance", "canary_unknown"]) {
    const res = classifyHealth({
      status: "ok",
      version: "1.0.0",
      database: "ok",
      mode: unknownMode,
    });
    assert.equal(res.valid, false);
    assert.equal(res.connected, false);
    assert.equal(res.mode, "unsupported");
    assert.equal(res.isFullBackend, false);
    assert.equal(res.supportsWorkspace, false);
    assert.equal(res.supportsServerCopies, false);
    assert.equal(res.supportsSessions, false);
    assert.equal(res.supportsReports, false);
  }

  // Malformed health payloads fail closed cleanly
  for (const bad of [
    null,
    undefined,
    "<html>not json</html>",
    [],
    {},
    { status: "error", database: "ok" },
    { status: "ok", database: "down" },
    { status: "ok", database: "ok", mode: 123 },
  ]) {
    assert.equal(isValidHealthPayload(bad), false);
    const classified = classifyHealth(bad);
    assert.equal(classified.valid, false);
    assert.equal(classified.connected, false);
    assert.equal(classified.supportsWorkspace, false);
    assert.equal(classified.supportsServerCopies, false);
    assert.equal(classified.supportsSessions, false);
  }
});

test("Healthy slim API: suppresses unsupported requests and renders connected control plane without undefined/NaN", async () => {
  const calls = [];
  const fetchHealth = async () => {
    calls.push("GET /health");
    return { data: SLIM_HEALTH };
  };
  const forbidden = (label) => async () => {
    calls.push("FORBIDDEN " + label);
    throw new Error("Unsupported endpoint must not be called: " + label);
  };

  const diagSnap = await loadDiagnosticsSnapshot({
    fetchHealth,
    fetchCapabilities: forbidden("/system/capabilities"),
    fetchWorkspace: forbidden("/workspace"),
  });
  const copiesSnap = await loadServerCopiesSnapshot({
    offset: 0,
    fetchHealth,
    fetchProjects: forbidden("/projects"),
  });
  const copyActionSnap = await loadCopyActionStatus({ fetchHealth });

  assert.deepEqual(calls, ["GET /health", "GET /health", "GET /health"]);
  assert.equal(diagSnap.status, "control_plane");
  assert.equal(copiesSnap.status, "control_plane");
  assert.equal(copyActionSnap.status, "control_plane");

  // Handler write guards block unsupported writes while preserving reporting and issued-session control
  assert.equal(canRunWorkspaceWrite(diagSnap), false);
  assert.equal(canRunServerCopyWrite(copiesSnap), false);
  assert.equal(canRunServerCopyWrite(copyActionSnap), false);
  assert.equal(canRunSessionControl(diagSnap, { hasIssuedSession: true }), true);
  assert.equal(canRunAbuseReport(diagSnap), true);

  // Static markup assertions for Diagnostics, ServerCopies, and CopyAction
  const diagHtml = renderToStaticMarkup(
    React.createElement(StudioTools.Diagnostics, {
      initialSnapshot: diagSnap,
      api: { hasIssuedSession: () => true },
    }),
  );
  assert.match(diagHtml, /Control plane connected/);
  assert.match(
    diagHtml,
    /AI processing and server copies require the full local backend/,
  );
  assert.doesNotMatch(diagHtml, /Backend unavailable/);
  assert.doesNotMatch(diagHtml, /NaN|undefined/);
  assert.doesNotMatch(diagHtml, /3 weights uncleared/);
  assert.doesNotMatch(diagHtml, /Active jobs/);
  assert.doesNotMatch(diagHtml, /Storage/);
  assert.doesNotMatch(diagHtml, /Save retention/);
  assert.doesNotMatch(diagHtml, /Run scheduled cleanup now/);
  assert.doesNotMatch(diagHtml, /Reset workspace/);
  assert.doesNotMatch(diagHtml, /Download diagnostics/);
  assert.match(diagHtml, /Revoke session/);
  assert.match(diagHtml, /Report misuse or safety concern/);

  const copiesHtml = renderToStaticMarkup(
    React.createElement(ServerCopiesMod.ServerCopies, {
      edit: () => {},
      modal: () => {},
      initialSnapshot: copiesSnap,
    }),
  );
  assert.match(copiesHtml, /Control plane connected/);
  assert.match(copiesHtml, /Server copies require the full local backend/);
  assert.doesNotMatch(copiesHtml, /Not Found/);
  assert.doesNotMatch(copiesHtml, /Delete server copy/);
  assert.doesNotMatch(copiesHtml, />Open</);
  assert.doesNotMatch(copiesHtml, />Rename</);

  const copyActionHtml = renderToStaticMarkup(
    React.createElement(ServerCopiesMod.CopyAction, {
      p: { name: "Synthetic Demo", consent: true },
      modal: () => {},
      done: () => {},
      initialSnapshot: copyActionSnap,
    }),
  );
  assert.match(copyActionHtml, /Control plane connected/);
  assert.match(copyActionHtml, /disabled=""[^>]*>Save to local server</);
  assert.doesNotMatch(copyActionHtml, /Local API is currently offline/);
});

test("Full backend with AI unavailable (public and local shapes) still supports workspace and server copies", async () => {
  for (const [label, healthPayload, capReject403] of [
    ["public", FULL_PUBLIC_AI_OFF_HEALTH, true],
    ["local", FULL_LOCAL_HEALTH, false],
  ]) {
    const calls = [];
    const fetchHealth = async () => {
      calls.push("GET /health");
      return { data: healthPayload };
    };
    const fetchCapabilities = async () => {
      calls.push("GET /system/capabilities");
      if (capReject403) {
        const err = new Error("Restricted");
        err.status = 403;
        throw err;
      }
      return { data: FULL_CAPABILITIES };
    };
    const fetchWorkspace = async () => {
      calls.push("GET /workspace");
      return { data: FULL_WORKSPACE };
    };
    const fetchProjects = async (_signal, offset) => {
      calls.push(`GET /projects?offset=${offset}`);
      return {
        data: [
          {
            id: "proj-1",
            name: "Authorized Demo Copy",
            video_id: "vid-1",
            updated_at: "2026-12-28T12:00:00Z",
          },
        ],
      };
    };

    const diagSnap = await loadDiagnosticsSnapshot({
      fetchHealth,
      fetchCapabilities,
      fetchWorkspace,
    });
    const copiesSnap = await loadServerCopiesSnapshot({
      offset: 0,
      fetchHealth,
      fetchProjects,
    });
    const copyActionSnap = await loadCopyActionStatus({ fetchHealth });

    assert.deepEqual(
      calls,
      [
        "GET /health",
        "GET /system/capabilities",
        "GET /workspace",
        "GET /health",
        "GET /projects?offset=0",
        "GET /health",
      ],
      `Expected full request set for ${label} profile`,
    );
    assert.equal(diagSnap.status, "full");
    assert.equal(diagSnap.partialErrors.length, 0);
    assert.equal(canRunWorkspaceWrite(diagSnap), true);
    assert.equal(copiesSnap.status, "full");
    assert.equal(copiesSnap.items.length, 1);
    assert.equal(canRunServerCopyWrite(copiesSnap), true);
    assert.equal(copyActionSnap.status, "full");
    assert.equal(canRunServerCopyWrite(copyActionSnap), true);

    const copyActionVm = buildCopyActionViewModel(copyActionSnap);
    assert.equal(copyActionVm.canSave, true);

    const copyActionHtml = renderToStaticMarkup(
      React.createElement(ServerCopiesMod.CopyAction, {
        p: { name: "Demo", consent: true },
        modal: () => {},
        done: () => {},
        initialSnapshot: copyActionSnap,
      }),
    );
    assert.doesNotMatch(copyActionHtml, /disabled=""[^>]*>Save to local server</);
    assert.match(copyActionHtml, />Save to local server</);

    const copiesHtml = renderToStaticMarkup(
      React.createElement(ServerCopiesMod.ServerCopies, {
        edit: () => {},
        modal: () => {},
        initialSnapshot: copiesSnap,
      }),
    );
    assert.match(copiesHtml, /Authorized Demo Copy/);
    assert.match(copiesHtml, />Open</);
    assert.match(copiesHtml, />Delete</);

    const diagHtml = renderToStaticMarkup(
      React.createElement(StudioTools.Diagnostics, {
        initialSnapshot: diagSnap,
        api: { hasIssuedSession: () => true },
      }),
    );
    assert.match(diagHtml, /Backend connected/);
    assert.match(diagHtml, /Save retention/);
    assert.match(diagHtml, /Run scheduled cleanup now/);
    assert.match(diagHtml, /Reset workspace/);
    assert.doesNotMatch(diagHtml, /NaN|undefined/);
  }
});

test("Partial failure preserves valid full-backend health and reports unavailable optional feature", async () => {
  const diagSnap = await loadDiagnosticsSnapshot({
    fetchHealth: async () => ({ data: FULL_LOCAL_HEALTH }),
    fetchCapabilities: async () => ({ data: FULL_CAPABILITIES }),
    fetchWorkspace: async () => {
      const err = new Error("Workspace store unavailable");
      err.status = 500;
      throw err;
    },
  });

  assert.equal(diagSnap.status, "full");
  assert.equal(diagSnap.capability.connected, true);
  assert.equal(diagSnap.workspace, null);
  assert.equal(diagSnap.partialErrors.length, 1);
  assert.equal(diagSnap.partialErrors[0].feature, "workspace");
  assert.equal(canRunWorkspaceWrite(diagSnap), false);
  assert.equal(canRunSessionControl(diagSnap), true);

  const diagHtml = renderToStaticMarkup(
    React.createElement(StudioTools.Diagnostics, { initialSnapshot: diagSnap }),
  );
  assert.match(diagHtml, /Backend connected/);
  assert.match(diagHtml, /Workspace status unavailable/);
  assert.match(diagHtml, /Workspace store unavailable/);
  assert.doesNotMatch(diagHtml, /Backend unavailable/);
  assert.doesNotMatch(diagHtml, /NaN|undefined/);
  assert.doesNotMatch(diagHtml, /Save retention/);
  assert.doesNotMatch(diagHtml, /Reset workspace/);

  const copiesSnap = await loadServerCopiesSnapshot({
    fetchHealth: async () => ({ data: FULL_LOCAL_HEALTH }),
    fetchProjects: async () => {
      const err = new Error("Database busy");
      err.status = 503;
      throw err;
    },
  });
  assert.equal(copiesSnap.status, "partial_error");
  assert.equal(copiesSnap.capability.connected, true);
  assert.equal(canRunServerCopyWrite(copiesSnap), false);
  const copiesVm = buildServerCopiesViewModel(copiesSnap);
  assert.equal(copiesVm.canRetry, true);
  assert.equal(copiesVm.canInteract, false);
  assert.match(copiesVm.statusText, /Backend connected, but server copies/);
  assert.match(copiesVm.statusText, /Database busy/);
});

test("Offline, invalid health, and unknown explicit mode disable all writes and retry restores controls", async () => {
  let modeState = "offline";
  let workspaceCalls = 0;
  let projectCalls = 0;

  const fetchHealth = async () => {
    if (modeState === "offline") throw new Error("Local API unavailable.");
    if (modeState === "unknown") {
      return {
        data: { status: "ok", version: "1.0.0", database: "ok", mode: "read_only" },
      };
    }
    return { data: FULL_LOCAL_HEALTH };
  };
  const fetchWorkspace = async () => {
    workspaceCalls += 1;
    return { data: FULL_WORKSPACE };
  };
  const fetchProjects = async () => {
    projectCalls += 1;
    return { data: [] };
  };

  // Offline pass
  const offlineDiag = await loadDiagnosticsSnapshot({
    fetchHealth,
    fetchCapabilities: async () => ({ data: FULL_CAPABILITIES }),
    fetchWorkspace,
  });
  const offlineCopies = await loadServerCopiesSnapshot({
    fetchHealth,
    fetchProjects,
  });
  const offlineCopyAction = await loadCopyActionStatus({ fetchHealth });

  assert.equal(workspaceCalls, 0);
  assert.equal(projectCalls, 0);
  assert.equal(offlineDiag.status, "offline");
  assert.equal(offlineCopies.status, "offline");
  assert.equal(offlineCopyAction.status, "offline");
  assert.equal(canRunWorkspaceWrite(offlineDiag), false);
  assert.equal(canRunServerCopyWrite(offlineCopies), false);
  assert.equal(canRunServerCopyWrite(offlineCopyAction), false);
  assert.equal(canRunSessionControl(offlineDiag), false);

  // Unknown explicit mode must fail closed without issuing optional calls or enabling writes
  modeState = "unknown";
  const unknownDiag = await loadDiagnosticsSnapshot({
    fetchHealth,
    fetchCapabilities: async () => ({ data: FULL_CAPABILITIES }),
    fetchWorkspace,
  });
  const unknownCopies = await loadServerCopiesSnapshot({
    fetchHealth,
    fetchProjects,
  });
  const unknownCopyAction = await loadCopyActionStatus({ fetchHealth });

  assert.equal(workspaceCalls, 0);
  assert.equal(projectCalls, 0);
  assert.equal(unknownDiag.status, "offline");
  assert.match(unknownDiag.error, /unsupported mode/i);
  assert.equal(unknownCopies.status, "offline");
  assert.equal(unknownCopyAction.status, "offline");
  assert.equal(canRunWorkspaceWrite(unknownDiag), false);
  assert.equal(canRunServerCopyWrite(unknownCopies), false);
  assert.equal(canRunServerCopyWrite(unknownCopyAction), false);

  // Invalid payload pass
  const invalidCopyAction = await loadCopyActionStatus({
    fetchHealth: async () => ({ data: { status: "degraded" } }),
  });
  assert.equal(invalidCopyAction.status, "offline");
  assert.match(invalidCopyAction.error, /invalid health response/i);
  assert.equal(buildCopyActionViewModel(invalidCopyAction).canRetry, true);
  assert.equal(buildCopyActionViewModel(invalidCopyAction).canSave, false);

  // Successful retry restores controls, while in-flight checking stays locked
  modeState = "full";
  const restoredDiag = await loadDiagnosticsSnapshot({
    fetchHealth,
    fetchCapabilities: async () => ({ data: FULL_CAPABILITIES }),
    fetchWorkspace,
  });
  const restoredCopies = await loadServerCopiesSnapshot({
    fetchHealth,
    fetchProjects,
  });
  const restoredCopyAction = await loadCopyActionStatus({ fetchHealth });

  assert.equal(workspaceCalls, 1);
  assert.equal(projectCalls, 1);
  assert.equal(restoredDiag.status, "full");
  assert.equal(canRunWorkspaceWrite(restoredDiag, { checking: true }), false);
  assert.equal(canRunWorkspaceWrite(restoredDiag, { checking: false }), true);
  assert.equal(
    buildDiagnosticsViewModel(restoredDiag, { checking: true })
      .canManageWorkspace,
    false,
  );
  assert.equal(
    buildServerCopiesViewModel(restoredCopies, { checking: true }).canInteract,
    false,
  );
  assert.equal(
    buildServerCopiesViewModel(restoredCopies, { checking: false }).canInteract,
    true,
  );
  assert.equal(
    buildCopyActionViewModel(restoredCopyAction, { checking: true }).canSave,
    false,
  );
  assert.equal(
    buildCopyActionViewModel(restoredCopyAction, { checking: false }).canSave,
    true,
  );
});

test("Races, rapid refresh, unmount cancellation, and timeout never corrupt newer state", async () => {
  const guard = createRequestGuard();
  const slowFull = deferred();
  const fastSlim = deferred();
  let currentState = null;

  // 1. Slow full-backend response arrives AFTER a newer slim response
  const req1 = guard.next();
  const p1 = loadDiagnosticsSnapshot({
    signal: req1.signal,
    fetchHealth: () => slowFull.promise,
    fetchCapabilities: async () => ({ data: FULL_CAPABILITIES }),
    fetchWorkspace: async () => ({ data: FULL_WORKSPACE }),
  }).then((res) => {
    if (req1.isCurrent() && !res.aborted) currentState = res;
    return res;
  });

  const req2 = guard.next();
  assert.equal(req1.signal.aborted, true);
  assert.equal(req1.isCurrent(), false);
  assert.equal(req2.isCurrent(), true);

  const p2 = loadDiagnosticsSnapshot({
    signal: req2.signal,
    fetchHealth: () => fastSlim.promise,
    fetchCapabilities: async () => ({ data: null }),
    fetchWorkspace: async () => ({ data: FULL_WORKSPACE }),
  }).then((res) => {
    if (req2.isCurrent() && !res.aborted) currentState = res;
    return res;
  });

  fastSlim.resolve({ data: SLIM_HEALTH });
  const r2 = await p2;
  assert.equal(r2.status, "control_plane");
  assert.equal(currentState.status, "control_plane");

  slowFull.resolve({ data: FULL_LOCAL_HEALTH });
  const r1 = await p1;
  assert.equal(r1.aborted, true);
  assert.equal(currentState.status, "control_plane");

  // 2. Slow full-backend response arrives AFTER a newer offline failure
  const slowFull2 = deferred();
  const req3 = guard.next();
  const p3 = loadDiagnosticsSnapshot({
    signal: req3.signal,
    fetchHealth: () => slowFull2.promise,
    fetchCapabilities: async () => ({ data: FULL_CAPABILITIES }),
    fetchWorkspace: async () => ({ data: FULL_WORKSPACE }),
  }).then((res) => {
    if (req3.isCurrent() && !res.aborted) currentState = res;
    return res;
  });

  const req4 = guard.next();
  const p4 = loadDiagnosticsSnapshot({
    signal: req4.signal,
    fetchHealth: async () => {
      throw new Error("Connection refused");
    },
    fetchCapabilities: async () => ({ data: null }),
    fetchWorkspace: async () => ({ data: null }),
  }).then((res) => {
    if (req4.isCurrent() && !res.aborted) currentState = res;
    return res;
  });

  const r4 = await p4;
  assert.equal(r4.status, "offline");
  assert.equal(currentState.status, "offline");

  slowFull2.resolve({ data: FULL_LOCAL_HEALTH });
  const r3 = await p3;
  assert.equal(r3.aborted, true);
  assert.equal(currentState.status, "offline");

  // 3. Unmount / navigation cancellation causes no misleading error
  const req5 = guard.next();
  const pendingNav = deferred();
  const p5 = loadServerCopiesSnapshot({
    signal: req5.signal,
    fetchHealth: (sig) =>
      new Promise((resolve, reject) => {
        sig.addEventListener(
          "abort",
          () => reject(new DOMException("Aborted", "AbortError")),
          { once: true },
        );
        pendingNav.promise.then(resolve, reject);
      }),
    fetchProjects: async () => ({ data: [] }),
  });

  guard.cancel();
  const r5 = await p5;
  assert.equal(r5.aborted, true);
  assert.equal(req5.isCurrent(), false);
  assert.equal(currentState.status, "offline");

  // 4. CopyAction timeout reports offline error rather than silent abort
  const timedOut = await loadCopyActionStatus({
    timeoutMs: 15,
    fetchHealth: (sig) =>
      new Promise((_resolve, reject) => {
        sig.addEventListener("abort", () => reject(sig.reason), { once: true });
      }),
  });
  assert.equal(timedOut.aborted, false);
  assert.equal(timedOut.status, "offline");
  assert.match(timedOut.error, /timed out/i);
});

test("Confirmation dialog handler captured before mode change or unmount cannot perform stale mutations", async () => {
  const fullSnap = await loadServerCopiesSnapshot({
    fetchHealth: async () => ({ data: FULL_LOCAL_HEALTH }),
    fetchProjects: async () => ({
      data: [{ id: "p1", name: "Demo", video_id: "v1", updated_at: "2026-12-28T00:00:00Z" }],
    }),
  });
  const slimSnap = await loadServerCopiesSnapshot({
    fetchHealth: async () => ({ data: SLIM_HEALTH }),
    fetchProjects: async () => {
      throw new Error("Should not be called");
    },
  });
  const offlineSnap = await loadServerCopiesSnapshot({
    fetchHealth: async () => {
      throw new Error("Offline");
    },
    fetchProjects: async () => ({ data: [] }),
  });

  const liveState = {
    snapshot: fullSnap,
    checking: false,
    working: false,
    mounted: true,
  };
  let mutations = 0;
  let blockedCalls = 0;

  // Capture handler while full backend is active (as an open modal confirmation does)
  const capturedDelete = guardLiveServerCopyAction(
    () => liveState,
    async () => {
      mutations += 1;
      return true;
    },
    () => {
      blockedCalls += 1;
    },
  );

  // Mode switches to control_plane BEFORE user clicks confirm in the open dialog
  liveState.snapshot = slimSnap;
  assert.equal(await capturedDelete("p1", true), false);
  assert.equal(mutations, 0);
  assert.equal(blockedCalls, 1);

  // Backend goes offline
  liveState.snapshot = offlineSnap;
  assert.equal(await capturedDelete("p1", true), false);
  assert.equal(mutations, 0);
  assert.equal(blockedCalls, 2);

  // Refresh in progress
  liveState.snapshot = fullSnap;
  liveState.checking = true;
  assert.equal(await capturedDelete("p1", true), false);
  assert.equal(mutations, 0);
  assert.equal(blockedCalls, 3);

  // Component unmounted while dialog callback still referenced
  liveState.checking = false;
  liveState.mounted = false;
  assert.equal(await capturedDelete("p1", true), false);
  assert.equal(mutations, 0);
  assert.equal(blockedCalls, 4);

  // Only when mounted, idle, and full-backend does the action run
  liveState.mounted = true;
  assert.equal(await capturedDelete("p1", true), true);
  assert.equal(mutations, 1);
  assert.equal(blockedCalls, 4);
});

test("Draft and session safety: fresh strict-session browser cannot trigger 401 bootstrap revocation, and disclosure names local + server effects", async () => {
  const slimPublicSnap = await loadDiagnosticsSnapshot({
    fetchHealth: async () => ({ data: SLIM_HEALTH }),
    fetchCapabilities: async () => {
      throw new Error("forbidden");
    },
    fetchWorkspace: async () => {
      throw new Error("forbidden");
    },
  });
  const fullLocalSnap = await loadDiagnosticsSnapshot({
    fetchHealth: async () => ({ data: FULL_LOCAL_HEALTH }),
    fetchCapabilities: async () => ({ data: FULL_CAPABILITIES }),
    fetchWorkspace: async () => ({ data: FULL_WORKSPACE }),
  });

  // Strict public profile requires an issued server session before revocation is permitted
  assert.equal(requiresIssuedSession(slimPublicSnap), true);
  assert.equal(requiresIssuedSession(fullLocalSnap), false);
  assert.equal(
    canRunSessionControl(slimPublicSnap, { hasIssuedSession: false }),
    false,
  );
  assert.equal(
    canRunSessionControl(slimPublicSnap, { hasIssuedSession: true }),
    true,
  );
  assert.equal(
    canRunSessionControl(fullLocalSnap, { hasIssuedSession: false }),
    true,
  );

  // Fresh browser without issued session: Revoke button is disabled with clear local-draft notice
  const freshHtml = renderToStaticMarkup(
    React.createElement(StudioTools.Diagnostics, {
      initialSnapshot: slimPublicSnap,
      api: { hasIssuedSession: () => false },
    }),
  );
  assert.match(freshHtml, /No server session has been issued for this browser yet/);
  assert.match(
    freshHtml,
    /disabled=""[^>]*>Revoke session &amp; start fresh anonymous workspace</,
  );
  // Explicit disclosure of BOTH server and local draft/preference consequences
  assert.match(
    freshHtml,
    /erases server projects and media for this session, and clears this browser’s local drafts and saved preferences/,
  );

  // Browser with issued session: Revoke button is enabled and still shows full disclosure
  const issuedHtml = renderToStaticMarkup(
    React.createElement(StudioTools.Diagnostics, {
      initialSnapshot: slimPublicSnap,
      api: { hasIssuedSession: () => true },
    }),
  );
  assert.doesNotMatch(
    issuedHtml,
    /No server session has been issued for this browser yet/,
  );
  assert.doesNotMatch(
    issuedHtml,
    /disabled=""[^>]*>Revoke session &amp; start fresh anonymous workspace</,
  );
  assert.match(
    issuedHtml,
    />Revoke session &amp; start fresh anonymous workspace</,
  );
});

test("Slim local control-plane health omitting strict_sessions blocks unissued revocation and rechecks state at confirmation time", async () => {
  const slimLocalHealth = {
    status: "ok",
    version: "1.0.0",
    mode: "control_plane",
    deployment_profile: "local",
    database: "ok",
    ai_available: false,
    public_release_eligible: false,
    abuse_reporting: true,
  };
  let healthCalls = 0;
  let capCalls = 0;
  let wsCalls = 0;
  const slimLocalSnap = await loadDiagnosticsSnapshot({
    fetchHealth: async () => {
      healthCalls += 1;
      return { data: slimLocalHealth };
    },
    fetchCapabilities: async () => {
      capCalls += 1;
      throw new Error("forbidden");
    },
    fetchWorkspace: async () => {
      wsCalls += 1;
      throw new Error("forbidden");
    },
  });
  assert.equal(healthCalls, 1);
  assert.equal(capCalls, 0);
  assert.equal(wsCalls, 0);
  assert.equal(slimLocalSnap.status, "control_plane");
  assert.equal(requiresIssuedSession(slimLocalSnap), true);
  assert.equal(
    canRunSessionControl(slimLocalSnap, { hasIssuedSession: false }),
    false,
  );
  assert.equal(
    canRunSessionControl(slimLocalSnap, { hasIssuedSession: true }),
    true,
  );

  // Rendered UI disables revocation and shows local-draft notice on slim local without issued session
  const unissuedHtml = renderToStaticMarkup(
    React.createElement(StudioTools.Diagnostics, {
      initialSnapshot: slimLocalSnap,
      api: { hasIssuedSession: () => false },
    }),
  );
  assert.match(
    unissuedHtml,
    /No server session has been issued for this browser yet/,
  );
  assert.match(
    unissuedHtml,
    /disabled=""[^>]*>Revoke session &amp; start fresh anonymous workspace</,
  );

  // Handler execution counters
  let promptCalls = 0;
  let deleteCalls = 0;
  let postSessionCalls = 0;
  let resetDraftsCalls = 0;
  let reloadCalls = 0;
  const errors = [];
  const resetCounters = () => {
    promptCalls = 0;
    deleteCalls = 0;
    postSessionCalls = 0;
    resetDraftsCalls = 0;
    reloadCalls = 0;
    errors.length = 0;
  };

  let issuedMarker = false;
  const liveState = {
    snapshot: slimLocalSnap,
    checking: false,
    activeJobs: 0,
    mounted: true,
  };

  const runRevoke = ({ promptImpl, revokeImpl }) =>
    executeSessionRevocation({
      getLiveState: () => liveState,
      getHasIssuedSession: () => issuedMarker,
      promptFn: (msg) => {
        promptCalls += 1;
        assert.equal(msg, SESSION_REVOKE_PROMPT);
        assert.match(msg, /server projects and media/i);
        assert.match(msg, /local drafts and saved preferences/i);
        return promptImpl(msg);
      },
      revokeFn: async (opts) => {
        deleteCalls += 1;
        return revokeImpl(opts);
      },
      resetDraftsFn: async () => {
        resetDraftsCalls += 1;
      },
      createSessionFn: async () => {
        postSessionCalls += 1;
      },
      reloadFn: () => {
        reloadCalls += 1;
      },
      onError: (m) => errors.push(m),
    });

  // 1. Fresh browser (no issued session) on slim local health without strict_sessions: blocked before prompt
  resetCounters();
  const blockedUnissued = await runRevoke({
    promptImpl: () => "DELETE",
    revokeImpl: async () => ({ revoked: true }),
  });
  assert.equal(blockedUnissued.status, "blocked");
  assert.equal(promptCalls, 0);
  assert.equal(deleteCalls, 0);
  assert.equal(postSessionCalls, 0);
  assert.equal(resetDraftsCalls, 0);
  assert.equal(reloadCalls, 0);

  // 2. Issued session marker cleared while prompt is open: rechecked at confirmation time -> blocked
  resetCounters();
  issuedMarker = true;
  const blockedAfterPrompt = await runRevoke({
    promptImpl: () => {
      issuedMarker = false;
      return "DELETE";
    },
    revokeImpl: async () => ({ revoked: true }),
  });
  assert.equal(blockedAfterPrompt.status, "blocked");
  assert.equal(promptCalls, 1);
  assert.equal(deleteCalls, 0);
  assert.equal(postSessionCalls, 0);
  assert.equal(resetDraftsCalls, 0);
  assert.equal(reloadCalls, 0);

  // 3. Cancelled prompt (null) and wrong confirmation ("delete"): zero mutations
  issuedMarker = true;
  for (const answer of [null, "", "delete", "RESET"]) {
    resetCounters();
    const res = await runRevoke({
      promptImpl: () => answer,
      revokeImpl: async () => ({ revoked: true }),
    });
    assert.equal(res.status, "cancelled");
    assert.equal(promptCalls, 1);
    assert.equal(deleteCalls, 0);
    assert.equal(postSessionCalls, 0);
    assert.equal(resetDraftsCalls, 0);
    assert.equal(reloadCalls, 0);
  }

  // 4. Expired session / failed DELETE: zero replacement session POSTs, zero draft resets, error surfaced
  resetCounters();
  issuedMarker = true;
  const failedDelete = await runRevoke({
    promptImpl: () => "DELETE",
    revokeImpl: async () => {
      const err = new Error("Anonymous session expired or unknown.");
      err.status = 401;
      throw err;
    },
  });
  assert.equal(failedDelete.status, "error");
  assert.equal(deleteCalls, 1);
  assert.equal(postSessionCalls, 0);
  assert.equal(resetDraftsCalls, 0);
  assert.equal(reloadCalls, 0);
  assert.deepEqual(errors, ["Anonymous session expired or unknown."]);

  // 5. Valid issued session + explicit DELETE on isolated fixture succeeds cleanly
  resetCounters();
  issuedMarker = true;
  const succeeded = await runRevoke({
    promptImpl: () => "DELETE",
    revokeImpl: async (opts) => {
      assert.deepEqual(opts, { deleteData: true, confirm: "DELETE" });
      return { revoked: true };
    },
  });
  assert.equal(succeeded.status, "revoked");
  assert.equal(deleteCalls, 1);
  assert.equal(resetDraftsCalls, 1);
  assert.equal(postSessionCalls, 1);
  assert.equal(reloadCalls, 1);
});

test("Studio slim mode (local and public): shows connected control plane with zero capabilities or estimate calls", async () => {
  const slimLocal = {
    ...SLIM_HEALTH,
    deployment_profile: "local",
  };
  for (const [label, payload] of [
    ["public", SLIM_HEALTH],
    ["local", slimLocal],
  ]) {
    let healthCalls = 0;
    let capCalls = 0;
    const snap = await loadStudioStatus({
      fetchHealth: async () => {
        healthCalls += 1;
        return { data: payload };
      },
      fetchCapabilities: async () => {
        capCalls += 1;
        throw new Error("Capabilities must not be called in slim mode");
      },
    });
    assert.equal(healthCalls, 1, `${label}: expected single health read`);
    assert.equal(capCalls, 0, `${label}: capabilities must be skipped`);
    assert.equal(snap.status, "control_plane");
    assert.equal(snap.capabilities, null);
    assert.equal(canRunStudioProcessing(snap), false);

    // Even after loading the bundled synthetic sample, server estimates stay suppressed
    assert.equal(
      canRequestStudioEstimate(snap, {
        checking: false,
        native512: false,
        hasVideo: true,
        genBusy: false,
        hasGeneratedJob: false,
      }),
      false,
    );

    const vm = buildStudioStatusViewModel(snap);
    assert.equal(vm.state, "control_plane");
    assert.equal(vm.badgeLabel, "Control plane connected");
    assert.match(
      vm.bannerMessage,
      /Control plane connected\. Use the full local backend for processing\. Browser drafts are available\./,
    );
    assert.doesNotMatch(vm.engineStatus, /offline/i);
    assert.doesNotMatch(vm.readinessOverride, /offline/i);
    assert.equal(vm.canRunProcessing, false);
    assert.equal(vm.canGenerateEngine, false);
    assert.equal(vm.showRecheck, true);
  }
});

test("Studio full backend with AI disabled (local & public shapes) and partial capabilities failure preserves connected state", async () => {
  // 1. Legacy full local backend with AI/replacement unavailable
  let localHealthCalls = 0;
  let localCapCalls = 0;
  const fullLocal = await loadStudioStatus({
    fetchHealth: async () => {
      localHealthCalls += 1;
      return { data: FULL_LOCAL_HEALTH };
    },
    fetchCapabilities: async () => {
      localCapCalls += 1;
      return { data: { ...FULL_CAPABILITIES, replacement_available: false } };
    },
  });
  assert.equal(localHealthCalls, 1);
  assert.equal(localCapCalls, 1);
  assert.equal(fullLocal.status, "full");
  assert.equal(canRunStudioProcessing(fullLocal), true);
  // Clip loaded before health completed can request estimate once full backend resolves
  assert.equal(
    canRequestStudioEstimate(null, { checking: true, hasVideo: true }),
    false,
  );
  assert.equal(
    canRequestStudioEstimate(fullLocal, { checking: false, hasVideo: true }),
    true,
  );
  // Existing native512 / busy / generatedJob exclusions remain enforced
  assert.equal(
    canRequestStudioEstimate(fullLocal, { native512: true, hasVideo: true }),
    false,
  );
  assert.equal(
    canRequestStudioEstimate(fullLocal, { hasVideo: true, genBusy: true }),
    false,
  );
  assert.equal(
    canRequestStudioEstimate(fullLocal, { hasVideo: true, hasGeneratedJob: true }),
    false,
  );
  const localVm = buildStudioStatusViewModel(fullLocal);
  assert.equal(localVm.state, "full");
  assert.equal(localVm.canRunProcessing, true);
  assert.equal(localVm.canGenerateEngine, false);
  assert.doesNotMatch(localVm.engineStatus, /Local backend offline/i);

  // 2. Full public backend with omitted mode, AI disabled, and 403 capabilities restriction
  const fullPublic = await loadStudioStatus({
    fetchHealth: async () => ({ data: FULL_PUBLIC_AI_OFF_HEALTH }),
    fetchCapabilities: async () => {
      const err = new Error("Restricted");
      err.status = 403;
      throw err;
    },
  });
  assert.equal(fullPublic.status, "full");
  assert.equal(fullPublic.capabilities, null);
  assert.equal(fullPublic.capabilitiesError, "");
  assert.equal(canRunStudioProcessing(fullPublic), true);
  assert.equal(
    canRequestStudioEstimate(fullPublic, { hasVideo: true }),
    true,
  );
  const publicVm = buildStudioStatusViewModel(fullPublic);
  assert.equal(publicVm.state, "partial");
  assert.equal(publicVm.badgeLabel, "Backend connected");
  assert.doesNotMatch(publicVm.engineStatus, /offline/i);
  assert.equal(publicVm.canGenerateEngine, false);

  // 3. Full backend where optional /system/capabilities returns 500 preserves health connection
  const partial500 = await loadStudioStatus({
    fetchHealth: async () => ({ data: FULL_LOCAL_HEALTH }),
    fetchCapabilities: async () => {
      const err = new Error("Capability probe failed");
      err.status = 500;
      throw err;
    },
  });
  assert.equal(partial500.status, "full");
  assert.equal(partial500.capability.connected, true);
  assert.match(partial500.capabilitiesError, /Capability probe failed/);
  const partialVm = buildStudioStatusViewModel(partial500);
  assert.equal(partialVm.state, "partial");
  assert.equal(partialVm.badgeLabel, "Backend connected");
  assert.match(partialVm.bannerMessage, /Backend connected, but engine capabilities/);
  assert.equal(partialVm.showRecheck, true);
});

test("Studio races, rapid retries, abort, and estimate invalidation cannot leak stale state", async () => {
  const guard = createRequestGuard();
  const slowFull = deferred();
  const fastSlim = deferred();
  let current = null;

  const req1 = guard.next();
  const p1 = loadStudioStatus({
    signal: req1.signal,
    fetchHealth: () => slowFull.promise,
    fetchCapabilities: async () => ({
      data: { ...FULL_CAPABILITIES, replacement_available: true },
    }),
  }).then((res) => {
    if (req1.isCurrent() && !res.aborted) current = res;
    return res;
  });

  // Rapid retry supersedes req1 with a newer slim control-plane response
  const req2 = guard.next();
  assert.equal(req1.signal.aborted, true);
  assert.equal(req1.isCurrent(), false);
  const p2 = loadStudioStatus({
    signal: req2.signal,
    fetchHealth: () => fastSlim.promise,
    fetchCapabilities: async () => {
      throw new Error("forbidden");
    },
  }).then((res) => {
    if (req2.isCurrent() && !res.aborted) current = res;
    return res;
  });

  fastSlim.resolve({ data: SLIM_HEALTH });
  await p2;
  assert.equal(current.status, "control_plane");
  assert.equal(canRunStudioProcessing(current), false);
  assert.equal(canRequestStudioEstimate(current, { hasVideo: true }), false);

  // Stale full response resolves late — must NOT overwrite slim state or re-enable processing
  slowFull.resolve({ data: FULL_LOCAL_HEALTH });
  const r1 = await p1;
  assert.equal(r1.aborted, true);
  assert.equal(current.status, "control_plane");
  assert.equal(canRunStudioProcessing(current), false);

  // Aborting an active check during navigation/unmount leaves no error state
  const req3 = guard.next();
  const pending = deferred();
  const p3 = loadStudioStatus({
    signal: req3.signal,
    fetchHealth: (sig) =>
      new Promise((resolve, reject) => {
        sig.addEventListener(
          "abort",
          () => reject(new DOMException("Aborted", "AbortError")),
          { once: true },
        );
        pending.promise.then(resolve, reject);
      }),
    fetchCapabilities: async () => ({ data: FULL_CAPABILITIES }),
  });
  guard.cancel();
  const r3 = await p3;
  assert.equal(r3.aborted, true);
  assert.equal(current.status, "control_plane");
});

test("Studio offline, invalid, timed-out, and unsupported-mode backends block processing until valid recovery", async () => {
  let capCalls = 0;
  const forbiddenCap = async () => {
    capCalls += 1;
    return { data: FULL_CAPABILITIES };
  };

  const offline = await loadStudioStatus({
    fetchHealth: async () => {
      throw new Error("Connection refused");
    },
    fetchCapabilities: forbiddenCap,
  });
  const invalid = await loadStudioStatus({
    fetchHealth: async () => ({ data: { status: "degraded" } }),
    fetchCapabilities: forbiddenCap,
  });
  const unsupported = await loadStudioStatus({
    fetchHealth: async () => ({
      data: { status: "ok", version: "1.0.0", database: "ok", mode: "maintenance" },
    }),
    fetchCapabilities: forbiddenCap,
  });
  const timedOut = await loadStudioStatus({
    timeoutMs: 15,
    fetchHealth: (sig) =>
      new Promise((_resolve, reject) => {
        sig.addEventListener("abort", () => reject(sig.reason), { once: true });
      }),
    fetchCapabilities: forbiddenCap,
  });

  assert.equal(capCalls, 0);
  for (const snap of [offline, invalid, unsupported, timedOut]) {
    assert.equal(snap.status, "offline");
    assert.equal(canRunStudioProcessing(snap), false);
    assert.equal(canRequestStudioEstimate(snap, { hasVideo: true }), false);
    const vm = buildStudioStatusViewModel(snap);
    assert.equal(vm.state, "offline");
    assert.equal(vm.canRunProcessing, false);
    assert.equal(vm.canGenerateEngine, false);
    assert.equal(vm.showRecheck, true);
  }
  assert.match(unsupported.error, /unsupported mode/i);
  assert.match(timedOut.error, /timed out/i);

  // Recovery to valid full backend enables supported actions only (AI still off -> canGenerateEngine false)
  const recovered = await loadStudioStatus({
    fetchHealth: async () => ({ data: FULL_LOCAL_HEALTH }),
    fetchCapabilities: forbiddenCap,
  });
  assert.equal(capCalls, 1);
  assert.equal(recovered.status, "full");
  assert.equal(canRunStudioProcessing(recovered), true);
  assert.equal(canRequestStudioEstimate(recovered, { hasVideo: true }), true);
  assert.equal(buildStudioStatusViewModel(recovered).canGenerateEngine, false);
});

test("Synthetic pending draft survives limited/offline mode and initiates at most one recovery per operation on reconnect", async () => {
  const tracker = createPendingRecoveryTracker();
  const slimSnap = await loadStudioStatus({
    fetchHealth: async () => ({ data: SLIM_HEALTH }),
    fetchCapabilities: async () => {
      throw new Error("forbidden");
    },
  });
  const offlineSnap = await loadStudioStatus({
    fetchHealth: async () => {
      throw new Error("Offline");
    },
    fetchCapabilities: async () => ({ data: FULL_CAPABILITIES }),
  });
  const fullSnap = await loadStudioStatus({
    fetchHealth: async () => ({ data: FULL_LOCAL_HEALTH }),
    fetchCapabilities: async () => ({ data: FULL_CAPABILITIES }),
  });

  const pendingDraft = {
    id: "draft-synth-1",
    pendingDetection: "det-job-101",
    pendingScan: null,
    pendingGeneration: null,
    submittingProject: "proj-sub-202",
  };

  // While checking, in slim mode, or offline: zero recoveries claimed and pending IDs stay intact
  assert.deepEqual(tracker.claim(null, pendingDraft, { checking: true }), []);
  assert.deepEqual(tracker.claim(slimSnap, pendingDraft, { checking: false }), []);
  assert.deepEqual(tracker.claim(offlineSnap, pendingDraft, { checking: false }), []);
  assert.equal(pendingDraft.pendingDetection, "det-job-101");
  assert.equal(pendingDraft.submittingProject, "proj-sub-202");

  // First compatible full-backend connection claims each pending recovery exactly once
  const firstClaim = tracker.claim(fullSnap, pendingDraft, { checking: false });
  assert.equal(firstClaim.length, 2);
  assert.equal(firstClaim[0].kind, "detection");
  assert.equal(firstClaim[0].resumeId, "det-job-101");
  assert.equal(firstClaim[1].kind, "submission");
  assert.equal(firstClaim[1].projectId, "proj-sub-202");

  // Subsequent rerenders, brief offline blip, and reconnects must NOT duplicate recovery
  assert.deepEqual(tracker.claim(fullSnap, pendingDraft, { checking: false }), []);
  assert.deepEqual(tracker.claim(offlineSnap, pendingDraft, { checking: false }), []);
  assert.deepEqual(tracker.claim(fullSnap, pendingDraft, { checking: false }), []);

  // Pending scan checkpoint (both non-empty and empty `[]` array) defers until full backend
  // and claims once without replaying POST
  const scanDraft = {
    id: "draft-synth-2",
    pendingDetection: null,
    pendingScan: ["old-det-1"],
    pendingGeneration: "gen-job-303",
    submittingProject: null,
  };
  assert.deepEqual(tracker.claim(slimSnap, scanDraft, { checking: false }), []);
  const scanClaim = tracker.claim(fullSnap, scanDraft, { checking: false });
  assert.equal(scanClaim.length, 2);
  assert.equal(scanClaim[0].kind, "scan");
  assert.equal(scanClaim[0].resumeId, null);
  assert.equal(scanClaim[1].kind, "generation");
  assert.equal(scanClaim[1].resumeId, "gen-job-303");
  assert.deepEqual(tracker.claim(fullSnap, scanDraft, { checking: false }), []);

  // Empty `pendingScan: []` array + ambiguous prior `submittingProject` + switching drafts
  const emptyScanDraft = {
    id: "draft-synth-3",
    pendingDetection: null,
    pendingScan: [],
    pendingGeneration: null,
    submittingProject: "proj-ambig-404",
  };
  let uploadPosts = 0;
  let processPosts = 0;
  let recoveryLookups = 0;
  const runRecoveryActions = (actions) => {
    for (const act of actions) {
      recoveryLookups += 1;
      // Recovery only performs lookup/resume; never replays upload or creation POSTs
      if (act.kind === "upload" || act.kind === "create") {
        uploadPosts += 1;
        processPosts += 1;
      }
    }
  };

  assert.deepEqual(
    tracker.claim(slimSnap, emptyScanDraft, { checking: false }),
    [],
  );
  assert.deepEqual(
    tracker.claim(offlineSnap, emptyScanDraft, { checking: false }),
    [],
  );
  const emptyScanClaim = tracker.claim(fullSnap, emptyScanDraft, {
    checking: false,
  });
  assert.equal(emptyScanClaim.length, 2);
  assert.equal(emptyScanClaim[0].kind, "scan");
  assert.equal(emptyScanClaim[0].resumeId, null);
  assert.equal(emptyScanClaim[1].kind, "submission");
  assert.equal(emptyScanClaim[1].projectId, "proj-ambig-404");
  runRecoveryActions(emptyScanClaim);
  assert.equal(recoveryLookups, 2);
  assert.equal(uploadPosts, 0);
  assert.equal(processPosts, 0);

  // Ambiguous submission remains set across reconnect and switching drafts back & forth:
  // switching to draft-synth-1 and back to draft-synth-3 must NOT re-trigger either recovery
  assert.deepEqual(
    tracker.claim(fullSnap, pendingDraft, { checking: false }),
    [],
  );
  assert.deepEqual(
    tracker.claim(fullSnap, emptyScanDraft, { checking: false }),
    [],
  );
  assert.deepEqual(
    tracker.claim(offlineSnap, emptyScanDraft, { checking: false }),
    [],
  );
  assert.deepEqual(
    tracker.claim(fullSnap, emptyScanDraft, { checking: false }),
    [],
  );
  assert.equal(recoveryLookups, 2);
  assert.equal(uploadPosts, 0);
  assert.equal(processPosts, 0);
});

test("Active fresh submission and scan never trigger competing recovery, preserve controller identity, and abort cleanly on unmount", async () => {
  const fullSnap = await loadStudioStatus({
    fetchHealth: async () => ({
      data: { ...FULL_LOCAL_HEALTH, replacement_available: true, ai_available: true },
    }),
    fetchCapabilities: async () => ({
      data: { ...FULL_CAPABILITIES, replacement_available: true },
    }),
  });

  async function runActiveSubmissionFlow({ unmountWhilePending = false } = {}) {
    const tracker = createPendingRecoveryTracker();
    let mounted = true;
    let submitting = false;
    let recovering = false;
    let genAbort = null;
    let draft = {
      id: "draft-active-1",
      pendingDetection: null,
      pendingScan: null,
      pendingGeneration: null,
      submittingProject: null,
    };
    let genState = { busy: false, error: "", jobId: null };
    let workspaceCalls = 0;
    let submitCalls = 0;
    const monitoredJobs = [];
    const submitDeferred = deferred();

    const triggerRecovery = () =>
      dispatchPendingRecovery({
        tracker,
        snapshot: fullSnap,
        draft,
        checking: false,
        activeDetection: false,
        activeGeneration: Boolean(
          submitting || recovering || genAbort || genState.busy,
        ),
        onAnalyze: () => {
          throw new Error("Unexpected detection recovery");
        },
        onGenerate: (jobId) => {
          monitoredJobs.push("duplicate-recovery:" + jobId);
        },
        onRecoverSubmission: () =>
          runStudioSubmissionRecovery({
            projectId: draft.submittingProject,
            draftId: draft.id,
            getLiveState: () => ({
              snapshot: fullSnap,
              checking: false,
              mounted,
              draftId: draft.id,
              submitting,
              recovering,
              genBusy: genState.busy,
            }),
            setRecovering: (v) => {
              recovering = v;
            },
            setAbortController: (c) => {
              genAbort = c;
            },
            getAbortController: () => genAbort,
            fetchWorkspace: async () => {
              workspaceCalls += 1;
              return { data: { jobs: [] } };
            },
            onStart: () => {
              genState = { ...genState, busy: true, error: "" };
            },
            onResumeJob: async (jobId) => {
              monitoredJobs.push("resumed:" + jobId);
            },
            onUnconfirmed: () => {
              genState = {
                ...genState,
                busy: false,
                error: "Submission unconfirmed. Check Processing and reconnect.",
              };
            },
          }),
      });

    // 1. Fresh generation starts, claims genAbort, persists submittingProject checkpoint
    submitting = true;
    const submitCtrl = new AbortController();
    genAbort = submitCtrl;
    genState = { busy: true, error: "", jobId: null };
    draft = { ...draft, submittingProject: "proj-active-99" };

    // Hold single job-creation request open with submitCtrl.signal
    submitCalls += 1;
    const submitPromise = submitDeferred.promise;

    // 2. Render with updated draft, status refresh, and manual recovery click during active submission
    triggerRecovery();
    triggerRecovery();
    const manualDuringActive = await runStudioSubmissionRecovery({
      projectId: draft.submittingProject,
      draftId: draft.id,
      getLiveState: () => ({
        snapshot: fullSnap,
        checking: false,
        mounted,
        draftId: draft.id,
        submitting,
        recovering,
        genBusy: genState.busy,
      }),
      setRecovering: (v) => {
        recovering = v;
      },
      setAbortController: (c) => {
        genAbort = c;
      },
      getAbortController: () => genAbort,
      fetchWorkspace: async () => {
        workspaceCalls += 1;
        return { data: { jobs: [] } };
      },
      onResumeJob: async () => {},
      onUnconfirmed: () => {
        genState = { ...genState, busy: false, error: "Spurious" };
      },
    });
    assert.equal(manualDuringActive.status, "active_operation");

    const duringPending = {
      workspaceCalls,
      submitCalls,
      busy: genState.busy,
      error: genState.error,
      controllerPreserved: genAbort === submitCtrl,
      claimNotConsumed: !tracker.hasClaimed(
        "submission:draft-active-1:proj-active-99",
      ),
    };

    if (unmountWhilePending) {
      mounted = false;
      genAbort?.abort();
      submitDeferred.resolve({
        id: "job-late-88",
        project_id: "proj-active-99",
        state: "queued",
      });
      await submitPromise;
      // Late completion ignored after unmount
      if (!submitCtrl.signal.aborted && mounted) {
        monitoredJobs.push("job-late-88");
      }
      return {
        ...duringPending,
        originalSignalAborted: submitCtrl.signal.aborted,
        monitoredJobs,
      };
    }

    // 3. Legitimate completion enters monitoring for exactly one job; pendingGeneration write must not duplicate
    submitDeferred.resolve({
      id: "job-active-77",
      project_id: "proj-active-99",
      state: "queued",
    });
    const created = await submitPromise;
    if (!submitCtrl.signal.aborted && mounted) {
      draft = {
        ...draft,
        submittingProject: null,
        pendingGeneration: created.id,
      };
      genState = { ...genState, jobId: created.id };
      monitoredJobs.push(created.id);
    }
    triggerRecovery();
    assert.equal(
      tracker.hasClaimed("generation:draft-active-1:job-active-77"),
      false,
    );

    submitting = false;
    if (genAbort === submitCtrl) genAbort = null;
    return { ...duringPending, monitoredJobs };
  }

  const successRun = await runActiveSubmissionFlow({
    unmountWhilePending: false,
  });
  assert.equal(successRun.workspaceCalls, 0);
  assert.equal(successRun.submitCalls, 1);
  assert.equal(successRun.busy, true);
  assert.equal(successRun.error, "");
  assert.equal(successRun.controllerPreserved, true);
  assert.equal(successRun.claimNotConsumed, true);
  assert.deepEqual(successRun.monitoredJobs, ["job-active-77"]);

  const unmountRun = await runActiveSubmissionFlow({
    unmountWhilePending: true,
  });
  assert.equal(unmountRun.workspaceCalls, 0);
  assert.equal(unmountRun.controllerPreserved, true);
  assert.equal(unmountRun.originalSignalAborted, true);
  assert.deepEqual(unmountRun.monitoredJobs, []);

  // Fresh active scan & detection also skip competing recovery without consuming claims
  const detTracker = createPendingRecoveryTracker();
  let analyzeDispatches = 0;
  const activeScanDraft = {
    id: "draft-scan-active",
    pendingDetection: null,
    pendingScan: [],
    pendingGeneration: null,
    submittingProject: null,
  };
  dispatchPendingRecovery({
    tracker: detTracker,
    snapshot: fullSnap,
    draft: activeScanDraft,
    checking: false,
    activeDetection: true,
    activeGeneration: false,
    onAnalyze: () => {
      analyzeDispatches += 1;
    },
  });
  assert.equal(analyzeDispatches, 0);
  assert.equal(detTracker.hasClaimed("scan:draft-scan-active:[]"), false);
});

test("Reopened ambiguous, missing, and unique submissions defer until compatible and resume only a unique match", async () => {
  const slimSnap = await loadStudioStatus({
    fetchHealth: async () => ({ data: SLIM_HEALTH }),
    fetchCapabilities: async () => {
      throw new Error("forbidden");
    },
  });
  const fullSnap = await loadStudioStatus({
    fetchHealth: async () => ({
      data: { ...FULL_LOCAL_HEALTH, replacement_available: true, ai_available: true },
    }),
    fetchCapabilities: async () => ({
      data: { ...FULL_CAPABILITIES, replacement_available: true },
    }),
  });

  const tracker = createPendingRecoveryTracker();
  let workspaceJobs = [];
  let workspaceCalls = 0;
  let createPostCalls = 0;
  const resumedJobs = [];
  let recovering = false;
  let genAbort = null;
  let genState = { busy: false, error: "" };
  const reopenedDraft = {
    id: "draft-reopen-1",
    pendingDetection: null,
    pendingScan: null,
    pendingGeneration: null,
    submittingProject: "proj-reopen-55",
  };

  const recoverOnce = () =>
    runStudioSubmissionRecovery({
      projectId: reopenedDraft.submittingProject,
      draftId: reopenedDraft.id,
      getLiveState: () => ({
        snapshot: fullSnap,
        checking: false,
        mounted: true,
        draftId: reopenedDraft.id,
        submitting: false,
        recovering,
        genBusy: genState.busy,
      }),
      setRecovering: (v) => {
        recovering = v;
      },
      setAbortController: (c) => {
        genAbort = c;
      },
      getAbortController: () => genAbort,
      fetchWorkspace: async () => {
        workspaceCalls += 1;
        return { data: { jobs: workspaceJobs } };
      },
      onStart: () => {
        genState = { busy: true, error: "" };
      },
      onResumeJob: async (jobId) => {
        resumedJobs.push(jobId);
      },
      onUnconfirmed: () => {
        genState = {
          busy: false,
          error: "Submission unconfirmed. Check Processing and reconnect.",
        };
      },
    });

  // 1. Slim mode defers without /workspace lookup or claim consumption
  assert.deepEqual(
    dispatchPendingRecovery({
      tracker,
      snapshot: slimSnap,
      draft: reopenedDraft,
      checking: false,
      onRecoverSubmission: recoverOnce,
    }),
    [],
  );
  assert.equal(workspaceCalls, 0);

  // 2. Valid full backend with 0 matching jobs performs 1 lookup, preserves checkpoint, never resubmits
  const pendingPromises = [];
  dispatchPendingRecovery({
    tracker,
    snapshot: fullSnap,
    draft: reopenedDraft,
    checking: false,
    onRecoverSubmission: () => {
      pendingPromises.push(recoverOnce());
    },
  });
  const missingResult = (await Promise.all(pendingPromises))[0];
  assert.equal(missingResult.status, "missing");
  assert.equal(workspaceCalls, 1);
  assert.equal(createPostCalls, 0);
  assert.equal(genState.busy, false);
  assert.match(genState.error, /Submission unconfirmed/);
  assert.equal(reopenedDraft.submittingProject, "proj-reopen-55");
  assert.equal(genAbort, null);

  // Rerender / reconnect does NOT automatically repeat the already-claimed lookup
  assert.deepEqual(
    dispatchPendingRecovery({
      tracker,
      snapshot: fullSnap,
      draft: reopenedDraft,
      checking: false,
      onRecoverSubmission: recoverOnce,
    }),
    [],
  );
  assert.equal(workspaceCalls, 1);

  // 3. Manual retry with 2 ambiguous matches preserves checkpoint and refuses to resume
  workspaceJobs = [
    { kind: "jobs", id: "job-dup-1", project_id: "proj-reopen-55" },
    { kind: "jobs", id: "job-dup-2", project_id: "proj-reopen-55" },
  ];
  const ambigResult = await recoverOnce();
  assert.equal(ambigResult.status, "ambiguous");
  assert.equal(ambigResult.matchCount, 2);
  assert.equal(resumedJobs.length, 0);
  assert.equal(reopenedDraft.submittingProject, "proj-reopen-55");

  // 4. Manual retry with 1 unique match resumes that exact job cleanly
  workspaceJobs = [
    { kind: "jobs", id: "job-unique-7", project_id: "proj-reopen-55" },
  ];
  const resumedResult = await recoverOnce();
  assert.equal(resumedResult.status, "resumed");
  assert.equal(resumedResult.jobId, "job-unique-7");
  assert.deepEqual(resumedJobs, ["job-unique-7"]);
  assert.equal(createPostCalls, 0);
});

test("Late recovery completion is ignored after unmount or draft switch while switched draft remains independently eligible", async () => {
  const fullSnap = await loadStudioStatus({
    fetchHealth: async () => ({
      data: { ...FULL_LOCAL_HEALTH, replacement_available: true, ai_available: true },
    }),
    fetchCapabilities: async () => ({
      data: { ...FULL_CAPABILITIES, replacement_available: true },
    }),
  });

  // Case A: Draft switch while /workspace lookup is in-flight
  const wsDeferred = deferred();
  let currentDraftId = "draft-A";
  let mounted = true;
  let recovering = false;
  let genAbort = null;
  const resumed = [];
  let unconfirmedCalls = 0;

  const recoveryPromise = runStudioSubmissionRecovery({
    projectId: "proj-A",
    draftId: "draft-A",
    getLiveState: () => ({
      snapshot: fullSnap,
      checking: false,
      mounted,
      draftId: currentDraftId,
      submitting: false,
      recovering,
      genBusy: false,
    }),
    setRecovering: (v) => {
      recovering = v;
    },
    setAbortController: (c) => {
      genAbort = c;
    },
    getAbortController: () => genAbort,
    fetchWorkspace: () => wsDeferred.promise,
    onResumeJob: async (id) => {
      resumed.push(id);
    },
    onUnconfirmed: () => {
      unconfirmedCalls += 1;
    },
  });

  // User switches to draft-B before draft-A's lookup resolves
  currentDraftId = "draft-B";
  wsDeferred.resolve({
    data: { jobs: [{ kind: "jobs", id: "job-A-late", project_id: "proj-A" }] },
  });
  const switchRes = await recoveryPromise;
  assert.equal(switchRes.status, "aborted");
  assert.deepEqual(resumed, []);
  assert.equal(unconfirmedCalls, 0);
  assert.equal(recovering, false);
  assert.equal(genAbort, null);

  // Draft-B is independently eligible to recover its own pending job
  const tracker = createPendingRecoveryTracker();
  const draftB = {
    id: "draft-B",
    pendingDetection: null,
    pendingScan: null,
    pendingGeneration: "job-B-9",
    submittingProject: null,
  };
  const bActions = tracker.claim(fullSnap, draftB, { checking: false });
  assert.equal(bActions.length, 1);
  assert.equal(bActions[0].kind, "generation");
  assert.equal(bActions[0].resumeId, "job-B-9");

  // Case B: Unmount aborts in-flight recovery and ignores late rejection/resolution
  const unmountDeferred = deferred();
  mounted = true;
  currentDraftId = "draft-C";
  const unmountPromise = runStudioSubmissionRecovery({
    projectId: "proj-C",
    draftId: "draft-C",
    getLiveState: () => ({
      snapshot: fullSnap,
      checking: false,
      mounted,
      draftId: currentDraftId,
      submitting: false,
      recovering,
      genBusy: false,
    }),
    setRecovering: (v) => {
      recovering = v;
    },
    setAbortController: (c) => {
      genAbort = c;
    },
    getAbortController: () => genAbort,
    fetchWorkspace: () => unmountDeferred.promise,
    onResumeJob: async (id) => {
      resumed.push(id);
    },
    onUnconfirmed: () => {
      unconfirmedCalls += 1;
    },
  });
  const activeCtrl = genAbort;
  assert.ok(activeCtrl instanceof AbortController);
  mounted = false;
  activeCtrl.abort();
  unmountDeferred.resolve({
    data: { jobs: [{ kind: "jobs", id: "job-C-late", project_id: "proj-C" }] },
  });
  const unmountRes = await unmountPromise;
  assert.equal(unmountRes.status, "aborted");
  assert.equal(activeCtrl.signal.aborted, true);
  assert.deepEqual(resumed, []);
  assert.equal(unconfirmedCalls, 0);
});
