import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// Served behind Home Assistant ingress (an unknown, per-session path prefix),
// so build with relative asset URLs. All API calls resolve against
// `window.__BASE__` (injected by the backend into index.html) at runtime.
// https://vite.dev/config/
export default defineConfig({
  base: "./",
  plugins: [react(), tailwindcss()],
  build: {
    outDir: "dist",
  },
});
