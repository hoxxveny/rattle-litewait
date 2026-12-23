import type { NextConfig } from "next";

// The web app forwards /api to the FastAPI server, so cookies stay same-origin. In production the reverse
// proxy (deploy/Caddyfile) sends /api straight to the API, and this rewrite is only a fallback.
// Rewrites are fixed at build time, so set STUDIO_API_URL when you run `next build`.
const apiUrl = process.env.STUDIO_API_URL ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiUrl}/api/:path*` }];
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "same-origin" },
          { key: "X-Frame-Options", value: "DENY" },
        ],
      },
    ];
  },
};

export default nextConfig;
