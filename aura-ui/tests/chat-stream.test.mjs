import assert from "node:assert/strict";
import { once } from "node:events";
import http from "node:http";
import { after, test } from "node:test";
import { createServer } from "vite";

const vite = await createServer({ server: { middlewareMode: true }, appType: "custom" });
const { streamAssistantResponse } = await vite.ssrLoadModule("/src/api/client.ts");
const encoder = new TextEncoder();
const downstream = globalThis.fetch;
after(async () => { globalThis.fetch = downstream; await vite.close(); });
const terminal = JSON.stringify({ done: true, model: "core/decimal", finish_reason: "stop" }) + "\n";
const line = obj => JSON.stringify(obj) + "\n";
function staged() {
  let stream;
  let init;
  let openedPath;
  globalThis.fetch = async (path, options) => {
    init = options;
    openedPath = path;
    return new Response(new ReadableStream({
      start(controller) {
        stream = controller;
        options.signal.addEventListener("abort", () => controller.error(options.signal.reason), { once: true });
      },
    }), { headers: { "content-type": "application/x-ndjson" } });
  };
  return {
    add: value => stream.enqueue(typeof value === "string" ? encoder.encode(value) : value),
    close: () => stream.close(),
    init: () => ({ ...init, path: openedPath }),
  };
}

test("waiting and split Turkish deltas are visible before terminal commit", async () => {
  const mock = staged();
  let showed;
  const first = new Promise(resolve => { showed = resolve; });
  let waiting = 0;
  let committed = false;
  const pending = streamAssistantResponse("18 ve 24?", {
    history: [{ role: "user", content: "Önceki istek" }],
    taskEvidenceId: "test-task",
    signal: new AbortController().signal,
    onWaiting: () => { waiting++; },
    onDelta: showed,
  }).then(value => { committed = true; return value; });
  await Promise.resolve();
  mock.add(line({ status: "waiting" }));
  const bytes = encoder.encode(line({ delta: "Çıktı: 42" }));
  const turkish = bytes.indexOf(195);
  mock.add(bytes.slice(0, turkish + 1));
  mock.add(bytes.slice(turkish + 1));
  assert.equal(await first, "Çıktı: 42");
  assert.equal(waiting, 1);
  assert.equal(committed, false);
  assert.deepEqual(JSON.parse(mock.init().body), {
    message: "18 ve 24?", research_output: null,
    history: [{ role: "user", content: "Önceki istek" }], task_evidence_id: "test-task",
  });
  assert.equal(mock.init().path, "/api/assistant/respond/stream");
  mock.add(terminal);
  mock.close();
  assert.equal((await pending).text, "Çıktı: 42");
});

for (const [title, tail, kind] of [
  ["disconnect", "", "connection"],
  ["length", line({ done: true, model: "local", finish_reason: "length" }), "length"],
  ["unconfirmed", line({ done: true, model: "local", finish_reason: "unknown" }), "protocol"],
  ["extra frame after terminal", terminal + line({ delta: "late" }), "protocol"],
  ["provider failure", line({ error: "ollama_unavailable" }), "provider"],
]) {
  test(title + " never produces a committed reply", async () => {
    const mock = staged();
    let preview = "";
    const pending = streamAssistantResponse("yanıt", { signal: new AbortController().signal,
      onDelta: delta => { preview += delta; } });
    const check = assert.rejects(pending, error => error.kind === kind);
    await Promise.resolve();
    mock.add(line({ delta: "yarım" }) + tail);
    mock.close();
    await check;
    assert.equal(preview, "yarım");
  });
}

for (const kind of ["AbortError", "TimeoutError"]) {
  test(kind + " drops the incomplete turn", async () => {
    const mock = staged();
    let showed;
    const first = new Promise(resolve => { showed = resolve; });
    const controller = new AbortController();
    const pending = streamAssistantResponse("yanıt", { signal: controller.signal, onDelta: showed });
    const check = assert.rejects(pending, { name: kind });
    await Promise.resolve();
    mock.add(line({ delta: "yarım" }));
    await first;
    controller.abort(new DOMException("Test", kind));
    await check;
  });
}

test("real local TCP disconnect cannot silently finalize the partial response", async () => {
  const server = http.createServer((req, res) => {
    req.resume();
    req.once("end", () => {
      res.writeHead(200, { "content-type": "application/x-ndjson" });
      res.write(line({ delta: "Geçici" }));
    });
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  globalThis.fetch = (url, opts) => downstream(`http://127.0.0.1:${server.address().port}${url}`, opts);
  try {
    let showed;
    const first = new Promise(resolve => { showed = resolve; });
    const pending = streamAssistantResponse("yanıt", { signal: AbortSignal.timeout(3000), onDelta: showed });
    const check = assert.rejects(pending, { kind: "connection" });
    assert.equal(await first, "Geçici");
    server.closeAllConnections();
    await check;
  } finally { await new Promise(resolve => server.close(resolve)); }
});
