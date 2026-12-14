/** Optional actual Chromium test; fake microphone WAV, no live credentials. */
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)(process.env.AURA_TEST_PLAYWRIGHT ?? "playwright");
const origin = process.env.AURA_TEST_URL || "https://127.0.0.1:5198";
const waveform = process.env.AURA_TEST_FAKE_MIC_WAV;
assert.ok(waveform, "AURA_TEST_FAKE_MIC_WAV is required");
const browser = await chromium.launch({
  executablePath: process.env.AURA_TEST_CHROMIUM,
  args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
    "--use-file-for-fake-audio-capture=" + waveform, "--disable-dev-shm-usage"],
});

try {
  const page = await browser.newPage({ ignoreHTTPSErrors: true, permissions: ["microphone"] });
  page.setDefaultTimeout(7500);
  await page.addInitScript(() => {
    const md = navigator.mediaDevices;
    const original = md.getUserMedia.bind(md);
    window.testTracks = [];
    md.getUserMedia = async constraints => {
      const stream = await original(constraints);
      window.testTracks.push(...stream.getTracks());
      return stream;
    };
  });

  const key = "aura-web-" + "x".repeat(43);
  const phrase = "Merhaba, bugün nasılsın?";
  const button = name => page.getByRole("button", { name, exact: true });
  const start = () => button("Mikrofonu başlat").click();
  const ready = () => button("Durdur ve yazıya çevir").waitFor();
  let requests = 0, allow = false, reject = false, stall = null;
  let resolveHold;
  let started;
  await page.route(url => url.origin === origin && url.pathname.startsWith("/chat/"), async route => {
    assert.equal(route.request().headers().authorization, "Bearer " + key);
    switch (new URL(route.request().url()).pathname) {
      case "/chat/voice/transcribe-status":
        return route.fulfill({ json: { available: true }, headers: { "X-AURA-Device-Microphone": "1" } });
      case "/chat/voice/transcribe": {
        assert.ok(allow, "Unexpected upload before an explicit conversion click");
        requests++;
        assert.equal(await page.evaluate(() => window.testTracks.every(track => track.readyState === "ended")), true);
        const wav = route.request().postDataBuffer();
        assert.equal(route.request().headers()["content-type"], "audio/wav");
        assert.equal(wav.toString("ascii", 0, 4), "RIFF");
        assert.equal(wav.readUInt32LE(24), 16000);
        assert.equal(wav.readUInt32LE(40), wav.length - 44);
        assert.ok(wav.length >= 3244 && wav.length <= 480044);
        if (stall) {
          started();
          await stall;
        }
        if (reject) return route.fulfill({ status: 503 });
        const cmd = process.env.AURA_TEST_NATIVE_WHISPER_COMMAND;
        const text = cmd ? execFileSync(cmd, [], { input: wav, encoding: "utf8", timeout: 20000 }).trim() : phrase;
        if (cmd) console.log("Actual local Whisper output:", text);
        return route.fulfill({ json: { text } });
      }
      default:
        throw new Error("Unexpected route before explicit chat Send");
    }
  });

  assert.equal((await page.goto(origin + "/cihaz")).status(), 200);
  const enterKey = () => page.getByLabel("Bu cihazın sohbet anahtarı").fill(key);
  const expand = async () => {
    const summary = page.getByText("WAV kaydını yazıya çevir", { exact: true });
    if (!await startVisible()) await summary.click();
  };
  const startVisible = () => button("Mikrofonu başlat").isVisible();
  await enterKey();
  await page.getByText("WAV kaydını yazıya çevir", { exact: true }).waitFor();
  await expand();

  await start(); await ready(); await page.waitForTimeout(300);
  await button("Kaydı iptal et").click();
  assert.equal(requests, 0);
  await start(); await ready(); await page.waitForTimeout(300);
  await button("Kaydı durdur").click();
  await page.getByText("Kayıt bu cihazda hazır. Yazıya çevir demeden yüklenmez.", { exact: true }).waitFor();
  assert.equal(requests, 0);
  await button("Yerel kaydı sil").click();

  await start(); await ready(); await page.waitForTimeout(300);
  allow = true; reject = true;
  await button("Durdur ve yazıya çevir").click();
  await page.getByText("Kayıt yazıya çevrilemedi. Henüz hiçbir mesaj gönderilmedi.", { exact: true }).waitFor();
  assert.equal(requests, 1);
  assert.equal(await button("Yazıya çevir").isEnabled(), true);
  await button("Durdur ve yazıya çevir").waitFor({ state: "hidden" });
  await button("Yazıya çevir").click();
  await page.getByText("Kayıt yazıya çevrilemedi. Henüz hiçbir mesaj gönderilmedi.", { exact: true }).waitFor();
  assert.equal(requests, 2);
  await page.reload();
  await enterKey();
  await page.getByText("WAV kaydını yazıya çevir", { exact: true }).waitFor();
  await expand();

  await start(); await ready(); await page.waitForTimeout(3450);
  reject = false;
  await button("Durdur ve yazıya çevir").click();
  const review = page.getByLabel("Yazıya çevrilen kayıt");
  await review.waitFor();
  assert.match(await review.inputValue(), /merhaba/i);
  assert.equal(await page.getByLabel("Mesajın").inputValue(), "");
  assert.equal(requests, 3);

  await page.reload();
  await enterKey();
  await page.getByText("WAV kaydını yazıya çevir", { exact: true }).waitFor();
  await expand();
  await start(); await ready(); await page.waitForTimeout(300);
  stall = new Promise(resolve => { resolveHold = resolve; });
  const inFlight = new Promise(resolve => { started = resolve; });
  await button("Durdur ve yazıya çevir").click();
  await inFlight;
  await page.getByLabel("Bu cihazın sohbet anahtarı").fill("");
  resolveHold();
  await page.getByText("WAV kaydını yazıya çevir", { exact: true }).waitFor({ state: "hidden" });
  assert.equal(await review.count(), 0);
  assert.equal(await page.getByLabel("Mesajın").inputValue(), "");
  assert.equal(requests, 4);
  console.log("Device microphone: local stop/cancel did not upload; one explicit stop-and-convert click; retry and credential reset fail safely; no chat submission");
} finally {
  await browser.close();
}
