/** Optional actual Chromium/Web Audio fixture. Requires Playwright and installed Chromium. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire, stripTypeScriptTypes } from "node:module";
const { chromium } = createRequire(import.meta.url)("playwright");

const executablePath = process.env.AURA_TEST_CHROMIUM;
const browser = await chromium.launch({
  executablePath,
  headless: true,
  args: ["--autoplay-policy=no-user-gesture-required"],
});
try {
  const page = await browser.newPage();
  const origin = "http://127.0.0.1:39137";
  await page.route(origin + "/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/") {
      await route.fulfill({ contentType: "text/html", body: "<!doctype html><title>AURA Web Audio fixture</title>" });
    } else if (path === "/orderedAudioPlayback.ts" || path === "/audioSpectrum.ts") {
      const file = new URL("../src/voice" + path, import.meta.url);
      await route.fulfill({
        contentType: "text/javascript",
        body: stripTypeScriptTypes(readFileSync(file, "utf8")),
      });
    } else {
      await route.abort();
    }
  });
  await page.goto(origin);
  const proof = await page.evaluate(async () => {
    const { OrderedAudioPlayback } = await import("/orderedAudioPlayback.ts");
    const playback = new OrderedAudioPlayback();
    function fixture(hasTone) {
      const rate = 24000, frames = rate * 0.6;
      const buffer = new ArrayBuffer(44 + frames * 2);
      const view = new DataView(buffer);
      const label = (at, text) => [...text].forEach((ch, index) => view.setUint8(at + index, ch.charCodeAt(0)));
      const u16 = (at, value) => view.setUint16(at, value, true);
      const u32 = (at, value) => view.setUint32(at, value, true);
      label(0, "RIFF"); u32(4, buffer.byteLength - 8); label(8, "WAVE");
      label(12, "fmt "); u32(16, 16); u16(20, 1); u16(22, 1);
      u32(24, rate); u32(28, rate * 2); u16(32, 2); u16(34, 16);
      label(36, "data"); u32(40, frames * 2);
      if (hasTone) for (let frame = rate * 0.2; frame < frames; frame++) {
        view.setInt16(44 + 2 * frame, Math.round(5000 * Math.sin(2 * Math.PI * 440 * frame / rate)), true);
      }
      return new Blob([buffer], { type: "audio/wav" });
    }
    const observed = [];
    let started;
    await playback.enqueue(fixture(true), () => { started = performance.now(); },
      1, () => observed.push(performance.now() - started));
    let silentSamples = 0;
    await playback.enqueue(fixture(false), undefined, 1, () => { silentSamples++; });
    let cancelledSamples = 0;
    let scheduled;
    const began = new Promise(resolve => { scheduled = resolve; });
    const cancelled = playback.enqueue(fixture(true), scheduled, 1, () => { cancelledSamples++; });
    await began;
    playback.cancel();
    await cancelled;
    await playback.close();
    return { observed, silentSamples, cancelledSamples };
  });
  assert.equal(proof.observed.length, 1);
  // Leading 200ms silence must not be reported as a response start.
  assert.ok(proof.observed[0] >= 130 && proof.observed[0] < 600, JSON.stringify(proof));
  assert.equal(proof.silentSamples, 0);
  assert.equal(proof.cancelledSamples, 0);
  console.log(JSON.stringify({ kind: "browser_audio_proxy_fixture", ...proof }));
} finally {
  await browser.close();
}
