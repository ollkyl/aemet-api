import { defineConfig } from "vite";

// in development the API runs on its own port, in Docker nginx does the same proxying
export default defineConfig({
  server: { proxy: { "/api": "http://localhost:8000" } },
});
