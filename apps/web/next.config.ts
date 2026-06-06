import path from "node:path";
import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Emit a self-contained server bundle for the production Docker image.
  output: "standalone",
  // Pin the workspace root to this app so standalone tracing places server.js
  // at the standalone root (the Dockerfile relies on this). Without it, Next
  // can infer an ancestor directory when multiple lockfiles are present.
  turbopack: {
    root: path.join(__dirname),
  },
  // Also pin file tracing root so standalone output is scoped to this app.
  outputFileTracingRoot: path.join(__dirname),
};

export default nextConfig;
