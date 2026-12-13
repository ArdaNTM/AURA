/** Optional actual Chromium test using only a seeded public WAV and disposable credentials. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)(process.env.AURA_TEST_PLAYWRIGHT ?? "playwright");
const origin = process.env.AURA_TEST_URL || "https://127.0.0.1:5198";
const waveform = process.env.AURA_TEST_FAKE_MIC_WAV;
assert.ok(waveform, "AURA_TEST_FAKE_MIC_WAV is required");
const browser = await chromium.launch({
  executablePath: process.env.AURA_TEST_CHROMIUM,
  args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
    "--use-file-for-fake-audio-capture=" + waveform, "--disable-dev-shm-usage", "--disable-gpu"],
});

try {
  const page = await browser.newPage({ ignoreHTTPSErrors: true, permissions: ["microphone"] });
  page.setDefaultTimeout(15000);
  await page.addInitScript(() => {
    const devices = navigator.mediaDevices, get = devices.getUserMedia.bind(devices);
    window.testTracks = [];
    devices.getUserMedia = async constraints => {
      const stream = await get(constraints);
      window.testTracks.push(...stream.getTracks());
      return stream;
    };
  });

  const key = "aura-web-" + "x".repeat(43);
  const started = Date.now();
  const button = name => page.getByRole("button", { name, exact: true });
  const halted = page.getByText("Duraklama algılandı. Mikrofon kapalı; kayıt yalnızca bu cihazda.", { exact: true });
  const phrase = "Türkiye’nin başkenti neresi?";
  let allow = false, uploads = 0, conversations = 0;
  await page.route(url => url.origin === origin && url.pathname.startsWith("/chat/"), async route => {
    assert.equal(route.request().headers().authorization, "Bearer " + key);
    switch (new URL(route.request().url()).pathname) {
      case "/chat/voice/transcribe-status":
        return route.fulfill({ json: { available: true }, headers: { "X-AURA-Device-Microphone": "1" } });
      case "/chat/voice/transcribe": {
        assert.ok(allow, "Unexpected upload before explicit conversion");
        uploads++;
        assert.equal(await page.evaluate(() => window.testTracks.every(track => track.readyState === "ended")), true);
        const wav = route.request().postDataBuffer();
        assert.equal(wav.toString("ascii", 0, 4), "RIFF");
        assert.equal(wav.readUInt32LE(24), 16000);
        const length = (wav.length - 44) / 32000;
        assert.ok(length >= 3 && length < 7, "expected end in padded pause: " + length);
        console.log("Acoustic capture:", length, "seconds of canonical PCM");
        return route.fulfill({ json: { text: phrase } });
      }
      default:
        conversations++;
        return route.fulfill({ status: 403 });
    }
  });

  assert.equal((await page.goto(origin + "/cihaz")).status(), 200);
  const enterKey = () => page.getByLabel("Bu cihazın sohbet anahtarı").fill(key);
  await enterKey();
  await page.getByText("WAV kaydını yazıya çevir", { exact: true }).click();
  await page.getByLabel("Tek adımda sesli sohbet").check();
  await button("Bir kez dinle").click();
  await page.getByText("Mikrofon açık. Duraklayınca kapanacak; ses bu cihazda kalacak.", { exact: true }).waitFor();
  assert.equal(await button("Kaydı sohbete gönder").count(), 0);
  assert.equal(await button("Durdur ve yazıya çevir").count(), 0);
  await halted.waitFor();
  assert.equal(await page.evaluate(() => window.testTracks.length === 1 &&
    window.testTracks.every(track => track.readyState === "ended")), true);
  assert.equal(uploads, 0);
  allow = true;
  await button("Yazıya çevir").click();
  await page.getByLabel("Yazıya çevrilen kayıt").waitFor();
  assert.equal(await page.getByLabel("Yazıya çevrilen kayıt").inputValue(), phrase);
  assert.equal(await page.getByLabel("Mesajın").inputValue(), "");
  assert.equal(uploads, 1);
  assert.equal(conversations, 0);
  console.log("PASS: explicit one-shot closed the real track before upload, voice opt-in did not bypass review, no chat request.", Date.now() - started, "ms");
} finally {
  await browser.close();
}
