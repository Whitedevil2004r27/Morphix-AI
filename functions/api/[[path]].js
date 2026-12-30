// Cloudflare Pages Function: Same-Origin Authenticated Proxy for `/api/v1/*` -> Render.
//
// Why this exists:
// 1. Preserves same-origin HTTPS for `src/api/client.js` and `SameSite=Strict` session cookies.
// 2. Injects the server-side `X-Morphix-Edge-Secret` header so Render rejects direct internet
//    calls to `https://<service>.onrender.com` (closing the Cloudflare Access / CORS bypass).
// 3. Forwards Cloudflare Access identity (`Cf-Access-Jwt-Assertion`) so Render's FastAPI
//    control plane independently verifies the RS256 Cloudflare Access JWT.
//
// Required Cloudflare Pages Environment Variables (never exposed to client bundle):
//   MORPHIX_BACKEND_ORIGIN       e.g. https://morphix-staging-control-plane.onrender.com
//   MORPHIX_STAGING_EDGE_SECRET  >= 32-char high-entropy shared secret matching Render

const ALLOWED_FORWARD_HEADERS = [
  "accept",
  "content-type",
  "cookie",
  "origin",
  "x-workspace-key",
  "x-csrf-token",
  "x-consent",
  "cf-access-jwt-assertion",
];

function extractCookieValue(cookieHeader, name) {
  if (!cookieHeader) return null;
  for (const part of cookieHeader.split(";")) {
    const idx = part.indexOf("=");
    if (idx <= 0) continue;
    const k = part.slice(0, idx).trim();
    if (k === name) {
      return part.slice(idx + 1).trim();
    }
  }
  return null;
}

function jsonError(status, code, message) {
  return new Response(
    JSON.stringify({ error: { code, message, fields: [] } }),
    {
      status,
      headers: {
        "Content-Type": "application/json; charset=utf-8",
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
      },
    }
  );
}

export function validateProxyConfig(env) {
  const rawOrigin = String(env?.MORPHIX_BACKEND_ORIGIN || "").trim();
  const edgeSecret = String(env?.MORPHIX_STAGING_EDGE_SECRET || "").trim();
  if (!rawOrigin || !edgeSecret || edgeSecret.length < 32) {
    return { ok: false, reason: "Private staging backend proxy is not configured." };
  }
  let parsed;
  try {
    parsed = new URL(rawOrigin);
  } catch {
    return { ok: false, reason: "Invalid backend origin configuration." };
  }
  if (parsed.protocol !== "https:" || parsed.username || parsed.password || parsed.pathname !== "/" || parsed.search || parsed.hash) {
    return { ok: false, reason: "Backend origin must be a bare HTTPS origin." };
  }
  return { ok: true, backendOrigin: parsed.origin, edgeSecret };
}

export async function onRequest(context) {
  const { request, env } = context;
  const cfg = validateProxyConfig(env);
  if (!cfg.ok) {
    return jsonError(503, "service_unavailable", cfg.reason);
  }

  const incomingUrl = new URL(request.url);
  if (!incomingUrl.pathname.startsWith("/api/v1/")) {
    return jsonError(404, "not_found", "Unknown API path.");
  }

  const upstreamUrl = new URL(incomingUrl.pathname + incomingUrl.search, cfg.backendOrigin);
  const headers = new Headers();
  for (const name of ALLOWED_FORWARD_HEADERS) {
    const val = request.headers.get(name);
    if (val !== null) {
      headers.set(name, val);
    }
  }

  // Ensure Cloudflare Access JWT is present as a header if supplied via cookie.
  if (!headers.has("cf-access-jwt-assertion")) {
    const jwtCookie = extractCookieValue(request.headers.get("cookie"), "CF_Authorization");
    if (jwtCookie) {
      headers.set("cf-access-jwt-assertion", jwtCookie);
    }
  }

  // Preserve original client IP for Render-side per-IP rate limiting.
  const cfIp = request.headers.get("cf-connecting-ip");
  if (cfIp) {
    const existingXff = request.headers.get("x-forwarded-for");
    headers.set("x-forwarded-for", existingXff ? `${existingXff}, ${cfIp}` : cfIp);
  }

  headers.set("x-morphix-edge-secret", cfg.edgeSecret);

  const method = request.method.toUpperCase();
  const hasBody = method !== "GET" && method !== "HEAD" && method !== "OPTIONS";

  let upstreamResp;
  try {
    upstreamResp = await fetch(upstreamUrl.toString(), {
      method,
      headers,
      body: hasBody ? request.body : undefined,
      redirect: "manual",
    });
  } catch {
    return jsonError(503, "service_unavailable", "Upstream control plane unavailable. Retry shortly.");
  }

  const respHeaders = new Headers(upstreamResp.headers);
  respHeaders.set("Cache-Control", "no-store");
  return new Response(upstreamResp.body, {
    status: upstreamResp.status,
    statusText: upstreamResp.statusText,
    headers: respHeaders,
  });
}
