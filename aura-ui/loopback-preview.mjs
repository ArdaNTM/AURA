// Dev, preview and installed candidates share one authorization transport.
export function localLoopbackOptions(uiPort, corePort, bearerToken) {
  for (const [name, port] of [["AURA_CORE_PORT", corePort], ["AURA_UI_PORT", uiPort]]) {
    if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error(`Invalid ${name}`);
  }
  const proxyTarget = `http://127.0.0.1:${corePort}`;
  const allowedOrigin = `http://127.0.0.1:${uiPort}`;

  function governedProxy(stream = false) {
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

  function installLoopbackGuard(server) {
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
    proxy,
    guard: {
      name: "aura-loopback-api-guard",
      configureServer: installLoopbackGuard,
      configurePreviewServer: installLoopbackGuard,
    },
  };
}
