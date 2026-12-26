import type { NextConfig } from "next";
import { securityHeaders } from "./src/lib/security-headers";

const nextConfig: NextConfig = {
  output: "standalone",
  // Screens that moved with the grouped menu; the query string goes along. Not permanent, so a browser never pins it.
  async redirects() {
    return [{ source: "/annotations/rules/:ruleId", destination: "/alerts/rules/:ruleId", permanent: false }];
  },
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders(process.env.NODE_ENV !== "production") }];
  },
};
export default nextConfig;
