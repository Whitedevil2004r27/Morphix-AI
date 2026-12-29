import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

import {
  ALLOWED_API_HEALTH_PATH,
  assertRequestContract,
  createNetworkAudit,
  evaluateLinkCenterHitTarget,
  evaluateUsabilitySnapshot,
  isBenignNavigationMediaAbort,
  parseCliArgs,
  redactText,
  sanitizeUrlForLog,
  validatePublicCaFile,
} from "./studio_browser_verify.mjs";

const RUNNER_PATH = fileURLToPath(new URL("./studio_browser_verify.mjs", import.meta.url));
const ORIGIN = "https://frontend:8443";
const VALID_HEALTH = {
  status: "ok",
  version: "1.0.0",
  mode: "control_plane",
  deployment_profile: "public",
  database: "ok",
  ai_available: false,
  public_release_eligible: false,
  abuse_reporting: true,
};

function buildCleanAudit() {
  const audit = createNetworkAudit({ expectedOrigin: ORIGIN });
  audit.recordRequest({ method: "GET", url: `${ORIGIN}/`, resourceType: "document" });
  audit.recordResponse({
    method: "GET",
    url: `${ORIGIN}/`,
    status: 200,
    contentType: "text/html; charset=utf-8",
    resourceType: "document",
  });
  audit.recordRequest({
    method: "GET",
    url: `${ORIGIN}/assets/index-abc.js`,
    resourceType: "script",
  });
  audit.recordResponse({
    method: "GET",
    url: `${ORIGIN}/assets/index-abc.js`,
    status: 200,
    contentType: "application/javascript",
    resourceType: "script",
  });
  audit.recordRequest({
    method: "GET",
    url: `${ORIGIN}${ALLOWED_API_HEALTH_PATH}`,
    resourceType: "fetch",
  });
  audit.recordResponse({
    method: "GET",
    url: `${ORIGIN}${ALLOWED_API_HEALTH_PATH}`,
    status: 200,
    contentType: "application/json",
    resourceType: "fetch",
    healthJson: VALID_HEALTH,
  });
  audit.recordRequest({ method: "GET", url: `${ORIGIN}/original.mp4`, resourceType: "fetch" });
  audit.recordResponse({
    method: "GET",
    url: `${ORIGIN}/original.mp4`,
    status: 200,
    contentType: "video/mp4",
    resourceType: "fetch",
  });
  audit.recordRequest({ method: "GET", url: `${ORIGIN}/result.webp`, resourceType: "fetch" });
  audit.recordResponse({
    method: "GET",
    url: `${ORIGIN}/result.webp`,
    status: 200,
    contentType: "image/webp",
    resourceType: "fetch",
  });
  return audit;
}

test("CA file validation rejects missing files, non-PEM data, embedded private keys, and sibling .key files", () => {
  assert.throws(() => validatePublicCaFile(""), /Missing --ca-cert/);
  assert.throws(() => validatePublicCaFile("/nonexistent/ca.crt"), /does not exist/);

  const td = fs.mkdtempSync(path.join(os.tmpdir(), "morphix-ca-unit-"));
  try {
    const goodCa = path.join(td, "ca.crt");
    fs.writeFileSync(goodCa, "-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n");
    assert.equal(validatePublicCaFile(goodCa), path.resolve(goodCa));

    const badPem = path.join(td, "bad.crt");
    fs.writeFileSync(badPem, "not a cert");
    assert.throws(() => validatePublicCaFile(badPem), /does not contain a PEM certificate/);

    const leakedInline = path.join(td, "inline-key.crt");
    fs.writeFileSync(
      leakedInline,
      "-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n-----BEGIN PRIVATE KEY-----\nKEY\n",
    );
    assert.throws(() => validatePublicCaFile(leakedInline), /private key material/i);

    const siblingKey = path.join(td, "staging.key");
    fs.writeFileSync(siblingKey, "dummy");
    assert.throws(() => validatePublicCaFile(goodCa), /Private key file detected/i);
  } finally {
    fs.rmSync(td, { recursive: true, force: true });
  }
});

test("Request contract passes for clean control-plane synthetic flow and strips query strings from route table", () => {
  const audit = buildCleanAudit();
  // Benign video range abort during navigation must not fail the contract
  audit.recordFailed({
    method: "GET",
    url: `${ORIGIN}/original.mp4?token=secret123`,
    failureText: "net::ERR_ABORTED",
    resourceType: "media",
  });
  const snap = audit.snapshot();
  const res = assertRequestContract(snap, {
    minHealthCount: 1,
    maxHealthCount: 10,
    requireSyntheticMedia: true,
  });
  assert.equal(res.ok, true, `Unexpected violations: ${res.violations.join("; ")}`);
  const serializedTable = JSON.stringify(snap.routeTable);
  assert.equal(serializedTable.includes("secret123"), false);
  assert.equal(isBenignNavigationMediaAbort(snap.events[snap.events.length - 1]), true);
});

test("Request contract fails on forbidden API routes (even cancelled), HTTP 503, API writes, excessive polling, external origins, and HTML asset fallback", () => {
  for (const forbiddenPath of [
    "/api/v1/system/capabilities",
    "/api/v1/system/estimate",
    "/api/v1/workspace",
    "/api/v1/projects",
    "/api/v1/media",
    "/api/v1/detections",
    "/api/v1/jobs",
    "/api/v1/exports",
    "/api/v1/session",
  ]) {
    const audit = buildCleanAudit();
    audit.recordRequest({ method: "GET", url: `${ORIGIN}${forbiddenPath}`, resourceType: "fetch" });
    audit.recordFailed({
      method: "GET",
      url: `${ORIGIN}${forbiddenPath}`,
      failureText: "net::ERR_ABORTED",
      resourceType: "fetch",
    });
    const res = assertRequestContract(audit.snapshot(), { minHealthCount: 1 });
    assert.equal(res.ok, false, `Expected failure for forbidden route ${forbiddenPath}`);
    assert.match(res.violations.join(" "), new RegExp(forbiddenPath.replaceAll("/", "\\/")));
  }

  // HTTP 503 during browser journey is a failure
  const audit503 = buildCleanAudit();
  audit503.recordResponse({
    method: "GET",
    url: `${ORIGIN}/api/v1/jobs`,
    status: 503,
    contentType: "application/json",
    resourceType: "fetch",
  });
  const r503 = assertRequestContract(audit503.snapshot(), { minHealthCount: 1 });
  assert.equal(r503.ok, false);
  assert.match(r503.violations.join(" "), /503/);

  // Unexpected API write (POST) fails
  const auditWrite = buildCleanAudit();
  auditWrite.recordRequest({
    method: "POST",
    url: `${ORIGIN}${ALLOWED_API_HEALTH_PATH}`,
    resourceType: "fetch",
  });
  const rWrite = assertRequestContract(auditWrite.snapshot(), { minHealthCount: 1 });
  assert.equal(rWrite.ok, false);
  assert.match(rWrite.violations.join(" "), /write\/method/i);

  // Repeated polling exceeds maxHealthCount
  const auditPoll = buildCleanAudit();
  for (let i = 0; i < 12; i += 1) {
    auditPoll.recordResponse({
      method: "GET",
      url: `${ORIGIN}${ALLOWED_API_HEALTH_PATH}`,
      status: 200,
      contentType: "application/json",
      healthJson: VALID_HEALTH,
    });
  }
  const rPoll = assertRequestContract(auditPoll.snapshot(), {
    minHealthCount: 1,
    maxHealthCount: 10,
  });
  assert.equal(rPoll.ok, false);
  assert.match(rPoll.violations.join(" "), /Excessive\/repeated polling/i);

  // External origin or insecure HTTP fails
  const auditExt = buildCleanAudit();
  auditExt.recordRequest({
    method: "GET",
    url: "https://external.example.invalid/api/v1/health",
    resourceType: "fetch",
  });
  const rExt = assertRequestContract(auditExt.snapshot(), { minHealthCount: 1 });
  assert.equal(rExt.ok, false);
  assert.match(rExt.violations.join(" "), /External origin/i);

  // HTML fallback for media/JS fails
  const auditHtml = buildCleanAudit();
  auditHtml.recordResponse({
    method: "GET",
    url: `${ORIGIN}/original.mp4`,
    status: 200,
    contentType: "text/html; charset=utf-8",
    resourceType: "fetch",
  });
  const rHtml = assertRequestContract(auditHtml.snapshot(), { minHealthCount: 1 });
  assert.equal(rHtml.ok, false);
  assert.match(rHtml.violations.join(" "), /HTML fallback/i);
});

test("Request contract fails on unexpected JS pageerror or console.error", () => {
  const auditJs = buildCleanAudit();
  auditJs.recordPageError("ReferenceError: brokenStudioState is not defined");
  const rJs = assertRequestContract(auditJs.snapshot(), { minHealthCount: 1 });
  assert.equal(rJs.ok, false);
  assert.match(rJs.violations.join(" "), /Uncaught page error/);

  const auditConsole = buildCleanAudit();
  auditConsole.recordConsoleError("Failed to load chunk");
  const rCon = assertRequestContract(auditConsole.snapshot(), { minHealthCount: 1 });
  assert.equal(rCon.ok, false);
  assert.match(rCon.violations.join(" "), /console error/i);
});

test("Usability evaluator detects unintended horizontal overflow, clipped controls, missing labels, and failed Tab focus", () => {
  const okRes = evaluateUsabilitySnapshot(
    {
      docScrollWidth: 375,
      tabFocused: true,
      controls: [
        { name: "Launch Studio", visible: true, label: "Launch Studio", left: 16, right: 160, width: 144, height: 40 },
      ],
    },
    { viewportWidth: 375, label: "375x812/home" },
  );
  assert.equal(okRes.ok, true);

  const badRes = evaluateUsabilitySnapshot(
    {
      docScrollWidth: 420,
      tabFocused: false,
      controls: [
        { name: "ClippedBtn", visible: true, label: "", left: 300, right: 410, width: 110, height: 32 },
      ],
    },
    { viewportWidth: 375, label: "375x812/studio" },
  );
  assert.equal(badRes.ok, false);
  assert.equal(badRes.issues.length, 4);
});

test("Redaction strips PEM blocks, query strings, cookies, workspace keys, CSRF tokens, and 64-hex secrets", () => {
  const hexSecret = "a".repeat(64);
  const raw = [
    "-----BEGIN PRIVATE KEY-----",
    `GET https://frontend:8443/api/v1/health?secret=xyz morphix_ws=${hexSecret} X-Workspace-Key: ${hexSecret} X-CSRF-Token: tok123`,
  ].join("\n");
  const clean = redactText(raw, ["tok123"]);
  assert.equal(clean.includes("PRIVATE KEY"), false);
  assert.equal(clean.includes("secret=xyz"), false);
  assert.equal(clean.includes(hexSecret), false);
  assert.equal(clean.includes("tok123"), false);
  assert.equal(sanitizeUrlForLog("https://frontend:8443/api/v1/health?foo=bar", ORIGIN).routeKey, "/api/v1/health");
});

test("CLI rejects insecure http:// origin and deliberate missing-CA invocation exits non-zero", () => {
  assert.throws(() => parseCliArgs(["--origin", "http://frontend:8080"]), /must use https:\/\//);

  let exitCode = 0;
  let stderr = "";
  try {
    execFileSync(
      process.execPath,
      [RUNNER_PATH, "--origin", ORIGIN, "--ca-cert", "/nonexistent/missing-ca.crt", "--run-id", "neg-test"],
      { encoding: "utf8", stdio: "pipe", timeout: 10000 },
    );
  } catch (err) {
    exitCode = err.status || 1;
    stderr = String(err.stderr || "");
  }
  assert.notEqual(exitCode, 0);
  assert.match(stderr, /does not exist/i);
});

test("Mobile link center hit-target check accepts link/descendant and rejects intercepting Studio controls", () => {
  const ok = evaluateLinkCenterHitTarget({
    topMatchesLink: true,
    topSummary: "a",
    expectedHref: "#projects",
  });
  assert.equal(ok.ok, true);
  assert.equal(ok.issue, null);

  const blocked = evaluateLinkCenterHitTarget({
    topMatchesLink: false,
    topSummary: "button[disabled]",
    expectedHref: "#projects",
  });
  assert.equal(blocked.ok, false);
  assert.match(blocked.issue, /#projects/);
  assert.match(blocked.issue, /button\[disabled\]/);
});
