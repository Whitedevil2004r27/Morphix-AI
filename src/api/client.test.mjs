import assert from "node:assert/strict";
import test from "node:test";

import {
  ApiError,
  fetchCredentialsForTarget,
  resolveApiTarget,
} from "./client.js";

test("default local HTTP desktop API keeps credentials='omit'", () => {
  const resolved = resolveApiTarget("/health", {
    apiBase: "http://127.0.0.1:8000/api/v1",
    pageOrigin: "http://127.0.0.1:5174",
    pageProtocol: "http:",
  });
  assert.equal(resolved.target.href, "http://127.0.0.1:8000/api/v1/health");
  assert.equal(resolved.sameOriginHttps, false);
  assert.equal(fetchCredentialsForTarget(resolved), "omit");
});

test("same-origin HTTPS API uses credentials='same-origin' for relative and exact-origin URLs", () => {
  const rel = resolveApiTarget("/health", {
    apiBase: "/api/v1",
    pageOrigin: "https://staging.morphix.example.org",
    pageProtocol: "https:",
  });
  assert.equal(rel.target.href, "https://staging.morphix.example.org/api/v1/health");
  assert.equal(rel.sameOriginHttps, true);
  assert.equal(fetchCredentialsForTarget(rel), "same-origin");

  const abs = resolveApiTarget("/session", {
    apiBase: "https://staging.morphix.example.org/api/v1",
    pageOrigin: "https://staging.morphix.example.org",
    pageProtocol: "https:",
  });
  assert.equal(abs.sameOriginHttps, true);
  assert.equal(fetchCredentialsForTarget(abs), "same-origin");
});

test("protocol-relative and cross-origin HTTPS targets are strictly rejected", () => {
  assert.throws(
    () =>
      resolveApiTarget("/health", {
        apiBase: "//evil.example.org/api/v1",
        pageOrigin: "https://staging.morphix.example.org",
        pageProtocol: "https:",
      }),
    (err) => err instanceof ApiError && err.code === "invalid_url",
  );
  assert.throws(
    () =>
      resolveApiTarget("/health", {
        apiBase: "https://evil.example.org/api/v1",
        pageOrigin: "https://staging.morphix.example.org",
        pageProtocol: "https:",
      }),
    (err) => err instanceof ApiError && err.code === "invalid_url",
  );
  assert.throws(
    () =>
      resolveApiTarget("/health", {
        apiBase: "https://user:pass@staging.morphix.example.org/api/v1",
        pageOrigin: "https://staging.morphix.example.org",
        pageProtocol: "https:",
      }),
    (err) => err instanceof ApiError && err.code === "invalid_url",
  );
});

test("HTTPS page targeting local HTTP loopback keeps credentials='omit'", () => {
  const resolved = resolveApiTarget("/health", {
    apiBase: "http://127.0.0.1:8000/api/v1",
    pageOrigin: "https://staging.morphix.example.org",
    pageProtocol: "https:",
  });
  assert.equal(resolved.sameOriginHttps, false);
  assert.equal(fetchCredentialsForTarget(resolved), "omit");
});
