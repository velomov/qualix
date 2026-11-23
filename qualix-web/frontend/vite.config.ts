/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const backend = process.env.QUALIX_WEB_URL ?? "http://127.0.0.1:8080";

export default defineConfig({
  base: "/",
  plugins: [react()],
  build: {
    outDir: "../src/qualix_web/static",
    emptyOutDir: true,
    sourcemap: false,
    chunkSizeWarningLimit: 2700, // lazy chunks: full icon set, ELK fallback
    rollupOptions: {
      output: {
        manualChunks: {
          react: ["react", "react-dom", "react-router-dom"],
          mantine: ["@mantine/core", "@mantine/hooks", "@mantine/notifications"],
          flow: ["@xyflow/react"],
        },
      },
    },
  },
  server: {
    proxy: {
      "/api": {
        target: backend,
        changeOrigin: false,
        ws: false,
        // send the headers of event streams at once (otherwise EventSource opens at the first event)
        configure: (proxy) => {
          proxy.on("proxyRes", (proxyRes, _req, res) => {
            if (String(proxyRes.headers["content-type"] ?? "").startsWith("text/event-stream")) {
              setImmediate(() => res.flushHeaders());
            }
          });
        },
      },
      "/healthz": backend,
      "/readyz": backend,
      "/metrics": backend,
    },
  },
  test: {
    environment: "jsdom",
    globals: false,
    setupFiles: ["./src/test/setup.ts"],
    css: false,
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
