import { defineConfig, loadEnv, type ProxyOptions } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { auraLocalHandRuntime } from "./hand-runtime/plugin.mjs";

// Only the local Vite proxy sees this secret; never use VITE_ variables,
// never send it to the browser, and never weaken Core's bearer validation.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const corePort = Number(process.env.AURA_CORE_PORT || env.AURA_CORE_PORT || "8000");
  const uiPort = Number(process.env.AURA_UI_PORT || env.AURA_UI_PORT || "5173");
  for (const [name, port] of [["AURA_CORE_PORT", corePort], ["AURA_UI_PORT", uiPort]] as const) {
    if (!Number.isInteger(port) || port < 1 || port > 65535) {
      throw new Error(`Invalid ${name}`);
    }
  }
  const proxyTarget = `http://127.0.0.1:${corePort}`;
  const allowedOrigin = `http://127.0.0.1:${uiPort}`;
  const bearerToken = process.env.AURA_API_BEARER_TOKEN || "";

  function governedProxy(stream = false): ProxyOptions {
    return {
      target: proxyTarget,
      changeOrigin: true,
      configure: (proxyServer) => {
        proxyServer.on("proxyReq", (proxyReq) => {
          proxyReq.removeHeader("authorization");
          if (bearerToken) {
            proxyReq.setHeader("authorization", `Bearer ${bearerToken}`);
          }
        });
        if (stream) {
          proxyServer.on("proxyRes", (_proxyResponse, request, response) => {
            if (request.url?.startsWith("/api/events/stream")) {
              setImmediate(() => {
                if (!response.headersSent) response.flushHeaders();
              });
            }
          });
        }
      },
    };
  }

  const proxy = {
    // SSE connection is public only to the local app; the Kernel EventBus
    // still applies its own allowlist.
    "/api/events/stream": governedProxy(true),
    "/api/jarvis/iot/events": { target: proxyTarget, ws: true, changeOrigin: true },
    "/api": governedProxy(),
    // WebSocket uses its short-lived Core ticket, never a browser bearer.
    "/ws/tasks": { target: proxyTarget, ws: true, changeOrigin: true },
    "/v1": governedProxy(),
    "/health": governedProxy(),
    "/live": governedProxy(),
    "/ready": governedProxy(),
    "/metrics": governedProxy(),
  };

  function installLoopbackGuard(server: import("vite").ViteDevServer | import("vite").PreviewServer) {
    server.middlewares.use((req, res, next) => {
      // Do not let another local website or DNS rebinding use the
      // privileged proxy. Header checks never replace Core auth.
      const host = req.headers.host;
      const origin = req.headers.origin;
      const fetchSite = req.headers["sec-fetch-site"];
      if (host !== `127.0.0.1:${uiPort}` ||
          (origin && origin !== allowedOrigin) ||
          fetchSite === "cross-site") {
        res.statusCode = 403;
        res.end("AURA local application origin required");
        return;
      }
      next();
    });
  }

  return {
    plugins: [
      react(),
      tailwindcss(),
      auraLocalHandRuntime(uiPort, process.env.AURA_HAND_WORKER_ASSET_DIR),
      {
        name: "aura-loopback-api-guard",
        configureServer: installLoopbackGuard,
        configurePreviewServer: installLoopbackGuard,
      },
    ],
    build: {
      rolldownOptions: {
        output: {
          codeSplitting: {
            groups: [
              {
                name: "react-vendor",
                test: /node_modules[\\/](?:react|react-dom|scheduler)[\\/]/,
                priority: 30,
                maxSize: 400_000,
              },
              {
                name: "three-vendor",
                test: /node_modules[\\/]three[\\/]/,
                priority: 20,
                maxSize: 400_000,
              },
            ],
          },
        },
      },
    },
    server: {
      host: "127.0.0.1",
      port: uiPort,
      strictPort: true,
      proxy,
    },
    preview: {
      host: "127.0.0.1",
      port: uiPort,
      strictPort: true,
      proxy,
    },
  };
});
