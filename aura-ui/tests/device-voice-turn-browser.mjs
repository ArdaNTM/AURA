/** Optional HTTPS/Chromium fixture for an explicitly submitted voice turn. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { execFileSync } from "node:child_process";

const { chromium } = createRequire(import.meta.url)(process.env.AURA_TEST_PLAYWRIGHT ?? "playwright");
const origin = process.env.AURA_TEST_URL || "https://127.0.0.1:5198";
const waveform = process.env.AURA_TEST_FAKE_MIC_WAV;
assert.ok(waveform, "AURA_TEST_FAKE_MIC_WAV is required");
const browser = await chromium.launch({
  executablePath: process.env.AURA_TEST_CHROMIUM,
  args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
    "--use-file-for-fake-audio-capture=" + waveform, "--autoplay-policy=no-user-gesture-required",
    "--disable-dev-shm-usage", "--disable-gpu"],
});

function wavReply() {
  const hz = 22050, bytes = 2 * hz / 2;
  const wav = Buffer.alloc(44 + bytes);
  wav.write("RIFF", 0); wav.writeUInt32LE(36 + bytes, 4); wav.write("WAVEfmt ", 8);
  wav.writeUInt32LE(16, 16); wav.writeUInt16LE(1, 20); wav.writeUInt16LE(1, 22);
  wav.writeUInt32LE(hz, 24); wav.writeUInt32LE(hz * 2, 28); wav.writeUInt16LE(2, 32);
  wav.writeUInt16LE(16, 34); wav.write("data", 36); wav.writeUInt32LE(bytes, 40);
  return wav;
}

try {
  const page = await browser.newPage({ ignoreHTTPSErrors: true, permissions: ["microphone"] });
  page.setDefaultTimeout(18000);
  await page.addInitScript(() => {
    const md = navigator.mediaDevices;
    const original = md.getUserMedia.bind(md);
    window.testTracks = [];
    md.getUserMedia = async constraints => {
      const stream = await original(constraints);
      window.testTracks.push(...stream.getTracks());
      return stream;
    };
    const play = HTMLMediaElement.prototype.play;
    window.testPlayback = 0;
    HTMLMediaElement.prototype.play = function (...args) {
      this.addEventListener("playing", () => { window.testPlayback++; }, { once: true });
      return play.apply(this, args);
    };
  });

  const key = "aura-web-" + "x".repeat(43), secondKey = "aura-web-" + "y".repeat(43);
  const phrase = "Merhaba, bugün nasılsın?", answer = "İyiyim, teşekkür ederim.";
  const events = [], messages = [];
  let halt = null, entered = null, sttError = false, transcript = phrase, truncated = false;
  await page.route(url => url.origin === origin && url.pathname.startsWith("/chat/"), async route => {
    const headers = route.request().headers();
    const path = new URL(route.request().url()).pathname;
    assert.ok([key, secondKey].some(token => headers.authorization === "Bearer " + token));
    if (path === "/chat/voice/transcribe-status") return route.fulfill({
      json: { available: true }, headers: { "X-AURA-Device-Microphone": "1" },
    });
    if (path === "/chat/voice/status") return route.fulfill({ json: { available: true } });
    if (path === "/chat/voice/transcribe") {
      events.push("stt");
      assert.equal(await page.evaluate(() => window.testTracks.every(track => track.readyState === "ended")), true);
      const wav = route.request().postDataBuffer();
      assert.equal(headers["content-type"], "audio/wav");
      assert.equal(wav.readUInt32LE(24), 16000);
      assert.equal(wav.readUInt32LE(40), wav.length - 44);
      if (halt) {
        entered();
        await halt;
        // Deliver a late response without blocking the new key's independent status check.
        return route.fulfill({ json: { text: phrase } });
      }
      if (sttError) return route.fulfill({ status: 503 });
      const runner = process.env.AURA_TEST_NATIVE_WHISPER_COMMAND;
      transcript = runner ? execFileSync(runner, [], { input: wav, encoding: "utf8", timeout: 20000 }).trim() : phrase;
      return route.fulfill({ json: { text: transcript } });
    }
    if (path === "/chat/reply") {
      events.push("chat");
      messages.push(route.request().postDataJSON());
      return route.fulfill({ contentType: "application/x-ndjson", body: JSON.stringify({ delta: answer })
        + "\n" + JSON.stringify(truncated ? { error: "response_truncated" } : { done: true }) + "\n" });
    }
    if (path === "/chat/voice/synthesize") {
      events.push("tts");
      assert.deepEqual(route.request().postDataJSON(), { text: answer });
      const runner = process.env.AURA_TEST_NATIVE_PIPER_COMMAND;
      const body = runner ? execFileSync(runner, [], { input: answer, timeout: 20000 }) : wavReply();
      return route.fulfill({ contentType: "audio/wav", body });
    }
    throw new Error("Unexpected route: " + path);
  });

  assert.equal((await page.goto(origin + "/cihaz")).status(), 200);
  const button = name => page.getByRole("button", { name, exact: true });
  const keyInput = page.getByLabel("Bu cihazın sohbet anahtarı");
  const mode = page.getByRole("checkbox", { name: /Tek adımda sesli sohbet/ });
  const audio = page.getByRole("checkbox", { name: /^Yeni yanıtları sesli oku/ });
  const draft = page.getByLabel("Mesajın");
  const direct = button("Kaydı sohbete gönder");
  const review = page.getByLabel("Yazıya çevrilen kayıt");
  async function record(ms = 350) {
    await button("Mikrofonu başlat").click();
    await button("Durdur ve yazıya çevir").waitFor();
    await page.waitForTimeout(ms);
  }
  await keyInput.fill(key);
  const recordingPanel = page.getByText("WAV kaydını yazıya çevir", { exact: true });
  await recordingPanel.click();
  assert.equal(await mode.isChecked(), false);
  await record();
  assert.equal(await direct.count(), 0);
  await button("Kaydı iptal et").click();
  assert.deepEqual(events, []);

  await mode.check();
  await record();
  await draft.fill("Bağımsız bir taslak");
  assert.equal(await direct.isDisabled(), true);
  await draft.fill("");
  await button("Kaydı durdur").click();
  await page.getByText("Kayıt bu cihazda hazır. Yazıya çevir demeden yüklenmez.", { exact: true }).waitFor();
  assert.deepEqual(events, []);
  await button("Yerel kaydı sil").click();

  await record();
  sttError = true;
  await direct.click();
  await page.getByText("Kayıt yazıya çevrilemedi. Henüz hiçbir mesaj gönderilmedi.", { exact: true }).waitFor();
  assert.deepEqual(events, ["stt"]);
  await button("Yerel kaydı sil").click();

  // An old authenticated transcript must not launch chat after key replacement.
  await record();
  sttError = false;
  let resume;
  halt = new Promise(resolve => { resume = resolve; });
  const recorded = new Promise(resolve => { entered = resolve; });
  await direct.click();
  await recorded;
  await keyInput.fill(secondKey);
  resume();
  halt = null;
  await recordingPanel.waitFor();
  // Credential reset removes and remounts the panel in its closed state.
  if (!await mode.isVisible()) await recordingPanel.click();
  await mode.waitFor();
  assert.equal(await mode.isChecked(), false);
  assert.equal(await review.count(), 0);
  assert.deepEqual(events, ["stt", "stt"]);

  await mode.check();
  await audio.check();
  await record(process.env.AURA_TEST_NATIVE_WHISPER_COMMAND ? 4500 : 350);
  await direct.click();
  await page.getByText("AURA: " + answer, { exact: true }).waitFor();
  await page.waitForFunction(() => window.testPlayback > 0);
  assert.equal(await review.count(), 0);
  assert.deepEqual(events, ["stt", "stt", "stt", "chat", "tts"]);
  assert.ok(transcript.length > 4);
  assert.deepEqual(messages, [{ message: transcript, reply_style: "voice_short" }]);
  assert.equal(await draft.inputValue(), "");
  assert.equal(await page.evaluate(() => window.testTracks.every(track => track.readyState === "ended")), true);
  assert.deepEqual(await page.evaluate(() => [localStorage.length, sessionStorage.length]), [0, 0]);
  truncated = true;
  await record(process.env.AURA_TEST_NATIVE_WHISPER_COMMAND ? 4500 : 350);
  await direct.click();
  await page.getByText("Kısa sesli yanıt tamamlanmadı ve seslendirilmedi.", { exact: true }).waitFor();
  assert.deepEqual(events.slice(-2), ["stt", "chat"]);
  assert.equal(events.filter(event => event === "tts").length, 1);
  console.log("PASS: explicit microphone STT → one chat turn → audible result; failure and key rotation stop the chain.");
} finally {
  await browser.close();
}
