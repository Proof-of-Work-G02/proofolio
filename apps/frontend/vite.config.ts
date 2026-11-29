/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    // Matches FRONTEND_URL in the root .env.example, which the Core Backend allows for CORS.
    port: 5173,
    strictPort: true,
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    css: false,
    // Pin the API origin so tests do not depend on a developer's .env.local.
    env: { VITE_API_BASE_URL: "http://localhost:8000" },
  },
});
