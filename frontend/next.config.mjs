/** Frontend volá iba vlastné /api/* – Next ho presmeruje na FastAPI backend. API kľúče nikdy nie sú v prehliadači. */
const nextConfig = {
  output: "standalone",
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${process.env.API_URL || "http://localhost:8000"}/api/:path*` }];
  },
};
export default nextConfig;
