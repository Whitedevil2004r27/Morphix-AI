/**
 * Packaged HTTPS Browser Verifier for Morphix AI Studio.
 *
 * Runs strictly against the real packaged Nginx frontend (`https://frontend:8443`)
 * backed by dual slim control-plane replicas, PostgreSQL 16 (TLS), and Valkey 8.
 *
 * Security & Trust guarantees:
 * - Zero API mocks, zero IndexedDB/storage injection, zero artificial success states.
 * - Strictly validates hostname & TLS chain using ONLY the mounted public test CA
 *   imported into a disposable per-user NSS database (`HOME=/tmp/morphix-ca-*`).
 * - Proves the same HTTPS origin fails certificate verification WITHOUT that CA.
 * - Never copies private keys, never modifies system/host trust, never disables TLS
 *   checks (`ignoreHTTPSErrors` is NEVER enabled), and enforces `chromiumSandbox: true`.
 * - Disables raw traces, screenshots, and video retention by default.
 * - Redacts credentials, tokens, cookies, query strings, PEM markers, and 64-hex secrets.
 */

import { execFileSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const ALLOWED_API_PREFIX = "/api/v1/";
export const ALLOWED_API_HEALTH_PATH = "/api/v1/health";

export const VIEWPORTS = [
  { name: "desktop", width: 1280, height: 800, mobile: false },
  { name: "mobile", width: 375, height: 812, mobile: true },
];
export const EXPECTED_CASES_PER_VIEWPORT = 7;
export const EXPECTED_TOTAL_CASES = VIEWPORTS.length * EXPECTED_CASES_PER_VIEWPORT + 1;

export function evaluateLinkCenterHitTarget({ topMatchesLink, topSummary, expectedHref }) {
  if (topMatchesLink === true) {
    return { ok: true, issue: null };
  }
  const actual = redactText(topSummary || "none").slice(0, 120);
  return {
    ok: false,
    issue: `Link center hit target mismatch for ${expectedHref}: top element was ${actual} instead of the link or a descendant`,
  };
}

export function redactText(raw, extraSecrets = []) {
  if (raw == null) return "";
  let text = String(raw);
  text = text
    .split(/\r?\n/)
    .map((line) => {
      if (line.includes("PRIVATE KEY") || line.includes("CERTIFICATE")) {
        return "[REDACTED_PEM]";
      }
      let out = line;
      out = out.replace(/(https?:\/\/[^/\s?#]+[^\s?#]*)\?[^\s"'<>)]+/gi, "$1?[REDACTED_QUERY]");
      out = out.replace(/(:\s*\/\/[^:/@\s]+:)[^@\s]+(@)/g, "$1[REDACTED]$2");
      out = out.replace(/(morphix_ws=)[^;\s,]+/gi, "$1[REDACTED]");
      out = out.replace(/(x-workspace-key["':=\s]+)[^\s"',;}]+/gi, "$1[REDACTED]");
      out = out.replace(/(x-csrf-token["':=\s]+)[^\s"',;}]+/gi, "$1[REDACTED]");
      out = out.replace(/\b[0-9a-fA-F]{64}\b/g, "[REDACTED_HEX]");
      for (const sec of extraSecrets) {
        if (sec && typeof sec === "string") {
          out = out.split(sec).join("[REDACTED]");
        }
      }
      return out;
    })
    .join("\n");
  return text;
}

export function sanitizeUrlForLog(rawUrl, expectedOrigin) {
  try {
    const parsed = new URL(rawUrl);
    if (parsed.protocol === "blob:" || parsed.protocol === "data:") {
      return {
        scheme: parsed.protocol.replace(":", ""),
        sameOrigin: true,
        origin: parsed.protocol,
        pathname: parsed.protocol === "blob:" ? "blob:[ephemeral]" : "data:[inline]",
        routeKey: parsed.protocol === "blob:" ? "blob:[ephemeral]" : "data:[inline]",
      };
    }
    const sameOrigin = parsed.origin === expectedOrigin;
    return {
      scheme: parsed.protocol.replace(":", ""),
      sameOrigin,
      origin: parsed.origin,
      pathname: parsed.pathname,
      routeKey: sameOrigin ? parsed.pathname : `${parsed.origin}${parsed.pathname}`,
    };
  } catch {
    return {
      scheme: "unknown",
      sameOrigin: false,
      origin: "unknown",
      pathname: "[unparseable]",
      routeKey: "[unparseable]",
    };
  }
}

export function validatePublicCaFile(caCertPath) {
  if (!caCertPath || typeof caCertPath !== "string") {
    throw new Error("Missing --ca-cert path for strict HTTPS verification");
  }
  const resolved = path.resolve(caCertPath);
  if (!fs.existsSync(resolved) || !fs.statSync(resolved).isFile()) {
    throw new Error(`CA certificate file does not exist: ${resolved}`);
  }
  const content = fs.readFileSync(resolved, "utf8");
  if (!content.includes("-----BEGIN CERTIFICATE-----")) {
    throw new Error("CA file does not contain a PEM certificate");
  }
  if (content.includes("PRIVATE KEY")) {
    throw new Error("Refusing CA file that contains private key material");
  }
  const parentDir = path.dirname(resolved);
  for (const entry of fs.readdirSync(parentDir)) {
    if (entry.toLowerCase().endsWith(".key")) {
      throw new Error(`Private key file detected inside mounted CA directory: ${entry}`);
    }
  }
  return resolved;
}

export function isBenignNavigationMediaAbort(entry) {
  // Chromium may emit net::ERR_ABORTED for in-flight non-API media byte-range prefetches
  // when the user navigates between routes or reloads; API, HTML, JS, CSS, and font
  // failures are NEVER treated as benign.
  if (!entry || entry.status !== "FAILED") return false;
  const reason = String(entry.failureText || "");
  if (!reason.includes("ERR_ABORTED")) return false;
  if (!entry.sameOrigin) return false;
  if (entry.pathname.startsWith(ALLOWED_API_PREFIX)) return false;
  return (
    entry.resourceType === "media" ||
    entry.pathname.endsWith(".mp4") ||
    entry.pathname.endsWith(".webm")
  );
}

export function createNetworkAudit({ expectedOrigin }) {
  const events = [];
  const routeCounts = new Map();
  const healthPayloads = [];
  const mediaResponses = [];
  const pageErrors = [];
  const consoleErrors = [];

  function bumpRoute(method, routeKey, statusLabel) {
    const key = `${method}|${routeKey}|${statusLabel}`;
    routeCounts.set(key, (routeCounts.get(key) || 0) + 1);
  }

  return {
    recordRequest({ method, url, resourceType = "other" }) {
      const info = sanitizeUrlForLog(url, expectedOrigin);
      events.push({
        kind: "request",
        method: String(method || "GET").toUpperCase(),
        resourceType,
        ...info,
      });
    },
    recordResponse({ method, url, status, contentType = "", resourceType = "other", healthJson = null }) {
      const m = String(method || "GET").toUpperCase();
      const info = sanitizeUrlForLog(url, expectedOrigin);
      const statusNum = Number(status);
      bumpRoute(m, info.routeKey, String(statusNum));
      events.push({
        kind: "response",
        method: m,
        status: statusNum,
        contentType: String(contentType || "").toLowerCase(),
        resourceType,
        ...info,
      });
      if (info.sameOrigin && info.pathname === ALLOWED_API_HEALTH_PATH && m === "GET") {
        healthPayloads.push({
          status: statusNum,
          contentType: String(contentType || "").toLowerCase(),
          body: healthJson,
        });
      }
      if (
        info.sameOrigin &&
        (info.pathname === "/original.mp4" || info.pathname === "/result.webp")
      ) {
        mediaResponses.push({
          pathname: info.pathname,
          status: statusNum,
          contentType: String(contentType || "").toLowerCase(),
        });
      }
    },
    recordFailed({ method, url, failureText = "", resourceType = "other" }) {
      const m = String(method || "GET").toUpperCase();
      const info = sanitizeUrlForLog(url, expectedOrigin);
      const label = `FAILED:${String(failureText || "unknown").slice(0, 64)}`;
      bumpRoute(m, info.routeKey, label);
      events.push({
        kind: "failed",
        method: m,
        status: "FAILED",
        failureText: String(failureText || "unknown"),
        resourceType,
        ...info,
      });
    },
    recordPageError(message) {
      pageErrors.push(redactText(message));
    },
    recordConsoleError(message) {
      consoleErrors.push(redactText(message));
    },
    getHealthCount() {
      return healthPayloads.length;
    },
    getRouteTable() {
      return Array.from(routeCounts.entries())
        .map(([k, count]) => {
          const [method, pathOrOrigin, status] = k.split("|");
          return { method, path: pathOrOrigin, status, count };
        })
        .sort((a, b) => a.path.localeCompare(b.path) || a.method.localeCompare(b.method));
    },
    snapshot() {
      return {
        expectedOrigin,
        events: [...events],
        routeTable: this.getRouteTable(),
        healthPayloads: [...healthPayloads],
        mediaResponses: [...mediaResponses],
        pageErrors: [...pageErrors],
        consoleErrors: [...consoleErrors],
      };
    },
  };
}

export function assertRequestContract(
  auditSnapshot,
  { minHealthCount = 1, maxHealthCount = 25, requireSyntheticMedia = false } = {},
) {
  const violations = [];
  const { expectedOrigin, events, healthPayloads, mediaResponses, pageErrors, consoleErrors } =
    auditSnapshot;

  // 1. Zero uncaught page errors or console errors
  if (pageErrors.length > 0) {
    violations.push(`Uncaught page error(s): ${pageErrors.slice(0, 3).join(" | ")}`);
  }
  if (consoleErrors.length > 0) {
    violations.push(`Browser console error(s): ${consoleErrors.slice(0, 3).join(" | ")}`);
  }

  // 2. Inspect every recorded network event (including cancelled/failed)
  let apiRequestCount = 0;
  for (const ev of events) {
    if (ev.scheme === "http") {
      violations.push(`Insecure HTTP request detected: ${ev.method} ${ev.routeKey}`);
    }
    if (!ev.sameOrigin && ev.scheme !== "blob" && ev.scheme !== "data") {
      violations.push(`External origin request detected: ${ev.method} ${ev.routeKey}`);
    }

    if (ev.sameOrigin && ev.pathname.startsWith(ALLOWED_API_PREFIX)) {
      if (ev.kind === "request") apiRequestCount += 1;
      if (ev.pathname !== ALLOWED_API_HEALTH_PATH) {
        violations.push(
          `Forbidden API route (${ev.kind}): ${ev.method} ${ev.pathname}` +
            (ev.status ? ` [status=${ev.status}]` : ""),
        );
      }
      if (ev.method !== "GET") {
        violations.push(`Unexpected API write/method: ${ev.method} ${ev.pathname}`);
      }
      if (ev.kind === "response" && ev.status === 503) {
        violations.push(`Unexpected HTTP 503 during browser journey: ${ev.method} ${ev.pathname}`);
      }
      if (ev.kind === "response" && ev.status !== 200) {
        violations.push(
          `Unexpected non-200 API response: ${ev.method} ${ev.pathname} -> ${ev.status}`,
        );
      }
      if (ev.kind === "failed") {
        violations.push(
          `Failed API request: ${ev.method} ${ev.pathname} (${ev.failureText || "unknown"})`,
        );
      }
    } else if (ev.kind === "response") {
      if (ev.status >= 400) {
        violations.push(`Failed app/asset response: ${ev.method} ${ev.routeKey} -> ${ev.status}`);
      }
      // Reject HTML fallback disguised as JS/CSS/media/image/font
      if (
        ev.sameOrigin &&
        /\.(js|mjs|css|woff2|svg|webp|png|mp4)$/i.test(ev.pathname) &&
        ev.contentType.includes("text/html")
      ) {
        violations.push(`HTML fallback returned for static asset: ${ev.pathname}`);
      }
    } else if (ev.kind === "failed" && !isBenignNavigationMediaAbort(ev)) {
      violations.push(
        `Failed network request: ${ev.method} ${ev.routeKey} (${ev.failureText || "unknown"})`,
      );
    }
  }

  // 3. Health response count and schema validation
  if (healthPayloads.length < minHealthCount) {
    violations.push(
      `Expected at least ${minHealthCount} browser GET ${ALLOWED_API_HEALTH_PATH} response(s), observed ${healthPayloads.length}`,
    );
  }
  if (healthPayloads.length > maxHealthCount || apiRequestCount > maxHealthCount + 4) {
    violations.push(
      `Excessive/repeated polling detected on ${ALLOWED_API_HEALTH_PATH}: responses=${healthPayloads.length}, requests=${apiRequestCount} (max=${maxHealthCount})`,
    );
  }
  for (const h of healthPayloads) {
    if (h.status !== 200) {
      violations.push(`Health returned HTTP ${h.status}`);
      continue;
    }
    if (!h.contentType.includes("application/json")) {
      violations.push(`Health returned non-JSON content-type: ${h.contentType}`);
      continue;
    }
    const b = h.body;
    if (!b || typeof b !== "object") {
      violations.push("Health JSON payload missing or non-object");
      continue;
    }
    if (
      b.status !== "ok" ||
      b.mode !== "control_plane" ||
      b.database !== "ok" ||
      b.ai_available !== false ||
      b.public_release_eligible !== false
    ) {
      violations.push(
        `Health payload contract mismatch: status=${b.status} mode=${b.mode} db=${b.database} ai=${b.ai_available} eligible=${b.public_release_eligible}`,
      );
    }
  }

  // 4. Synthetic media verification when requested
  if (requireSyntheticMedia) {
    const mp4 = mediaResponses.filter(
      (m) =>
        m.pathname === "/original.mp4" &&
        (m.status === 200 || m.status === 206) &&
        m.contentType.includes("video/"),
    );
    const webp = mediaResponses.filter(
      (m) =>
        m.pathname === "/result.webp" &&
        m.status === 200 &&
        m.contentType.includes("image/"),
    );
    if (mp4.length === 0) {
      violations.push("Expected /original.mp4 to load as video/* (200/206) without HTML fallback");
    }
    if (webp.length === 0) {
      violations.push("Expected /result.webp to load as image/* (200) without HTML fallback");
    }
  }

  if (expectedOrigin && !expectedOrigin.startsWith("https://")) {
    violations.push(`Expected HTTPS origin, got ${expectedOrigin}`);
  }

  return { ok: violations.length === 0, violations };
}

export function evaluateUsabilitySnapshot(metrics, { viewportWidth, label }) {
  const issues = [];
  if (!metrics || typeof metrics !== "object") {
    return { ok: false, issues: [`${label}: missing usability metrics`] };
  }
  if (metrics.docScrollWidth > viewportWidth + 1) {
    issues.push(
      `${label}: unintended document horizontal overflow (scrollWidth=${metrics.docScrollWidth} > innerWidth=${viewportWidth})`,
    );
  }
  for (const ctrl of metrics.controls || []) {
    if (!ctrl.visible) {
      issues.push(`${label}: control '${ctrl.name}' is not visible`);
      continue;
    }
    if (!ctrl.label || !ctrl.label.trim()) {
      issues.push(`${label}: control '${ctrl.name}' has no visible or accessible label`);
    }
    if (ctrl.width <= 0 || ctrl.height <= 0) {
      issues.push(`${label}: control '${ctrl.name}' has zero dimensions (${ctrl.width}x${ctrl.height})`);
    }
    if (ctrl.left < -1 || ctrl.right > viewportWidth + 1) {
      issues.push(
        `${label}: control '${ctrl.name}' clipped horizontally (left=${ctrl.left}, right=${ctrl.right}, viewport=${viewportWidth})`,
      );
    }
  }
  if (metrics.tabFocused === false) {
    issues.push(`${label}: keyboard Tab did not land on an interactive focusable element`);
  }
  return { ok: issues.length === 0, issues };
}

export function attachAuditListeners(page, audit, expectedOrigin) {
  page.on("request", (req) => {
    audit.recordRequest({
      method: req.method(),
      url: req.url(),
      resourceType: req.resourceType(),
    });
  });
  page.on("response", async (res) => {
    const req = res.request();
    const url = res.url();
    const info = sanitizeUrlForLog(url, expectedOrigin);
    const ct = res.headers()["content-type"] || "";
    let healthJson = null;
    if (
      info.sameOrigin &&
      info.pathname === ALLOWED_API_HEALTH_PATH &&
      req.method().toUpperCase() === "GET"
    ) {
      try {
        healthJson = await res.json();
      } catch {
        healthJson = null;
      }
    }
    audit.recordResponse({
      method: req.method(),
      url,
      status: res.status(),
      contentType: ct,
      resourceType: req.resourceType(),
      healthJson,
    });
  });
  page.on("requestfailed", (req) => {
    audit.recordFailed({
      method: req.method(),
      url: req.url(),
      failureText: req.failure()?.errorText || "unknown",
      resourceType: req.resourceType(),
    });
  });
  page.on("pageerror", (err) => {
    audit.recordPageError(err?.message || String(err));
  });
  page.on("console", (msg) => {
    if (msg.type() === "error") {
      audit.recordConsoleError(msg.text());
    }
  });
}

function initDisposableNssHome(prefix, caCertPath = null) {
  const homeDir = fs.mkdtempSync(path.join(os.tmpdir(), prefix));
  const nssDir = path.join(homeDir, ".pki", "nssdb");
  fs.mkdirSync(nssDir, { recursive: true, mode: 0o700 });
  execFileSync("certutil", ["-d", `sql:${nssDir}`, "-N", "--empty-password"], {
    stdio: "pipe",
    timeout: 15000,
  });
  if (caCertPath) {
    execFileSync(
      "certutil",
      ["-d", `sql:${nssDir}`, "-A", "-t", "C,,", "-n", "Morphix-Test-CA", "-i", caCertPath],
      { stdio: "pipe", timeout: 15000 },
    );
  }
  return homeDir;
}

async function measureUsabilityOnPage(page, { viewportWidth, label, controlChecks, testKeyboardTab = true }) {
  let tabFocused = null;
  if (testKeyboardTab) {
    await page.evaluate(() => {
      if (document.activeElement && document.activeElement !== document.body) {
        document.activeElement.blur();
      }
    });
    await page.keyboard.press("Tab");
    tabFocused = await page.evaluate(() => {
      const el = document.activeElement;
      if (!el || el === document.body || el === document.documentElement) return false;
      const tag = el.tagName.toLowerCase();
      return ["a", "button", "input", "select", "textarea", "summary"].includes(tag) || el.tabIndex >= 0;
    });
  }

  const controls = [];
  for (const chk of controlChecks) {
    const loc = page.locator(chk.selector).first();
    const visible = await loc.isVisible().catch(() => false);
    if (!visible) {
      controls.push({ name: chk.name, visible: false, label: "", left: 0, right: 0, width: 0, height: 0 });
      continue;
    }
    const box = await loc.boundingBox();
    const labelText = await loc.evaluate((el) => {
      return (
        el.getAttribute("aria-label") ||
        el.innerText ||
        el.textContent ||
        el.getAttribute("title") ||
        ""
      ).trim();
    });
    controls.push({
      name: chk.name,
      visible: true,
      label: labelText,
      left: box ? Math.round(box.x) : 0,
      right: box ? Math.round(box.x + box.width) : 0,
      width: box ? Math.round(box.width) : 0,
      height: box ? Math.round(box.height) : 0,
    });
  }

  const docScrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
  const res = evaluateUsabilitySnapshot(
    { docScrollWidth, controls, tabFocused },
    { viewportWidth, label },
  );
  if (!res.ok) {
    throw new Error(res.issues.join("; "));
  }
  return { docScrollWidth, viewportWidth, controlsChecked: controls.length, tabFocused };
}

async function waitForSameOriginHealthResponse(page, origin, timeoutMs = 15000) {
  const res = await page.waitForResponse(
    (r) =>
      r.url() === `${origin}${ALLOWED_API_HEALTH_PATH}` &&
      r.request().method().toUpperCase() === "GET",
    { timeout: timeoutMs },
  );
  const ct = (res.headers()["content-type"] || "").toLowerCase();
  if (res.status() !== 200 || !ct.includes("application/json")) {
    throw new Error(
      `Expected same-origin GET ${ALLOWED_API_HEALTH_PATH} 200 JSON, got ${res.status()} (${ct || "no content-type"})`,
    );
  }
  return res;
}

async function navigateViaUi(page, { mobile, hashTarget }) {
  const expectedHref = `#${hashTarget}`;
  if (mobile) {
    const menuBtn = page.locator('header button.menu[aria-label="Menu"]');
    await menuBtn.waitFor({ state: "visible", timeout: 10000 });
    const expanded = await menuBtn.getAttribute("aria-expanded");
    if (expanded !== "true") {
      await menuBtn.click();
    }
    const navLink = page.locator(`header nav.open a[href="${expectedHref}"]`);
    await navLink.waitFor({ state: "visible", timeout: 10000 });
    const box = await navLink.boundingBox();
    if (!box || box.width <= 0 || box.height <= 0) {
      throw new Error(`Mobile navigation link ${expectedHref} has empty bounding box`);
    }
    const hitCheck = await navLink.evaluate(
      (linkEl, pt) => {
        const stack = document.elementsFromPoint(pt.x, pt.y);
        const top = stack[0] || null;
        const topMatchesLink = Boolean(top && (top === linkEl || linkEl.contains(top)));
        let topSummary = "none";
        if (top) {
          const tag = top.tagName.toLowerCase();
          const cls =
            typeof top.className === "string" && top.className.trim()
              ? "." + top.className.trim().split(/\s+/).slice(0, 3).join(".")
              : "";
          const dis = top.hasAttribute && top.hasAttribute("disabled") ? "[disabled]" : "";
          topSummary = `${tag}${cls}${dis}`;
        }
        return { topMatchesLink, topSummary };
      },
      { x: box.x + box.width / 2, y: box.y + box.height / 2 },
    );
    const hitEval = evaluateLinkCenterHitTarget({ ...hitCheck, expectedHref });
    if (!hitEval.ok) {
      throw new Error(hitEval.issue);
    }
    await navLink.focus();
    await navLink.click();
  } else {
    let link;
    if (hashTarget === "settings") {
      link = page.locator('header a[href="#settings"]').first();
    } else {
      link = page.locator(`header nav a[href="${expectedHref}"]`).first();
    }
    await link.waitFor({ state: "visible", timeout: 10000 });
    await link.focus();
    await link.click();
  }
  await page.waitForFunction(
    (expected) => window.location.hash === `#${expected}`,
    hashTarget,
    { timeout: 10000 },
  );
  if (mobile) {
    await page.waitForFunction(
      () => {
        const btn = document.querySelector('header button.menu[aria-label="Menu"]');
        const openNav = document.querySelector("header nav.open");
        return Boolean(!openNav && (!btn || btn.getAttribute("aria-expanded") !== "true"));
      },
      null,
      { timeout: 10000 },
    );
  }
}

async function runViewportJourney(browser, { origin, viewport, runId }) {
  const caseResults = [];
  const vpTag = `${viewport.width}x${viewport.height}`;
  const draftName = `SynthDraft-${viewport.name}-${runId.slice(0, 12)}-${crypto.randomBytes(3).toString("hex")}`;

  const ctx1 = await browser.newContext({
    viewport: { width: viewport.width, height: viewport.height },
    ignoreHTTPSErrors: false,
  });
  let ctx2 = null;
  const audit1 = createNetworkAudit({ expectedOrigin: origin });
  const audit2 = createNetworkAudit({ expectedOrigin: origin });
  const usabilityNotes = [];

  async function recordCase(name, fn) {
    try {
      const detail = await fn();
      caseResults.push({ viewport: vpTag, name, passed: true, detail });
      console.log(`[PASS] [${vpTag}] ${name}: ${detail}`);
    } catch (err) {
      const msg = redactText(err?.message || String(err), [draftName]);
      caseResults.push({ viewport: vpTag, name, passed: false, detail: msg });
      console.error(`[FAIL] [${vpTag}] ${name}: ${msg}`);
      throw err;
    }
  }

  try {
    const page = await ctx1.newPage();
    page.setDefaultTimeout(20000);
    attachAuditListeners(page, audit1, origin);

    try {
      // Case 1: Home and launch + direct reload of /#studio
    await recordCase("1. Home and launch", async () => {
      const resp = await page.goto(`${origin}/`, { waitUntil: "domcontentloaded" });
      if (!resp || resp.status() !== 200) {
        throw new Error(`Expected HTTPS 200 for /, got ${resp ? resp.status() : "null"}`);
      }
      await page.locator("h1").waitFor({ state: "visible" });
      const h1Text = (await page.locator("h1").innerText()).trim();
      if (!/Change the Face/i.test(h1Text)) {
        throw new Error(`Unexpected Home h1 text: ${h1Text}`);
      }
      const bg = await page.evaluate(() => getComputedStyle(document.documentElement).backgroundColor);
      if (bg !== "rgb(5, 5, 7)") {
        throw new Error(`Stylesheet did not apply expected dark background (got ${bg})`);
      }
      usabilityNotes.push(
        await measureUsabilityOnPage(page, {
          viewportWidth: viewport.width,
          label: `${vpTag}/home`,
          controlChecks: [
            { name: "Launch Studio", selector: "header a.launch" },
            ...(viewport.mobile
              ? [{ name: "Mobile Menu", selector: 'header button.menu[aria-label="Menu"]' }]
              : [{ name: "Nav My Projects", selector: 'header nav a[href="#projects"]' }]),
          ],
        }),
      );

      const launchLink = page.locator("header a.launch");
      const initialHealthPromise = waitForSameOriginHealthResponse(page, origin, 15000);
      await launchLink.focus();
      await launchLink.click();
      await page.waitForFunction(() => window.location.hash === "#studio");
      await initialHealthPromise;
      await page.locator('input[aria-label="Project name"]').waitFor({ state: "visible" });
      await page.locator(".device-pill", { hasText: "Control plane connected" }).waitFor({
        state: "visible",
      });

      // Direct reload of /#studio (register health observer before reload to avoid racing initial check)
      const reloadHealthPromise = waitForSameOriginHealthResponse(page, origin, 15000);
      const reloadResp = await page.reload({ waitUntil: "domcontentloaded" });
      if (!reloadResp || reloadResp.status() !== 200) {
        throw new Error(`Direct reload of /#studio returned ${reloadResp ? reloadResp.status() : "null"}`);
      }
      await page.waitForFunction(() => window.location.hash === "#studio");
      await reloadHealthPromise;
      await page.locator('input[aria-label="Project name"]').waitFor({ state: "visible" });
      await page.locator(".device-pill", { hasText: "Control plane connected" }).waitFor({
        state: "visible",
      });
      return "HTTPS 200 Home rendered with CSS+React; Launch Studio -> #studio (health 200 + connected); direct /#studio reload OK";
    });

    // Case 2: Backend status & Recheck backend
    await recordCase("2. Backend status", async () => {
      const pill = page.locator(".device-pill", { hasText: "Control plane connected" });
      await pill.waitFor({ state: "visible" });
      const pillTitle = (await pill.getAttribute("title")) || "";
      if (!/Control plane connected/i.test(pillTitle) || !/full local backend/i.test(pillTitle)) {
        throw new Error(`Expected control-plane limitation title on badge, got: ${pillTitle}`);
      }
      await page.locator('.inspector-tabs button', { hasText: "Settings" }).click();
      const engineStatus = page.locator(".engine-status");
      await engineStatus.waitFor({ state: "visible" });
      const engineText = (await engineStatus.innerText()).trim();
      if (!/Control plane connected/i.test(engineText) || !/full local backend/i.test(engineText)) {
        throw new Error(`Expected control-plane limitation message in engine status, got: ${engineText}`);
      }
      await page.locator('.inspector-tabs button', { hasText: "Media" }).click();
      const procBtn = page.locator("main.editor .bar button", { hasText: /^Processing$/ });
      await procBtn.waitFor({ state: "visible" });
      if (!(await procBtn.isDisabled())) {
        throw new Error("Processing button must be disabled in control-plane mode");
      }

      const healthBefore = audit1.getHealthCount();
      if (healthBefore < 1) {
        throw new Error(`Expected at least 1 browser /api/v1/health response, got ${healthBefore}`);
      }
      const recheckBtn = page.locator("main.editor .bar button", { hasText: "Recheck backend" });
      await recheckBtn.waitFor({ state: "visible" });
      const [recheckRes] = await Promise.all([
        page.waitForResponse(
          (r) =>
            r.url() === `${origin}${ALLOWED_API_HEALTH_PATH}` &&
            r.request().method() === "GET",
          { timeout: 15000 },
        ),
        recheckBtn.click(),
      ]);
      if (recheckRes.status() !== 200) {
        throw new Error(`Recheck backend /api/v1/health returned ${recheckRes.status()}`);
      }
      const recheckData = await recheckRes.json();
      if (
        recheckData.mode !== "control_plane" ||
        recheckData.database !== "ok" ||
        recheckData.ai_available !== false ||
        recheckData.public_release_eligible !== false
      ) {
        throw new Error("Recheck backend health JSON did not match slim control-plane contract");
      }
      await pill.waitFor({ state: "visible" });
      const healthAfter = audit1.getHealthCount();
      if (healthAfter <= healthBefore) {
        throw new Error(`Recheck backend did not increment health count (${healthBefore} -> ${healthAfter})`);
      }
      return `Control plane connected; Processing disabled; Recheck backend triggered fresh 200 JSON health (${healthBefore}->${healthAfter})`;
    });

    // Case 3: Local sample & Save locally
    await recordCase("3. Local sample", async () => {
      const sampleBtn = page.locator("button.sample", { hasText: "Try synthetic sample" });
      await sampleBtn.waitFor({ state: "visible" });
      await sampleBtn.click();

      // Wait for loaded editor state (no longer .is-empty) and video metadata
      await page.waitForFunction(() => {
        const ed = document.querySelector("main.editor");
        const vid = document.querySelector("main.editor video");
        return Boolean(ed && !ed.classList.contains("is-empty") && vid && vid.src.startsWith("blob:"));
      });
      await page.waitForFunction(() => {
        const vid = document.querySelector("main.editor video");
        return Boolean(vid && vid.readyState >= 1 && Number.isFinite(vid.duration) && vid.duration > 0);
      });
      const readiness = page.locator("#readiness");
      await readiness.waitFor({ state: "visible" });
      const readinessText = (await readiness.innerText()).trim();
      if (!/Control plane connected/i.test(readinessText) || !/full local backend/i.test(readinessText)) {
        throw new Error(`Expected control-plane limitation in #readiness, got: ${readinessText}`);
      }

      // Confirm processing buttons remain disabled in control-plane mode
      if (viewport.mobile) {
        const mediaTab = page.locator('.inspector-tabs button', { hasText: "Media" });
        await mediaTab.click();
      }
      const analyzeBtn = page.locator("button.analyze-btn");
      await analyzeBtn.waitFor({ state: "visible" });
      if (!(await analyzeBtn.isDisabled())) {
        throw new Error("Analyze video button must be disabled in control-plane mode");
      }
      const genBtn = page.locator(".run button", { hasText: "Generate Video" });
      await genBtn.waitFor({ state: "visible" });
      if (!(await genBtn.isDisabled())) {
        throw new Error("Generate Video button must be disabled in control-plane mode");
      }

      // Set unique synthetic project name & wait for the corresponding Saved locally state
      const nameInput = page.locator('input[aria-label="Project name"]');
      await nameInput.fill(draftName);
      // Allow React's autosave debounce effect to mark unsaved/saving before waiting for saved
      await page
        .waitForFunction(
          () => {
            const ind = document.querySelector(".save-indicator");
            return Boolean(ind && ind.dataset.saveState !== "saved");
          },
          null,
          { timeout: 1000 },
        )
        .catch(() => {});
      await page.waitForFunction(
        (expectedName) => {
          const inp = document.querySelector('input[aria-label="Project name"]');
          const ind = document.querySelector(".save-indicator");
          return Boolean(
            inp &&
              inp.value === expectedName &&
              ind &&
              ind.dataset.saveState === "saved" &&
              /Saved locally/i.test(ind.textContent || ""),
          );
        },
        draftName,
        { timeout: 15000 },
      );

      // Usability check on loaded Studio
      usabilityNotes.push(
        await measureUsabilityOnPage(page, {
          viewportWidth: viewport.width,
          label: `${vpTag}/studio-loaded`,
          controlChecks: [
            { name: "Project name", selector: 'input[aria-label="Project name"]' },
            { name: "Recheck backend", selector: 'main.editor .bar button:has-text("Recheck backend")' },
            { name: "Save draft", selector: 'main.editor .bar button:has-text("Save draft")' },
            ...(viewport.mobile
              ? [
                  { name: "Studio Media tab", selector: '.inspector-tabs button:has-text("Media")' },
                  { name: "Studio Settings tab", selector: '.inspector-tabs button:has-text("Settings")' },
                ]
              : []),
          ],
        }),
      );
      if (viewport.mobile) {
        await page.locator('.inspector-tabs button', { hasText: "Settings" }).click();
        await page.locator(".engine-status").waitFor({ state: "visible" });
        await page.locator('.inspector-tabs button', { hasText: "Media" }).click();
      }
      return "/original.mp4 & /result.webp loaded as media; video metadata ready; Analyze/Generate disabled; Saved locally";
    });

    // Case 4: Projects and persistence across reload
    await recordCase("4. Projects and persistence", async () => {
      await navigateViaUi(page, { mobile: viewport.mobile, hashTarget: "projects" });
      const card = page.locator("main.page .cards article", {
        has: page.locator("h3", { hasText: draftName }),
      });
      await card.waitFor({ state: "visible" });

      // Check server copies restriction in control-plane mode
      const copiesStatus = page.locator("main.page section", { hasText: "Local server copies" });
      await copiesStatus.waitFor({ state: "visible" });
      const copiesText = await copiesStatus.innerText();
      if (!/Control plane connected\. Server copies require the full local backend/i.test(copiesText)) {
        throw new Error("Expected control-plane server copies restriction notice on /#projects");
      }

      usabilityNotes.push(
        await measureUsabilityOnPage(page, {
          viewportWidth: viewport.width,
          label: `${vpTag}/projects`,
          controlChecks: [
            { name: "New project", selector: 'main.page button:has-text("New project")' },
            { name: "Search projects", selector: 'input[aria-label="Search projects"]' },
            { name: "Card Edit", selector: 'main.page .cards article button:has-text("Edit")' },
          ],
        }),
      );

      // Click Edit on that exact card -> #studio (wait for health + connected pill before reload)
      const editHealthPromise = waitForSameOriginHealthResponse(page, origin, 15000);
      await card.locator("button", { hasText: /^Edit$/ }).click();
      await page.waitForFunction(() => window.location.hash === "#studio");
      await editHealthPromise;
      const nameInput = page.locator('input[aria-label="Project name"]');
      await nameInput.waitFor({ state: "visible" });
      await page.locator(".device-pill", { hasText: "Control plane connected" }).waitFor({
        state: "visible",
      });
      if ((await nameInput.inputValue()) !== draftName) {
        throw new Error("Opened draft name did not match selected Projects card");
      }

      // Reload /#studio and verify both name and synthetic inputs restore through UI
      const reloadHealthPromise = waitForSameOriginHealthResponse(page, origin, 15000);
      await page.reload({ waitUntil: "domcontentloaded" });
      await page.waitForFunction(() => window.location.hash === "#studio");
      await reloadHealthPromise;
      await page.waitForFunction(
        (expectedName) => {
          const inp = document.querySelector('input[aria-label="Project name"]');
          const ed = document.querySelector("main.editor");
          const vid = document.querySelector("main.editor video");
          return Boolean(
            inp &&
              inp.value === expectedName &&
              ed &&
              !ed.classList.contains("is-empty") &&
              vid &&
              vid.src.startsWith("blob:") &&
              vid.readyState >= 1,
          );
        },
        draftName,
        { timeout: 20000 },
      );
      await page.locator('.save-indicator[data-save-state="saved"]', { hasText: "Saved locally" }).waitFor({
        state: "visible",
        timeout: 15000,
      });
      return "Found exact named draft on /#projects; server copies restricted; Edit + reload restored name and synthetic media";
    });

    // Case 5: Settings, Refresh diagnostics, fresh unissued-session policy, return to draft
    await recordCase("5. Settings", async () => {
      await navigateViaUi(page, { mobile: viewport.mobile, hashTarget: "settings" });
      const diag = page.locator("section.diagnostics");
      await diag.waitFor({ state: "visible" });

      // Wait for control-plane diagnostics rows to render
      await page.locator("section.diagnostics dd", { hasText: /Control plane/i }).waitFor({
        state: "visible",
      });
      const diagText = await diag.innerText();
      if (!/Control plane/i.test(diagText) || !/DB ok/i.test(diagText)) {
        throw new Error("Diagnostics missing connected control-plane / DB ok indicators");
      }
      if (!/Public AI disabled/i.test(diagText)) {
        throw new Error("Diagnostics missing Public AI disabled status");
      }

      // Unsupported workspace write controls must NOT be available
      for (const forbiddenBtn of [
        "Save retention",
        "Run scheduled cleanup now",
        "Reset workspace",
      ]) {
        const cnt = await diag.locator("button", { hasText: forbiddenBtn }).count();
        if (cnt > 0) {
          throw new Error(`Unsupported workspace control unexpectedly rendered in slim mode: ${forbiddenBtn}`);
        }
      }

      // Click Refresh diagnostics and observe a new GET /api/v1/health 200 JSON response
      const healthBefore = audit1.getHealthCount();
      const refreshBtn = diag.locator("button", { hasText: "Refresh diagnostics" });
      const [refreshRes] = await Promise.all([
        page.waitForResponse(
          (r) =>
            r.url() === `${origin}${ALLOWED_API_HEALTH_PATH}` &&
            r.request().method() === "GET",
          { timeout: 15000 },
        ),
        refreshBtn.click(),
      ]);
      if (refreshRes.status() !== 200) {
        throw new Error(`Refresh diagnostics /api/v1/health returned ${refreshRes.status()}`);
      }
      await page.locator("section.diagnostics dd", { hasText: /Control plane/i }).waitFor({
        state: "visible",
      });
      const healthAfter = audit1.getHealthCount();
      if (healthAfter <= healthBefore) {
        throw new Error("Refresh diagnostics did not record a new health request");
      }

      // Inspect fresh unissued-session policy without mutating or revoking
      const sessSummary = diag.locator("details summary", {
        hasText: "Anonymous workspace privacy & session control",
      });
      await sessSummary.click();
      await diag
        .locator("p", { hasText: "No server session has been issued for this browser yet." })
        .waitFor({ state: "visible" });
      const revokeBtn = diag.locator("button", {
        hasText: /Revoke session & start fresh anonymous workspace/,
      });
      await revokeBtn.waitFor({ state: "visible" });
      if (!(await revokeBtn.isDisabled())) {
        throw new Error("Revoke session button must be disabled for a fresh unissued browser session");
      }

      usabilityNotes.push(
        await measureUsabilityOnPage(page, {
          viewportWidth: viewport.width,
          label: `${vpTag}/settings`,
          controlChecks: [
            { name: "Refresh diagnostics", selector: 'section.diagnostics button:has-text("Refresh diagnostics")' },
            { name: "Manage local drafts", selector: 'main.page a:has-text("Manage local drafts")' },
          ],
        }),
      );

      // Return to the same draft via UI navigation
      await navigateViaUi(page, { mobile: viewport.mobile, hashTarget: "studio" });
      const nameInput = page.locator('input[aria-label="Project name"]');
      await nameInput.waitFor({ state: "visible" });
      if ((await nameInput.inputValue()) !== draftName) {
        throw new Error("Returning from Settings lost the active draft name");
      }
      await page.waitForFunction(() => {
        const ed = document.querySelector("main.editor");
        const vid = document.querySelector("main.editor video");
        return Boolean(ed && !ed.classList.contains("is-empty") && vid && vid.src.startsWith("blob:"));
      });
      return `Control-plane diagnostics OK; Refresh diagnostics issued fresh 200 health (${healthBefore}->${healthAfter}); workspace writes absent; fresh unissued-session revoke disabled; returned to same draft`;
    });

    // Case 6: Isolation in a second fresh browser context
    await recordCase("6. Context isolation", async () => {
      ctx2 = await browser.newContext({
        viewport: { width: viewport.width, height: viewport.height },
        ignoreHTTPSErrors: false,
      });
      const page2 = await ctx2.newPage();
      page2.setDefaultTimeout(20000);
      attachAuditListeners(page2, audit2, origin);

      const resp2 = await page2.goto(`${origin}/#projects`, { waitUntil: "domcontentloaded" });
      if (!resp2 || resp2.status() !== 200) {
        throw new Error(`Context 2 /#projects returned ${resp2 ? resp2.status() : "null"}`);
      }
      await page2.locator("main.page h2", { hasText: "My Projects" }).waitFor({ state: "visible" });
      await page2.locator("main.page .empty h3", { hasText: "No saved projects yet" }).waitFor({
        state: "visible",
      });
      const leakedCount = await page2
        .locator("main.page .cards article h3", { hasText: draftName })
        .count();
      if (leakedCount !== 0) {
        throw new Error("Draft from context 1 unexpectedly appeared in fresh context 2");
      }
      // Wait for ServerCopies health check in ctx2 so we audit its network traffic too
      await page2
        .locator("main.page section", {
          hasText: "Control plane connected. Server copies require the full local backend",
        })
        .waitFor({ state: "visible" });
      await ctx2.close();
      ctx2 = null;

      // Return to ctx1 /#projects and confirm ctx1's unique draft is still present
      await navigateViaUi(page, { mobile: viewport.mobile, hashTarget: "projects" });
      await page
        .locator("main.page .cards article h3", { hasText: draftName })
        .waitFor({ state: "visible" });
      return "Second fresh context showed 0 leaked drafts ('No saved projects yet'); primary context draft preserved";
    });

      // Case 7: Strict request contract + usability rollup for this viewport
      await recordCase("7. Request contract & usability", async () => {
        const snap1 = audit1.snapshot();
        const snap2 = audit2.snapshot();
        const c1 = assertRequestContract(snap1, {
          minHealthCount: 6,
          maxHealthCount: 30,
          requireSyntheticMedia: true,
        });
        if (!c1.ok) {
          throw new Error(`Primary context contract failed: ${c1.violations.join("; ")}`);
        }
        const c2 = assertRequestContract(snap2, {
          minHealthCount: 1,
          maxHealthCount: 10,
          requireSyntheticMedia: false,
        });
        if (!c2.ok) {
          throw new Error(`Isolated context contract failed: ${c2.violations.join("; ")}`);
        }
        return `ctx1_health=${snap1.healthPayloads.length} ctx2_health=${snap2.healthPayloads.length} forbidden_api=0 errors=0 usability_pages=${usabilityNotes.length}`;
      });
    } catch {
      // Failure was already recorded and logged by recordCase; preserve partial route tables
      // and continue so the caller receives complete sanitized diagnostics and exits non-zero.
    }

    return {
      viewport: vpTag,
      cases: caseResults,
      routeTablePrimary: audit1.getRouteTable(),
      routeTableIsolated: audit2.getRouteTable(),
      usability: usabilityNotes,
    };
  } finally {
    if (ctx2) await ctx2.close().catch(() => {});
    await ctx1.close().catch(() => {});
  }
}

export async function runLiveBrowserSuite({ origin, caCertPath, runId }) {
  const validCa = validatePublicCaFile(caCertPath);
  const { chromium } = await import("playwright-core");
  const pkgJson = JSON.parse(
    fs.readFileSync(new URL("./package.json", import.meta.url), "utf8"),
  );
  const playwrightVersion = pkgJson.dependencies?.["playwright-core"] || "unknown";

  const disposableHomes = [];
  const summary = {
    origin,
    runId,
    playwrightVersion,
    chromiumVersion: "unknown",
    uid: typeof process.getuid === "function" ? process.getuid() : null,
    sandboxEnforced: true,
    tlsNegativePassed: false,
    tlsNegativeDetail: "",
    viewports: [],
    totalCases: 0,
    passedCases: 0,
    failedCases: 0,
    passed: false,
  };

  if (summary.uid === 0) {
    throw new Error("Browser verifier must NOT run as root (uid=0)");
  }

  let noCaBrowser = null;
  let caBrowser = null;
  try {
    // 0. Negative TLS verification WITHOUT the public test CA (MUST fail certificate validation)
    const noCaHome = initDisposableNssHome("morphix-no-ca-", null);
    disposableHomes.push(noCaHome);
    noCaBrowser = await chromium.launch({
      headless: true,
      chromiumSandbox: true,
      env: { ...process.env, HOME: noCaHome },
    });
    summary.chromiumVersion = noCaBrowser.version();
    const noCaCtx = await noCaBrowser.newContext({ ignoreHTTPSErrors: false });
    try {
      const noCaPage = await noCaCtx.newPage();
      let tlsErr = null;
      try {
        await noCaPage.goto(`${origin}/`, { waitUntil: "domcontentloaded", timeout: 15000 });
      } catch (err) {
        tlsErr = err;
      }
      if (!tlsErr) {
        throw new Error(
          `Negative TLS check FAILED: ${origin}/ unexpectedly succeeded without the public test CA`,
        );
      }
      const errText = String(tlsErr?.message || tlsErr);
      if (!/ERR_CERT_|SEC_ERROR_|SSL|certificate/i.test(errText)) {
        throw new Error(`Negative TLS check failed with non-TLS error: ${redactText(errText)}`);
      }
      summary.tlsNegativePassed = true;
      summary.tlsNegativeDetail = redactText(errText.split("\n")[0]);
      console.log(`[PASS] [TLS-Negative] Untrusted origin rejected without test CA: ${summary.tlsNegativeDetail}`);
    } finally {
      await noCaCtx.close().catch(() => {});
      await noCaBrowser.close().catch(() => {});
      noCaBrowser = null;
    }

    // 1. Positive strict-CA verification (ONLY public test CA imported into disposable NSS DB)
    const caHome = initDisposableNssHome("morphix-ca-", validCa);
    disposableHomes.push(caHome);
    caBrowser = await chromium.launch({
      headless: true,
      chromiumSandbox: true,
      env: { ...process.env, HOME: caHome },
    });

    for (const vp of VIEWPORTS) {
      const vpRes = await runViewportJourney(caBrowser, { origin, viewport: vp, runId });
      summary.viewports.push(vpRes);
    }

    const allCases = summary.viewports.flatMap((v) => v.cases);
    summary.totalCases = allCases.length + 1; // +1 for negative TLS verification
    summary.passedCases = allCases.filter((c) => c.passed).length + (summary.tlsNegativePassed ? 1 : 0);
    summary.failedCases = summary.totalCases - summary.passedCases;
    const allViewportsComplete =
      summary.viewports.length === VIEWPORTS.length &&
      summary.viewports.every(
        (v) => v.cases.length === EXPECTED_CASES_PER_VIEWPORT && v.cases.every((c) => c.passed),
      );
    summary.passed =
      summary.tlsNegativePassed &&
      allViewportsComplete &&
      summary.totalCases === EXPECTED_TOTAL_CASES &&
      summary.passedCases === EXPECTED_TOTAL_CASES &&
      summary.failedCases === 0;
    return summary;
  } finally {
    if (noCaBrowser) await noCaBrowser.close().catch(() => {});
    if (caBrowser) await caBrowser.close().catch(() => {});
    for (const dir of disposableHomes) {
      try {
        fs.rmSync(dir, { recursive: true, force: true });
      } catch {
        // Best-effort cleanup inside ephemeral container /tmp
      }
    }
  }
}

export function parseCliArgs(argv) {
  const opts = {
    origin: "https://frontend:8443",
    caCertPath: "/etc/morphix/test-ca/ca.crt",
    runId: "local",
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === "--origin" && i + 1 < argv.length) {
      opts.origin = argv[++i];
    } else if (arg === "--ca-cert" && i + 1 < argv.length) {
      opts.caCertPath = argv[++i];
    } else if (arg === "--run-id" && i + 1 < argv.length) {
      opts.runId = argv[++i];
    } else {
      throw new Error(`Unknown or incomplete CLI argument: ${arg}`);
    }
  }
  if (!opts.origin.startsWith("https://")) {
    throw new Error(`--origin must use https:// (got ${opts.origin})`);
  }
  return opts;
}

const isMain =
  process.argv[1] &&
  path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url));

if (isMain) {
  try {
    const opts = parseCliArgs(process.argv.slice(2));
    const summary = await runLiveBrowserSuite(opts);
    console.log(`BROWSER_VERIFY_JSON=${JSON.stringify(summary)}`);
    process.exit(summary.passed ? 0 : 1);
  } catch (err) {
    console.error(`[FAIL] Browser verification aborted: ${redactText(err?.message || String(err))}`);
    process.exit(1);
  }
}
