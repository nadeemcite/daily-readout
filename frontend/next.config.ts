import type { NextConfig } from "next";

// In Docker a Caddy gateway sends /api, /auth, /media, /assets and /login straight to the FastAPI backend.
// For local dev (next dev) set BACKEND_URL and these rewrites do the same job.
const backend = process.env.BACKEND_URL;

const config: NextConfig = {
  output: "standalone",
  reactStrictMode: true,
  poweredByHeader: false,
  async redirects() {
    return [{ source: "/e/:path*", destination: "/", permanent: false }]; // links from the days of the one-page edition
  },
  async rewrites() {
    if (!backend) return [];
    return [
      ...["api", "auth", "media", "assets"].map((p) => ({ source: `/${p}/:path*`, destination: `${backend}/${p}/:path*` })),
      { source: "/login", destination: `${backend}/login` }, // the sign-in page is served by the backend
    ];
  },
};

export default config;
