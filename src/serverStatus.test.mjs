import test, { after, before } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";
import {
  buildCopyActionViewModel,
  buildDiagnosticsViewModel,
  buildServerCopiesViewModel,
  canRunAbuseReport,
  canRunServerCopyWrite,
  canRunSessionControl,
  canRunWorkspaceWrite,
  classifyHealth,
  createRequestGuard,
  executeSessionRevocation,
  guardLiveServerCopyAction,
  isValidHealthPayload,
  loadCopyActionStatus,
  loadDiagnosticsSnapshot,
  loadServerCopiesSnapshot,
  requiresIssuedSession,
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
