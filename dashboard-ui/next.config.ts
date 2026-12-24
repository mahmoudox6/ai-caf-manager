import type { NextConfig } from "next";

const cafeApiUrl = new URL(
  process.env.CAFE_API_URL ?? "http://127.0.0.1:8000"
);

if (
  !["http:", "https:"].includes(cafeApiUrl.protocol) ||
  cafeApiUrl.pathname !== "/" ||
  cafeApiUrl.search ||
  cafeApiUrl.hash ||
  cafeApiUrl.username ||
  cafeApiUrl.password
) {
  throw new Error(
    "CAFE_API_URL must be an HTTP(S) origin without a path, query, or credentials."
  );
}

const nextConfig: NextConfig = {
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Frame-Options", value: "DENY" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          {
            key: "Permissions-Policy",
            value: "camera=(), microphone=(), geolocation=()",
          },
        ],
      },
    ];
  },
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${cafeApiUrl.origin}/api/:path*`,
      },
    ];
  },
};

export default nextConfig;


