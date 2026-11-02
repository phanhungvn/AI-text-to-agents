import type { NextConfig } from "next";

/**
 * Backend is internal-only. The browser always talks to this app on the same
 * origin and Next rewrites /api/* to the FastAPI service, so the httpOnly
 * session cookie is never cross-origin.
 */
const backendUrl = process.env.BACKEND_URL ?? "http://backend:8000";

// The HTML and static chunks are what the browser actually loads, so they need the
// same hardening the backend puts on its JSON responses. /api/* is deliberately not
// listed: those responses already carry the backend's own headers and a second
// Content-Security-Policy would be enforced on top of the first.
const pageRoutes = ["/", "/login", "/chat", "/chat/:id", "/admin", "/settings"];

/**
 * 'unsafe-inline' for scripts and styles is not laziness: Next ships the runtime as an
 * inline script and injects styled-jsx style tags, and a nonce would have to be minted
 * per response by a proxy in front of this app. Everything else is closed.
 */
const csp = [
  "default-src 'self'",
  "script-src 'self' 'unsafe-inline'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  "connect-src 'self'",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: csp },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "no-referrer" },
  { key: "Permissions-Policy", value: "geolocation=(), microphone=(), camera=()" },
  { key: "Cross-Origin-Resource-Policy", value: "same-origin" },
  // Browsers only store this over HTTPS, so it costs nothing on plain HTTP and takes
  // effect the moment the app is put behind TLS.
  { key: "Strict-Transport-Security", value: "max-age=31536000; includeSubDomains" },
];

const nextConfig: NextConfig = {
  output: "standalone",
  reactStrictMode: true,
  poweredByHeader: false,
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${backendUrl}/api/:path*`,
      },
    ];
  },
  async headers() {
    return [
      ...pageRoutes.map((source) => ({ source, headers: securityHeaders })),
      {
        // Versioned chunk names: caching them forever is safe and HSTS-adjacent headers
        // are pointless on them, but nosniff still belongs.
        source: "/_next/static/:path*",
        headers: [{ key: "X-Content-Type-Options", value: "nosniff" }],
      },
    ];
  },
};

export default nextConfig;
