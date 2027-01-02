import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  base: "/TranscribAll/",
  plugins: [react(), tailwindcss()],
  publicDir: false,
  build: { outDir: "../_site", emptyOutDir: true, assetsInlineLimit: 0 },
});
