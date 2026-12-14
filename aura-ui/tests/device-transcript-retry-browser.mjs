/** Browser acceptance for a scoped local WAV and a fixture transcription server. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)(process.env.AURA_TEST_PLAYWRIGHT ?? "playwright");
const origin = process.env.AURA_TEST_URL || "https://127.0.0.1:5198";
const browser = await chromium.launch({ executablePath: process.env.AURA_TEST_CHROMIUM,
  args: ["--disable-dev-shm-usage", "--disable-gpu"] });
const wav = Buffer.alloc(44 + 64000);
wav.write("RIFF");
wav.writeUInt32LE(wav.length - 8, 4);
wav.write("WAVEfmt ", 8);
wav.writeUInt32LE(16, 16);
wav.writeUInt16LE(1, 20);
wav.writeUInt16LE(1, 22);
wav.writeUInt32LE(16000, 24);
wav.writeUInt32LE(32000, 28);
wav.writeUInt16LE(2, 32);
wav.writeUInt16LE(16, 34);
wav.write("data", 36);
wav.writeUInt32LE(64000, 40);
for (let i = 44; i < wav.length; i++) wav[i] = i % 251;

try {
  const page = await browser.newPage({ ignoreHTTPSErrors: true });
  const button = name => page.getByRole("button", { name, exact: true });
  let clips = [], chats = 0;
  await page.route(url => url.origin === origin && url.pathname.startsWith("/chat/"), async route => {
    const req = route.request();
    assert.equal(req.headers().authorization, "Bearer aura-web-" + "x".repeat(43));
    if (new URL(req.url()).pathname === "/chat/voice/transcribe-status") return route.fulfill({ json: { available: true } });
    if (new URL(req.url()).pathname === "/chat/voice/transcribe") {
      const current = req.postDataBuffer();
      assert.equal(current.readUInt32LE(40), current.length - 44);
      clips.push(current);
      return clips.length === 2 ? route.fulfill({ status: 503 }) : route.fulfill({
        json: { text: clips.length === 1 ? "İlk metin." : "Bölümden yeni metin." },
      });
    }
    chats++;
    return route.fulfill({ status: 403 });
  });
  await page.goto(origin + "/cihaz");
  await page.getByLabel("Bu cihazın sohbet anahtarı").fill("aura-web-" + "x".repeat(43));
  await page.getByText("WAV kaydını yazıya çevir", { exact: true }).click();
  await page.getByLabel("WAV dosyası", { exact: true }).setInputFiles({
    name: "fixture.wav", mimeType: "audio/wav", buffer: wav,
  });
  await button("Yazıya çevir").click();
  const review = page.getByLabel("Yazıya çevrilen kayıt");
  await review.waitFor();
  await review.fill("Elle düzelttiğim metin.");
  const retry = button("Seçili bölümü yeniden yazıya çevir");
  assert.equal(await retry.isEnabled(), false);
  await page.getByLabel("Başlangıç (ms)").fill("400");
  await page.getByLabel("Bitiş (ms)").fill("1500");
  assert.equal(clips.length, 1, "setting bounds does not transfer");
  await retry.click();
  await page.getByText("Seçili bölüm çevrilemedi. Düzenlediğin metin korundu.", { exact: true }).waitFor();
  assert.equal(await review.inputValue(), "Elle düzelttiğim metin.");
  await page.getByLabel("Bitiş (ms)").fill("1400");
  await retry.click();
  await page.getByText("Bölümden yeni metin.", { exact: true }).waitFor();
  assert.equal(await review.inputValue(), "Elle düzelttiğim metin.");
  await button("Mevcut metnin yerine bu bölümü kullan").click();
  assert.equal(await review.inputValue(), "Bölümden yeni metin.");
  const draft = page.getByLabel("Mesajın");
  assert.equal(await draft.inputValue(), "");
  assert.equal(chats, 0);
  assert.deepEqual(clips[0], wav);
  assert.deepEqual(clips[1].subarray(44), wav.subarray(44 + 400 * 32, 44 + 1500 * 32));
  assert.deepEqual(clips[2].subarray(44), wav.subarray(44 + 400 * 32, 44 + 1400 * 32));
  await button("Yerel sesi kaldır").click();
  assert.equal(await page.locator("audio").count(), 0);
  assert.equal(await review.inputValue(), "Bölümden yeni metin.");
  console.log("PASS: explicit exact sample ranges only; 503 preserves edits, new result requires explicit selection, no chat.");
} finally {
  await browser.close();
}
