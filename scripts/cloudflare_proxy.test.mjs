import assert from "node:assert/strict";
import test from "node:test";

import { onRequest, validateProxyConfig } from "../functions/api/[[path]].js";

const EDGE_SECRET = "s".repeat(48);

test("validateProxyConfig fails closed on missing or insecure backend origin", () => {
  assert.equal(validateProxyConfig({}).ok, false);
  assert.equal(
    validateProxyConfig({
      MORPHIX_BACKEND_ORIGIN: "http://insecure.onrender.com",
      MORPHIX_STAGING_EDGE_SECRET: EDGE_SECRET,
    }).ok,
    false
  );
  assert.equal(
    validateProxyConfig({
      MORPHIX_BACKEND_ORIGIN: "https://morphix-staging.onrender.com",
      MORPHIX_STAGING_EDGE_SECRET: "too-short",
    }).ok,
    false
  );
  const valid = validateProxyConfig({
    MORPHIX_BACKEND_ORIGIN: "https://morphix-staging.onrender.com",
    MORPHIX_STAGING_EDGE_SECRET: EDGE_SECRET,
  });
  assert.equal(valid.ok, true);
  assert.equal(valid.backendOrigin, "https://morphix-staging.onrender.com");
});

test("onRequest fails closed with 503 when env config is missing", async () => {
  const req = new Request("https://staging.example.org/api/v1/health");
  const resp = await onRequest({ request: req, env: {} });
  assert.equal(resp.status, 503);
  const body = await resp.json();
  assert.equal(body.error.code, "service_unavailable");
});

test("onRequest injects edge secret and promotes CF_Authorization cookie to assertion header", async () => {
  const captured = {};
  const origFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    captured.url = url;
    captured.method = init.method;
    captured.headers = new Headers(init.headers);
    return new Response(JSON.stringify({ status: "ok" }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  };
  try {
    const req = new Request("https://staging.example.org/api/v1/health?check=1", {
      method: "GET",
      headers: {
        Origin: "https://staging.example.org",
        Cookie: "CF_Authorization=jwt.payload.sig; morphix_ws=abc",
        "CF-Connecting-IP": "198.51.100.77",
      },
    });
    const resp = await onRequest({
      request: req,
      env: {
        MORPHIX_BACKEND_ORIGIN: "https://morphix-staging.onrender.com",
        MORPHIX_STAGING_EDGE_SECRET: EDGE_SECRET,
      },
    });
    assert.equal(resp.status, 200);
    assert.equal(captured.url, "https://morphix-staging.onrender.com/api/v1/health?check=1");
    assert.equal(captured.headers.get("x-morphix-edge-secret"), EDGE_SECRET);
    assert.equal(captured.headers.get("cf-access-jwt-assertion"), "jwt.payload.sig");
    assert.equal(captured.headers.get("x-forwarded-for"), "198.51.100.77");
    assert.equal(resp.headers.get("cache-control"), "no-store");
  } finally {
    globalThis.fetch = origFetch;
  }
});

test("onRequest forwards JSON request bodies on DELETE/POST and rejects >64 KiB bodies with 413", async () => {
  const captured = {};
  const origFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    captured.url = url;
    captured.method = init.method;
    captured.bodyText = new TextDecoder().decode(init.body);
    return new Response(JSON.stringify({ revoked: true, data_deleted: true }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  };
  try {
    const req = new Request("https://staging.example.org/api/v1/session", {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ delete_data: true, confirm: "DELETE" }),
    });
    const resp = await onRequest({
      request: req,
      env: {
        MORPHIX_BACKEND_ORIGIN: "https://morphix-staging.onrender.com",
        MORPHIX_STAGING_EDGE_SECRET: EDGE_SECRET,
      },
    });
    assert.equal(resp.status, 200);
    assert.equal(captured.method, "DELETE");
    assert.deepEqual(JSON.parse(captured.bodyText), { delete_data: true, confirm: "DELETE" });

    const oversized = new Request("https://staging.example.org/api/v1/reports", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "x".repeat(70000),
    });
    const resp413 = await onRequest({
      request: oversized,
      env: {
        MORPHIX_BACKEND_ORIGIN: "https://morphix-staging.onrender.com",
        MORPHIX_STAGING_EDGE_SECRET: EDGE_SECRET,
      },
    });
    assert.equal(resp413.status, 413);
  } finally {
    globalThis.fetch = origFetch;
  }
});

test("onRequest enforces 65536-byte cap while streaming chunks, supports empty/boundary bodies, and cancels early", async () => {
  const env = {
    MORPHIX_BACKEND_ORIGIN: "https://morphix-staging.onrender.com",
    MORPHIX_STAGING_EDGE_SECRET: EDGE_SECRET,
  };
  let upstreamCalls = 0;
  let lastByteLength = 0;
  const origFetch = globalThis.fetch;
  globalThis.fetch = async (_url, init) => {
    upstreamCalls++;
    lastByteLength = init.body ? init.body.byteLength : 0;
    return new Response(JSON.stringify({ ok: true }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  };
  try {
    // 1. Empty POST body
    const emptyRes = await onRequest({
      request: new Request("https://staging.example.org/api/v1/session", { method: "POST" }),
      env,
    });
    assert.equal(emptyRes.status, 200);
    assert.equal(lastByteLength, 0);

    // 2. Exact 65,536-byte chunked boundary (no Content-Length) succeeds
    let boundarySent = 0;
    const exactStream = new ReadableStream({
      pull(controller) {
        if (boundarySent >= 8) {
          controller.close();
          return;
        }
        boundarySent++;
        controller.enqueue(new Uint8Array(8192).fill(97));
      },
    });
    const exactRes = await onRequest({
      request: new Request("https://staging.example.org/api/v1/reports", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: exactStream,
        duplex: "half",
      }),
      env,
    });
    assert.equal(exactRes.status, 200);
    assert.equal(lastByteLength, 65536);

    // 3. Oversized chunked stream (20 * 8 KiB = 160 KiB, no Content-Length) cancels early without forwarding
    const callsBeforeOverflow = upstreamCalls;
    let pulled = 0;
    let cancelled = false;
    const bigStream = new ReadableStream({
      pull(controller) {
        if (pulled >= 20) {
          controller.close();
          return;
        }
        pulled++;
        controller.enqueue(new Uint8Array(8192).fill(66));
      },
      cancel() {
        cancelled = true;
      },
    });
    const overRes = await onRequest({
      request: new Request("https://staging.example.org/api/v1/reports", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: bigStream,
        duplex: "half",
      }),
      env,
    });
    assert.equal(overRes.status, 413);
    assert.equal(upstreamCalls, callsBeforeOverflow);
    assert.equal(cancelled, true);
    assert.ok(pulled <= 10 && pulled < 20, `expected early stop before 20 chunks, got ${pulled}`);

    // 4. Declared Content-Length > 65536 rejects with 413 without pulling any chunks
    let clPulled = 0;
    let clCancelled = false;
    const clStream = new ReadableStream(
      {
        pull(controller) {
          clPulled++;
          controller.enqueue(new Uint8Array(1024));
        },
        cancel() {
          clCancelled = true;
        },
      },
      new CountQueuingStrategy({ highWaterMark: 0 }),
    );
    const clRes = await onRequest({
      request: new Request("https://staging.example.org/api/v1/reports", {
        method: "POST",
        headers: { "Content-Type": "application/json", "Content-Length": "70000" },
        body: clStream,
        duplex: "half",
      }),
      env,
    });
    assert.equal(clRes.status, 413);
    assert.equal(clPulled, 0);
    assert.equal(clCancelled, true);
    assert.equal(upstreamCalls, callsBeforeOverflow);
  } finally {
    globalThis.fetch = origFetch;
  }
});
