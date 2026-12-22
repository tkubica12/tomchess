/// <reference types="vitest/config" />
import { defineConfig, loadEnv, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import { VitePWA } from "vite-plugin-pwa";
// The release version (CI checks it against the repository's VERSION file), built into the bundle for About.
import pkg from "./package.json" with { type: "json" };

const LOCAL_API = "http://localhost:8000";

function apiOrigin(apiBase: string): string {
  return new URL(apiBase).origin;
}

/**
 * Static Web Apps reads staticwebapp.config.json from the build output. It is generated
 * here so the Content-Security-Policy always names the API origin the bundle talks to.
 */
function staticWebAppConfig(apiBase: string): Plugin {
  const csp = [
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self'",
    `connect-src 'self' ${apiOrigin(apiBase)}`,
    "manifest-src 'self'",
    "worker-src 'self'",
    "frame-ancestors 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "object-src 'none'",
  ].join("; ");
  const config = {
    navigationFallback: {
      rewrite: "/index.html",
      exclude: ["/assets/*", "/*.{png,svg,ico,webmanifest,js,css,woff2,txt,json}"],
    },
    routes: [
      { route: "/sw.js", headers: { "Cache-Control": "no-cache" } },
      { route: "/index.html", headers: { "Cache-Control": "no-cache" } },
      { route: "/assets/*", headers: { "Cache-Control": "public, max-age=31536000, immutable" } },
    ],
    mimeTypes: { ".webmanifest": "application/manifest+json" },
    globalHeaders: {
      "Content-Security-Policy": csp,
      "X-Content-Type-Options": "nosniff",
      "Referrer-Policy": "strict-origin-when-cross-origin",
      "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    },
  };
  return {
    name: "tomchess-static-web-app-config",
    apply: "build",
    generateBundle() {
      this.emitFile({
        type: "asset",
        fileName: "staticwebapp.config.json",
        source: JSON.stringify(config, null, 2) + "\n",
      });
    },
  };
}

const MANIFEST = {
  id: "/",
  name: "TomChess",
  short_name: "TomChess",
  description: "Šachy proti lidsky hrajícímu soupeři, rozbor partií a trénink.",
  lang: "cs",
  dir: "ltr" as const,
  start_url: "/",
  scope: "/",
  display: "standalone" as const,
  orientation: "any" as const,
  background_color: "#111418",
  theme_color: "#111418",
  categories: ["games", "education"],
  icons: [
    { src: "pwa-64x64.png", sizes: "64x64", type: "image/png" },
    { src: "pwa-192x192.png", sizes: "192x192", type: "image/png" },
    { src: "pwa-512x512.png", sizes: "512x512", type: "image/png" },
    { src: "maskable-icon-512x512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
  ],
};

/** The same app in English; the client points <link rel="manifest"> here for an English account. */
function englishManifest(): Plugin {
  const manifest = {
    ...MANIFEST,
    description: "Chess against a human-like opponent, game reviews and training.",
    lang: "en",
  };
  return {
    name: "tomchess-english-manifest",
    apply: "build",
    generateBundle() {
      this.emitFile({
        type: "asset",
        fileName: "manifest-en.webmanifest",
        source: JSON.stringify(manifest) + "\n",
      });
    },
  };
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "VITE_");
  const apiBase = env.VITE_API_BASE || LOCAL_API;
  return {
    define: { __APP_VERSION__: JSON.stringify(pkg.version) },
    plugins: [
      react(),
      staticWebAppConfig(apiBase),
      englishManifest(),
      VitePWA({
        registerType: "prompt",
        injectRegister: false,
        includeAssets: ["favicon.svg", "apple-touch-icon-180x180.png"],
        manifest: MANIFEST,
        workbox: {
          globPatterns: ["**/*.{js,css,html,svg,png,woff2}"],
          navigateFallback: "/index.html",
          cleanupOutdatedCaches: true,
        },
      }),
    ],
    server: { port: 5173, strictPort: true },
    preview: { port: 5173, strictPort: true },
    build: { target: "es2022", sourcemap: true },
    test: {
      environment: "jsdom",
      include: ["src/**/*.test.ts", "src/**/*.test.tsx"],
    },
  };
});
