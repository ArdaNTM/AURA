/** Optional actual Chromium test of the device chat controls, using loopback HTTPS response fixtures. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)(process.env.AURA_TEST_PLAYWRIGHT ?? "playwright");
const origin = process.env.AURA_TEST_URL || "https://127.0.0.1:5198";
const browser = await chromium.launch({ executablePath: process.env.AURA_TEST_CHROMIUM });
try {
  const page = await browser.newPage({ ignoreHTTPSErrors: true, viewport: { width: 390, height: 844 } });
  page.setDefaultTimeout(7500);
  await page.addInitScript(() => {
    const realPlay = HTMLMediaElement.prototype.play;
    window.testPlay = { calls: 0, denyOnce: false };
    HTMLMediaElement.prototype.play = function () {
      window.testPlay.calls++;
      if (window.testPlay.denyOnce) {
        window.testPlay.denyOnce = false;
        return Promise.reject(new DOMException("Test autoplay policy", "NotAllowedError"));
      }
      return realPlay.call(this);
    };
  });

  // Canonical two-second PCM WAV for the real browser player.
  const testWav = Buffer.alloc(64044);
  testWav.write("RIFF", 0); testWav.writeUInt32LE(testWav.length - 8, 4);
  testWav.write("WAVEfmt ", 8); testWav.writeUInt32LE(16, 16);
  testWav.writeUInt16LE(1, 20); testWav.writeUInt16LE(1, 22);
  testWav.writeUInt32LE(16000, 24); testWav.writeUInt32LE(32000, 28);
  testWav.writeUInt16LE(2, 32); testWav.writeUInt16LE(16, 34);
  testWav.write("data", 36); testWav.writeUInt32LE(64000, 40);
  const key = "aura-web-" + "x".repeat(43);
  const syntheses = [];
  let replies = 0, statusCalls = 0, completionGate = null, forcedStatus = 200;
  await page.route(url => url.origin === origin && url.pathname.startsWith("/chat/"), async route => {
    assert.equal(route.request().headers().authorization, "Bearer " + key);
    switch (new URL(route.request().url()).pathname) {
      case "/chat/voice/transcribe-status":
        return route.fulfill({ status: 404 });
      case "/chat/reply": {
        const { message } = route.request().postDataJSON();
        replies++;
        if (completionGate) await completionGate;
        const termination = message === "Eksik" ? { error: "response_truncated" } : { done: true };
        return route.fulfill({ contentType: "application/x-ndjson",
          body: [ { delta: "Yanıt: " + message }, termination ].map(value => JSON.stringify(value)).join("\n") + "\n" });
      }
      case "/chat/voice/status":
        statusCalls++;
        return route.fulfill({ status: forcedStatus, json: { available: true } });
      case "/chat/voice/synthesize":
        syntheses.push(route.request().postDataJSON());
        return route.fulfill({ contentType: "audio/wav", body: testWav });
      default:
        throw new Error("Unexpected device route");
    }
  });

  assert.equal((await page.goto(origin + "/cihaz")).status(), 200);
  const toggler = page.getByRole("checkbox", { name: /Yeni yanıtları sesli oku/ });
  const button = name => page.getByRole("button", { name, exact: true });
  const composer = page.getByLabel("Mesajın");
  const enterKey = () => page.getByLabel("Bu cihazın sohbet anahtarı").fill(key);
  const send = async text => { await composer.fill(text); await button("Gönder").click(); };
  const rendered = text => page.getByText("AURA: Yanıt: " + text, { exact: true });

  await enterKey();
  assert.equal(await toggler.isChecked(), false);
  await send("Varsayılan");
  await button("Yanıtı dinle").waitFor();
  assert.deepEqual(syntheses, []);
  await toggler.check();
  assert.deepEqual(syntheses, []); // An old completed reply is never read upon opt-in.
  await page.evaluate(() => { window.testPlay.denyOnce = true; });
  await send("Sesli");
  await button("Sesi başlat").waitFor();
  assert.deepEqual(syntheses, [{ text: "Yanıt: Sesli" }]);
  await button("Sesi başlat").click();
  await page.getByText("Yanıt sesli okunuyor.", { exact: true }).waitFor();
  await button("Sesi durdur").click();
  await button("Yanıtı dinle").waitFor();
  assert.equal(await page.evaluate(() => window.testPlay.calls), 2);

  let finish;
  completionGate = new Promise(resolve => { finish = resolve; });
  await send("Vazgeçilen");
  await toggler.uncheck();
  await toggler.check();
  finish();
  completionGate = null;
  await rendered("Vazgeçilen").waitFor();
  await button("Yanıtı dinle").waitFor();
  assert.equal(syntheses.length, 1); // Does not silently reinstate consent for the pending turn.

  await send("Eksik");
  await page.getByText("Yanıt modelin çıktı sınırında kesildi.", { exact: true }).waitFor();
  assert.equal(syntheses.length, 1);
  forcedStatus = 401;
  await send("İptal edilen");
  await rendered("İptal edilen").waitFor();
  await page.waitForFunction(() => !document.querySelector('input[type="checkbox"]').checked);
  assert.equal(syntheses.length, 1);
  assert.equal(replies, 5);
  assert.equal(statusCalls, 4);

  await page.reload();
  assert.equal(await toggler.isChecked(), false);
  assert.equal(await page.getByLabel("Bu cihazın sohbet anahtarı").inputValue(), "");
  assert.equal(await page.evaluate(() => localStorage.length + sessionStorage.length), 0);
  console.log("Device auto-read: default off, exact new reply, live auth, playback fallback and stop, consent races, truncated response and reload");
} finally {
  await browser.close();
}
