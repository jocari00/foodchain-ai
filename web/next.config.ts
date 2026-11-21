import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Self-contained server.js for the Lambda container image (web/Dockerfile).
  output: "standalone",
  // Our root layout is app/[lang]/layout.tsx (a dynamic segment), so unknown URLs need app/global-not-found.tsx (QA-1).
  experimental: { globalNotFound: true },
};

export default nextConfig;
