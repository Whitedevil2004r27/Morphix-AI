const base = (
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000/api/v1"
).replace(/\/+$/, "");
export class ApiError extends Error {
  constructor(message, status = 0, code = "network", fields = []) {
    super(message);
    Object.assign(this, { status, code, fields });
  }
}
function key() {
  const name = "morphix.workspace.v1";
  if (!localStorage.getItem(name)) {
    const bytes = crypto.getRandomValues(new Uint8Array(32));
    localStorage.setItem(
      name,
      Array.from(bytes, (n) => n.toString(16).padStart(2, "0")).join(""),
    );
  }
  return localStorage.getItem(name);
}
export async function request(
  path,
  {
    method = "GET",
    body,
    signal,
    headers = {},
    binary = false,
    privateRoute = true,
  } = {},
) {
  const target = new URL(base + path);
  if (
    !["localhost", "127.0.0.1"].includes(target.hostname) ||
    !["http:", "https:"].includes(target.protocol) ||
    target.username ||
    target.password
  )
    throw new ApiError(
      "Only local development servers are supported.",
      0,
      "invalid_url",
    );
  if (privateRoute) headers["X-Workspace-Key"] = key();
  if (body !== undefined && !(body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(body);
  }
  try {
    const res = await fetch(target, {
      method,
      signal,
      headers,
      body,
      redirect: "error",
      credentials: "omit",
      cache: "no-store",
    });
    if (!res.ok) {
      const error = (await res.json().catch(() => ({}))).error;
      throw new ApiError(
        error?.message || "Local API request failed",
        res.status,
        error?.code || "http",
        error?.fields,
      );
    }
    const data =
      res.status === 204 ? null : binary ? await res.blob() : await res.json();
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
