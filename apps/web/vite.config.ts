import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Built output goes into the Python package so `toyotascan serve` can serve
// it with no internet access and no separate web server (B17).
export default defineConfig({
  plugins: [react()],
  base: "./",
  build: {
    outDir: "../../src/toyotascan/web",
    emptyOutDir: true,
    assetsInlineLimit: 0,
    sourcemap: false,
  },
  server: {
    port: 5173,
    proxy: {
      "/api": { target: "http://127.0.0.1:8765", ws: true, changeOrigin: false },
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
