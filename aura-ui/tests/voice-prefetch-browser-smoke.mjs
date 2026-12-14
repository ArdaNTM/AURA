/** Compare the real AURA browser path with identical synthetic replies and WAV fixtures. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)("playwright");
const origin = process.env.AURA_TEST_URL || "http://127.0.0.1:5198";
const lookahead = process.env.AURA_EXPECT_LOOKAHEAD !== "0";
const segments = ["Merhaba", "İkinci", "Üçüncü"].map(prefix =>
  prefix + " " + "örnek ".repeat(47).trim() + ".");
const wav = (() => {
  const rate = 24_000, frames = 7680;
  const data = Buffer.alloc(44 + frames * 2);
  data.write("RIFF", 0); data.writeUInt32LE(data.length - 8, 4); data.write("WAVEfmt ", 8);
  data.writeUInt32LE(16, 16); data.writeUInt16LE(1, 20); data.writeUInt16LE(1, 22);
  data.writeUInt32LE(rate, 24); data.writeUInt32LE(rate * 2, 28);
  data.writeUInt16LE(2, 32); data.writeUInt16LE(16, 34); data.write("data", 36);
  data.writeUInt32LE(frames * 2, 40);
  for (let i = 0; i < frames; i++) data.writeInt16LE(Math.round(4000 * Math.sin(i / 12)), 44 + i * 2);
  return data.toString("base64");
})();
const browser = await chromium.launch({
  executablePath: process.env.AURA_TEST_CHROMIUM,
  args: ["--autoplay-policy=no-user-gesture-required"],
});
try {
  for (const delay of [90, 170]) {
    const page = await browser.newPage();
    page.setDefaultTimeout(7500);
    const synthesis = [];
    await page.route(url => url.origin === origin && url.pathname.startsWith("/api/"), async route => {
      const path = new URL(route.request().url()).pathname;
    if (path === "/api/assistant/respond/stream") return route.fulfill({ status: 404 });
      if (path === "/api/tasks/plan") return route.fulfill({ json: { resource_scope: "local-assistant", steps: [] } });
      if (path === "/api/assistant/respond") {
        return route.fulfill({ json: { assistant_reply: segments.join(" "), model: "fixture", degraded: false } });
      }
      if (path === "/api/speech/synthesize") {
        synthesis.push(route.request().postDataJSON().text);
        await new Promise(resolve => setTimeout(resolve, delay));
        return route.fulfill({ json: { audio_base64: wav, mime_type: "audio/wav" } }).catch(() => undefined);
      }
      return route.fulfill({ status: 503, json: { detail: "Not used by this fixture" } });
    });
    await page.addInitScript(() => {
      const start = AudioBufferSourceNode.prototype.start;
      window.fixtureAudio = { starts: [], ends: [], tts: [] };
      AudioBufferSourceNode.prototype.start = function (...args) {
        window.fixtureAudio.starts.push(performance.now());
        this.addEventListener("ended", () => window.fixtureAudio.ends.push(performance.now()), { once: true });
        return start.apply(this, args);
      };
      const fetchInner = window.fetch.bind(window);
      window.fetch = (input, init) => {
        if (String(input) === "/api/speech/synthesize") window.fixtureAudio.tts.push(performance.now());
        return fetchInner(input, init);
      };
    });
    assert.equal((await page.goto(origin)).status(), 200);
    await page.getByText("Yazarak devam et", { exact: true }).click();
    await page.getByLabel("AURA komutu").fill("Bana günaydın de");
    await page.getByRole("button", { name: "Gönder", exact: true }).click();
    await page.waitForFunction(() => window.fixtureAudio.ends.length === 3);
    const { starts, ends, tts } = await page.evaluate(() => window.fixtureAudio);
    assert.deepEqual(synthesis, segments);
    assert.equal(tts.length, 3);
    assert.ok(tts[0] < starts[0], JSON.stringify({ starts, tts }));
    for (let i = 1; i < starts.length; i++) {
      assert.ok(starts[i] >= ends[i - 1], "playback still cannot overlap");
      if (lookahead) assert.ok(tts[i] >= starts[i - 1] && tts[i] < ends[i - 1], "one next synthesis must overlap");
      else assert.ok(tts[i] >= ends[i - 1] - 8, "baseline must wait to request next segment");
    }
    const gaps = starts.slice(1).map((value, i) => Math.round(value - ends[i]));
    console.log(JSON.stringify({ kind: "synthetic_wav_ui", lookahead, delay, gaps,
      firstFromTts: Math.round(starts[0] - tts[0]), elapsed: Math.round(ends[2] - tts[0]),
    }));
    await page.close();
  }
} finally {
  await browser.close();
}
