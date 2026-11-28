/** @type {import('next').NextConfig} */
const nextConfig = {
  experimental: { proxyTimeout: 600000 },
  rewrites: async () => [
    { source: "/api/:path*", destination: "http://localhost:8001/api/:path*" },
    { source: "/media/:path*", destination: "http://localhost:8001/media/:path*" },
  ],
};

export default nextConfig;
