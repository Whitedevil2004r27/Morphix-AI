import assert from "node:assert/strict";
import test from "node:test";

import { onRequest, validateProxyConfig } from "./[[path]].js";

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
