// Cloudflare Pages security headers middleware for Morphix AI private staging.
// Kept in `functions/` (outside `public/`) so Nginx Docker packaging (`deploy/Dockerfile.frontend`)
// does not ship a public `/_headers` file while Cloudflare Pages enforces equivalent headers.

const SECURITY_HEADERS = {
  "Strict-Transport-Security": "max-age=63072000; includeSubDomains",
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Referrer-Policy": "no-referrer",
  "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
  "Content-Security-Policy":
    "default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
};

export async function onRequest(context) {
  const response = await context.next();
  const headers = new Headers(response.headers);
  const url = new URL(context.request.url);
  if (!url.pathname.startsWith("/api/v1/")) {
    for (const [key, value] of Object.entries(SECURITY_HEADERS)) {
      headers.set(key, value);
    }
  }
  return new Response(response.body, {
    status: response.status,
    statusText: response.statusText,
    headers,
  });
}
