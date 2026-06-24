import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    exclude: ["**/node_modules/**", "**/dist/**", "e2e/**"],
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks: {
          "vendor-react": ["react", "react-dom"],
          "vendor-leaflet": ["leaflet", "react-leaflet"],
        },
      },
    },
  },
  server: {
    // Bind IPv4 + IPv6 so testmap.localhost (resolves to 127.0.0.1) reaches the
    // dev server (default localhost-only binds ::1, refusing the IPv4 lookup).
    host: true,
    // Allow the testmap.localhost / staging-testmap.localhost subdomains used to
    // exercise the hostname-gated map UI locally (vite blocks unlisted Hosts).
    allowedHosts: ["localhost", ".localhost"],
    proxy: {
      "/api": "http://localhost:8000",
      "/ws": {
        target: "http://localhost:8000",
        ws: true,
      },
    },
  },
});
