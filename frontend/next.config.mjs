/** @type {import('next').NextConfig} */
const API = process.env.BACKEND_URL || "http://localhost:8000";
export default {
  output: "standalone",
  // Separate build dirs let a test build coexist with a running `next dev` (they must not share `.next`).
  distDir: process.env.NEXT_DIST_DIR || ".next",
  reactStrictMode: true,
  poweredByHeader: false,
  async rewrites() {
    // Same-origin proxy: the browser only talks to the Next server, so no CORS and the backend stays private.
    return [{ source: "/api/:path*", destination: `${API}/api/:path*` }, { source: "/p/:slug", destination: `${API}/p/:slug` }];
  },
  async headers() {
    return [{ source: "/:path*", headers: [
      { key: "X-Content-Type-Options", value: "nosniff" }, { key: "X-Frame-Options", value: "DENY" },
      { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" }] }];
  },
};
