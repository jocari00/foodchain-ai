import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Self-contained server.js for the Lambda container image (web/Dockerfile).
  output: "standalone",
};

export default nextConfig;
