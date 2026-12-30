const base = (
  import.meta.env?.VITE_API_BASE_URL || "http://127.0.0.1:8000/api/v1"
).replace(/\/+$/, "");
export class ApiError extends Error {
  constructor(message, status = 0, code = "network", fields = []) {
    super(message);
    Object.assign(this, { status, code, fields });
  }
}
const KEY_STORAGE = "morphix.workspace.v1";
const CSRF_STORAGE = "morphix.csrf.v1";
const ISSUED_STORAGE = "morphix.session_issued.v1";
let bootstrapPromise = null;
let memoryWorkspaceKey = null;
function safeStorageGet(name) {
  try {
    return localStorage.getItem(name);
  } catch {
    return null;
  }
}
function safeStorageSet(name, value) {
  try {
    localStorage.setItem(name, value);
  } catch {
    // Ignore storage denial (private browsing / restricted iframe)
  }
}
function key() {
  let existing = safeStorageGet(KEY_STORAGE);
  if (!existing) {
    if (!memoryWorkspaceKey) {
      const bytes = crypto.getRandomValues(new Uint8Array(32));
      memoryWorkspaceKey = Array.from(bytes, (n) =>
        n.toString(16).padStart(2, "0"),
      ).join("");
    }
    existing = memoryWorkspaceKey;
    safeStorageSet(KEY_STORAGE, existing);
  }
  return existing;
}
let workspaceKey = typeof window !== "undefined" ? key() : null;
export async function workspaceId() {
  if (!workspaceKey) workspaceKey = key();
  const hash = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(workspaceKey),
  );
  return Array.from(new Uint8Array(hash), (x) =>
    x.toString(16).padStart(2, "0"),
  ).join("");
}
export async function createAnonymousSession() {
  const { data } = await request("/session", {
    method: "POST",
    privateRoute: false,
  });
  localStorage.setItem(KEY_STORAGE, data.workspace_key);
  localStorage.setItem(ISSUED_STORAGE, "1");
  if (data.csrf_token) localStorage.setItem(CSRF_STORAGE, data.csrf_token);
  workspaceKey = data.workspace_key;
  return data;
}
export async function revokeAnonymousSession({
  deleteData = false,
  confirm,
} = {}) {
  const { data } = await request("/session", {
    method: "DELETE",
    body: { delete_data: deleteData, confirm },
  });
  localStorage.removeItem(KEY_STORAGE);
  localStorage.removeItem(CSRF_STORAGE);
  localStorage.removeItem(ISSUED_STORAGE);
  return data;
}
export function readAnonymousSession(signal) {
  return request("/session", { signal });
}
export function resolveApiTarget(
  path,
  {
    apiBase = base,
    pageOrigin = window.location.origin,
    pageProtocol = window.location.protocol,
  } = {},
) {
  const isRelative = apiBase.startsWith("/");
  const target = isRelative
    ? new URL(apiBase + path, pageOrigin)
    : new URL(apiBase + path);
  const loopback = ["localhost", "127.0.0.1"].includes(target.hostname);
  const sameOriginHttps =
    pageProtocol === "https:" &&
    target.protocol === "https:" &&
    target.origin === pageOrigin;
  if (
    target.username ||
    target.password ||
    !["http:", "https:"].includes(target.protocol) ||
    (!loopback && !sameOriginHttps)
  ) {
    throw new ApiError(
      "API endpoint must be localhost/127.0.0.1 for local HTTP or an explicit HTTPS target.",
      0,
      "invalid_url",
    );
  }
  return { target, sameOriginHttps };
}
export function fetchCredentialsForTarget({ sameOriginHttps }) {
  return sameOriginHttps ? "same-origin" : "omit";
}
export async function request(
  path,
  {
    method = "GET",
    body,
    signal,
    headers = {},
    binary = false,
    stream = false,
    privateRoute = true,
    onUpload,
    _retried = false,
  } = {},
) {
  const resolved = resolveApiTarget(path);
  const { target, sameOriginHttps } = resolved;
  const reqHeaders = { ...headers };
  if (privateRoute) {
    if (!workspaceKey) workspaceKey = key();
    if (localStorage.getItem("morphix.workspace.v1") !== workspaceKey)
      throw new ApiError("Workspace changed. Reload before continuing.", 401);
    reqHeaders["X-Workspace-Key"] = workspaceKey;
    const csrf = localStorage.getItem(CSRF_STORAGE);
    if (csrf && !["GET", "HEAD", "OPTIONS"].includes(method.toUpperCase())) {
      reqHeaders["X-CSRF-Token"] = csrf;
    }
  }
  let payload = body;
  if (payload !== undefined && !(payload instanceof FormData)) {
    reqHeaders["Content-Type"] = "application/json";
    payload = JSON.stringify(payload);
  }
  try {
    // Fetch has no upload byte events. Keep the same loopback and workspace checks.
    if (onUpload && payload instanceof FormData) {
      return await new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open(method, target);
        xhr.withCredentials = sameOriginHttps;
        xhr.responseType = "json";
        const abort = () => xhr.abort();
        if (signal?.aborted) {
          reject(signal.reason);
          return;
        }
        signal?.addEventListener("abort", abort, { once: true });
        xhr.onloadend = () => signal?.removeEventListener("abort", abort);
        Object.entries(reqHeaders).forEach(([k, v]) =>
          xhr.setRequestHeader(k, v),
        );
        xhr.upload.onprogress = (e) => {
          if (e.lengthComputable) onUpload(e.loaded / e.total);
        };
        xhr.onerror = () =>
          reject(
            new ApiError("Upload interrupted. Check the local API and retry."),
          );
        xhr.onabort = () =>
          reject(signal?.reason || new ApiError("Upload cancelled"));
        xhr.onload = () =>
          xhr.status >= 200 && xhr.status < 300
            ? resolve({ data: xhr.response, status: xhr.status })
            : reject(
                new ApiError(
                  xhr.response?.error?.message || "Upload failed",
                  xhr.status,
                ),
              );
        xhr.send(payload);
      });
    }
    const res = await fetch(target, {
      method,
      signal,
      headers: reqHeaders,
      body: payload,
      redirect: "error",
      credentials: fetchCredentialsForTarget(resolved),
      cache: "no-store",
    });
    if (
      res.status === 401 &&
      privateRoute &&
      !_retried &&
      !localStorage.getItem(ISSUED_STORAGE)
    ) {
      if (!bootstrapPromise) {
        bootstrapPromise = createAnonymousSession().finally(() => {
          bootstrapPromise = null;
        });
      }
      await bootstrapPromise;
      return request(path, {
        method,
        body,
        signal,
        headers,
        binary,
        stream,
        privateRoute,
        onUpload,
        _retried: true,
      });
    }
    if (!res.ok) {
      const error = (await res.json().catch(() => ({}))).error;
      throw new ApiError(
        error?.message || "Local API request failed",
        res.status,
        error?.code || "http",
        error?.fields,
      );
    }
    if (!binary && !stream && res.status !== 204) {
      const contentType = (res.headers.get("content-type") || "").toLowerCase();
      if (!contentType.includes("application/json")) {
        throw new ApiError(
          "Unexpected non-JSON response from API.",
          res.status,
          "invalid_response",
        );
      }
    }
    const data =
      res.status === 204
        ? null
        : stream
          ? res.body
          : binary
            ? await res.blob()
            : await res.json();
    return {
      data,
      status: res.status,
      requestId: res.headers.get("X-Request-ID"),
    };
  } catch (e) {
    if (e instanceof ApiError || signal?.aborted) throw e;
    throw new ApiError(
      "Local API unavailable. Your browser draft is unaffected.",
    );
  }
}
export const health = (signal) =>
  request("/health", { signal, privateRoute: false });
export const capabilities = (signal) =>
  request("/system/capabilities", { signal, privateRoute: false });
export const estimateProcessing = (params, signal) => {
  const q = new URLSearchParams();
  Object.entries(params || {}).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  });
  return request(`/system/estimate?${q.toString()}`, {
    signal,
    privateRoute: false,
  });
};
export const submitAbuseReport = (payload, signal) =>
  request("/reports", {
    method: "POST",
    body: payload,
    signal,
    privateRoute: false,
  });
