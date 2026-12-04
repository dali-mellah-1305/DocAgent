import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    // Même origine pour l'API : aucune configuration CORS nécessaire.
    proxy: {
      "/api": {
        target: process.env.VITE_PROXY_TARGET ?? "http://127.0.0.1:8000",
        // L'en-tête Host reste celui du navigateur ; Django n'accepte que ses hôtes autorisés.
        changeOrigin: true,
      },
    },
  },
});
