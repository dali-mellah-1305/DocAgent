import { defineConfig } from "@playwright/test";

/** Prérequis : l'API tourne sur le port 8000 avec LLM_PROVIDER=mock (README §24). */
const port = Number(process.env.E2E_PORT ?? 5173);
const devUrl = `http://localhost:${port}`;
const externalUrl = process.env.E2E_BASE_URL;

export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: externalUrl ?? devUrl,
    viewport: { width: 1440, height: 900 },
    locale: "fr-FR",
    // Ex. : E2E_CHANNEL=msedge pour utiliser un navigateur déjà installé.
    channel: process.env.E2E_CHANNEL,
    trace: "retain-on-failure",
    actionTimeout: 15_000,
  },
  webServer: externalUrl ? undefined : {
    command: `node ./node_modules/vite/bin/vite.js --port ${port} --strictPort`,
    url: devUrl,
    // Si le port est pris par une autre application, définir E2E_PORT.
    reuseExistingServer: false,
  },
});
