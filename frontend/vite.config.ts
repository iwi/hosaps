import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The backend's address; override with HOSAPS_API_URL if you run it elsewhere.
const apiUrl = process.env.HOSAPS_API_URL ?? "http://127.0.0.1:8765";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    // ws: room games use a WebSocket under /api.
    proxy: { "/api": { target: apiUrl, ws: true } },
  },
});
