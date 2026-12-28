import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const port = process.env.PLAK_PORT ?? "4888";
const target = `http://127.0.0.1:${port}`;

// Il demone accetta solo richieste da sé stesso: in sviluppo il proxy presenta l'origine giusta.
const proxy = {
  "/api": { target, changeOrigin: true, headers: { origin: target } },
  "/ws": { target, ws: true, changeOrigin: true, rewriteWsOrigin: true },
};

export default defineConfig({
  plugins: [react()],
  server: { host: "127.0.0.1", port: Number(process.env.PLAK_WEB_PORT ?? 5188), strictPort: true, proxy },
  preview: { host: "127.0.0.1", port: Number(process.env.PLAK_WEB_PORT ?? 5188), strictPort: true, proxy },
  build: { target: "esnext", assetsInlineLimit: 0, sourcemap: false },
  worker: { format: "es" },
});
