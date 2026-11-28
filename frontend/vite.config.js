import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the page is served by Vite with hot reload; the API and the meeting socket go to the Python server.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8100",
      "/ws": { target: "ws://127.0.0.1:8100", ws: true },
    },
  },
  build: { outDir: "dist", chunkSizeWarningLimit: 1500 },
});
