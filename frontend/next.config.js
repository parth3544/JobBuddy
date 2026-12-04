/** @type {import('next').NextConfig} */
const backendUrl = (
  process.env.BACKEND_URL ||
  process.env.NEXT_PUBLIC_API_URL ||
  "http://localhost:8000"
).replace(/\/+$/, "");

const nextConfig = {
  // Prevents Next.js from stripping trailing slashes before the rewrite fires,
  // which would cause a redirect loop with FastAPI's redirect_slashes=True default.
  skipTrailingSlashRedirect: true,
  async rewrites() {
    return [
      // Explicit rule for paths WITH trailing slash (FastAPI router endpoints like /profile/, /history/)
      {
        source: "/api/:path*/",
        destination: `${backendUrl}/:path*/`,
      },
      // Rule for paths WITHOUT trailing slash
      {
        source: "/api/:path*",
        destination: `${backendUrl}/:path*`,
      },
    ];
  },
};

module.exports = nextConfig;
