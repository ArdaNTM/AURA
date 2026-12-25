import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, realpath, stat } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import electron from "electron";
import { preview } from "vite";

const root = fileURLToPath(new URL("../", import.meta.url));

async function start() {
  const [profileParent, uiPortArg, corePortArg] = process.argv.slice(2);
  const uiPort = Number(uiPortArg);
  const corePort = Number(corePortArg);
  if (!profileParent || !path.isAbsolute(profileParent) ||
      ![uiPort, corePort].every(port => Number.isInteger(port) && port > 1023 && port < 65536) ||
      uiPort === corePort || !process.env.AURA_API_BEARER_TOKEN) {
    throw new Error("Expected an absolute candidate directory, distinct UI/Core ports and an isolated Core bearer in the environment.");
  }
  await stat(path.join(root, "dist", "index.html"));
  await mkdir(profileParent, { recursive: true });
  const profile = await mkdtemp(path.join(await realpath(profileParent), "aura-candidate-"));
  await mkdir(path.join(profile, "session"));
  process.env.AURA_CORE_PORT = String(corePort);
  process.env.AURA_UI_PORT = String(uiPort);
  const server = await preview({
    root,
    configFile: path.join(root, "vite.config.ts"),
    preview: { host: "127.0.0.1", port: uiPort, strictPort: true },
  });
  const env = {
    ...process.env,
    AURA_DESKTOP_MODE: "windows-candidate",
    AURA_UI_RECOVERY: "0",
    AURA_HUD_MODE: "0",
    AURA_CANDIDATE_PROFILE: profile,
  };
  delete env.AURA_API_BEARER_TOKEN;
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;
  try {
    const child = spawn(electron, [root], { cwd: root, env, stdio: "inherit", windowsHide: true });
    const onSignal = () => child.kill();
    process.once("SIGINT", onSignal);
    process.once("SIGTERM", onSignal);
    try {
      const [code] = await once(child, "exit");
      process.exitCode = code ?? 1;
    } finally {
      process.off("SIGINT", onSignal);
      process.off("SIGTERM", onSignal);
    }
  } finally {
    server.httpServer.closeAllConnections();
    await new Promise(resolve => server.httpServer.close(resolve));
  }
}

start().catch(error => {
  console.error(error instanceof Error ? error.message : "AURA candidate could not be started.");
  process.exitCode = 1;
});
