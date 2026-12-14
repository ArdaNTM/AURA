/** Chromium seeded microphone: one-shot opt-in review, cancellation and credential rotation. */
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
  page.setDefaultTimeout(20000);
  await page.addInitScript(() => {
    const devices = navigator.mediaDevices, get = devices.getUserMedia.bind(devices);
    window.testTracks = [];
    devices.getUserMedia = async constraints => {
      const stream = await get(constraints);
      window.testTracks.push(...stream.getTracks());
      return stream;
    };
  });

  const baseKey = "aura-web-" + "x".repeat(43), nextKey = "aura-web-" + "y".repeat(43);
  const button = name => page.getByRole("button", { name, exact: true });
  const enable = "Dinle ve incelemeye hazırla";
  const recordBadge = "Mikrofon açık. Duraklamadan sonra yalnız bu kayıt yazıya çevrilecek.";
  const phrase = "Türkiye’nin başkenti neresi?";
  let uploads = 0, conversations = 0, hold;
  let enteredLate;
  const lateUpload = new Promise(resolve => { enteredLate = resolve; });
  await page.route(url => url.origin === origin && url.pathname.startsWith("/chat/"), async route => {
    const request = route.request();
    switch (new URL(request.url()).pathname) {
      case "/chat/voice/transcribe-status":
        assert.ok([baseKey, nextKey].some(k => request.headers().authorization === "Bearer " + k));
        return route.fulfill({ json: { available: true }, headers: { "X-AURA-Device-Microphone": "1" } });
      case "/chat/voice/transcribe": {
        assert.equal(request.headers().authorization, "Bearer " + baseKey);
        assert.equal(request.headers()["x-aura-whisper-terms"], undefined);
        uploads++;
        assert.equal(await page.evaluate(() => window.testTracks.every(track => track.readyState === "ended")), true);
        const wav = request.postDataBuffer();
        assert.equal(wav.toString("ascii", 0, 4), "RIFF");
        assert.equal(wav.readUInt32LE(24), 16000);
        const length = (wav.length - 44) / 32000;
        assert.ok(length >= 3 && length < 7, "expected end in padded pause: " + length);
        if (uploads === 2) {
          await new Promise(resolve => { hold = resolve; enteredLate(); });
        }
        try { await route.fulfill({ json: { text: phrase } }); }
        catch (error) { if (uploads !== 2) throw error; }
        return;
      }
      default:
        conversations++;
        return route.fulfill({ status: 403 });
    }
  });

  assert.equal((await page.goto(origin + "/cihaz")).status(), 200);
  const credential = page.getByLabel("Bu cihazın sohbet anahtarı");
  await credential.fill(baseKey);
  const summary = page.getByText("WAV kaydını yazıya çevir", { exact: true });
  await summary.click();
  await page.getByLabel("Tek adımda sesli sohbet").check();
  await button(enable).click();
  await page.getByText(recordBadge, { exact: true }).waitFor();
  assert.equal(uploads, 0, "capture must finish before transfer");
  assert.equal(await button("Kaydı sohbete gönder").count(), 0);
  assert.equal(await button("Durdur ve incelemeye hazırla").count(), 1);
  const review = page.getByLabel("Yazıya çevrilen kayıt");
  await review.waitFor();
  assert.equal(await review.inputValue(), phrase);
  assert.equal(await page.getByLabel("Mesajın").inputValue(), "");
  assert.equal(await page.getByRole("region", { name: "Ses kaydından metni düzelt" }).count(), 0, "drop WAV");
  assert.equal(uploads, 1);
  assert.equal(conversations, 0);
  assert.equal(await page.evaluate(() => window.testTracks.length), 1, "no rearm");
  await button("Dönüştürülen metni sil").click();
  await button(enable).click();
  await page.getByText(recordBadge, { exact: true }).waitFor();
  await summary.click();
  await page.waitForFunction(() => window.testTracks.every(track => track.readyState === "ended"));
  assert.equal(uploads, 1, "closing before endpoint must not upload");
  await summary.click();
  await button(enable).click();
  await lateUpload;
  await credential.fill(nextKey);
  hold();
  await summary.waitFor();
  if (!await summary.evaluate(el => el.parentElement.open)) await summary.click();
  await button(enable).waitFor();
  assert.equal(await review.count(), 0, "old response cannot reach new account's review");
  assert.equal(conversations, 0);
  assert.equal(await page.evaluate(() => window.testTracks.length), 3);
  assert.deepEqual(await page.evaluate(() => [localStorage.length, sessionStorage.length]), [0, 0]);
  console.log("PASS: explicit one-turn silence-to-review, no chat or retry audio, close aborts before upload, rekey drops late reply.");
} finally {
  await browser.close();
}
