import type { NextConfig } from "next";

const backend = process.env.MEDIMATCH_API_ORIGIN ?? "http://127.0.0.1:8000";
const config: NextConfig = {
  poweredByHeader: false,
  devIndicators: false,
  output: process.env.MEDIMATCH_STANDALONE === "1" ? "standalone" : undefined,
  async rewrites() {
    return [{ source: "/api/v1/:path*", destination: `${backend}/api/v1/:path*` }];
  },
};

export default config;
