import { defineConfig, loadEnv } from "vite";
import { localLoopbackOptions } from "./loopback-preview.mjs";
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
  const { proxy, guard } = localLoopbackOptions(uiPort, corePort, process.env.AURA_API_BEARER_TOKEN || "");
  return {
    plugins: [
      react(),
      tailwindcss(),
      auraLocalHandRuntime(uiPort, process.env.AURA_HAND_WORKER_ASSET_DIR),
      guard,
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
