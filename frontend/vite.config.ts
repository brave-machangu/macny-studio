import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The FastAPI backend only accepts loopback clients. The dev/preview servers bind to
// 127.0.0.1 as well and forward /api and /health to it, so the browser talks to one origin.
const backend = process.env.MACNY_API ?? "http://127.0.0.1:8000";
const proxy = {
  "/api": { target: backend, changeOrigin: false },
  "/health": { target: backend, changeOrigin: false },
};

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { host: "127.0.0.1", port: 5173, strictPort: true, proxy },
  preview: { host: "127.0.0.1", port: 4173, strictPort: true, proxy },
  test: { environment: "node", include: ["src/**/*.test.ts"] },
});
