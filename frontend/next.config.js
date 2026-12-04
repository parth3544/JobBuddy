/** @type {import('next').NextConfig} */
const nextConfig = {
  // Prevents Next.js from stripping trailing slashes before our /api/[...path] handler runs,
  // which matters for FastAPI routes that expect or omit trailing slashes.
  skipTrailingSlashRedirect: true,
};

module.exports = nextConfig;
