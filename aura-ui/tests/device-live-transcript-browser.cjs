// Run with DEVICE_LIVE_TRANSCRIPT=1 and tests/browser_fixtures/device_barge_in.py.
const assert = require("node:assert/strict");
const { chromium } = require(process.env.PW);

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME, args: [
    "--disable-dev-shm-usage", "--disable-gpu", "--use-fake-device-for-media-stream",
    "--use-fake-ui-for-media-stream", "--use-file-for-fake-audio-capture=" + process.env.WAV,
  ] });
  try {
    const page = await browser.newPage({ ignoreHTTPSErrors: true, permissions: ["microphone"] });
    page.setDefaultTimeout(7500);
    const uploads = [];
    let chats = 0;
    page.on("request", r => {
      if (r.method() === "POST" && r.url().endsWith("/chat/reply")) chats++;
      if (r.method() === "POST" && r.url().endsWith("/chat/voice/transcribe")) uploads.push(r.url());
    });
    const text = label => page.getByText(label, { exact: true });
    const button = name => page.getByRole("button", { name, exact: true });
    await page.goto(process.env.URL + "/cihaz");
    await page.getByLabel("Bu cihazın sohbet anahtarı").fill("aura-web-" + "a".repeat(43));
    await text("WAV kaydını yazıya çevir").click();
    await button("Mikrofonu başlat").click();
    await text("Mikrofon açık, ses bu cihazda kaydediliyor.").waitFor();
    await page.waitForTimeout(2800);
    assert.equal(uploads.length, 0, "ordinary recording sends no audio while mic is open");
    await button("Kaydı iptal et").click();

    const preview = button("Canlı metin önizlemesiyle kaydet");
    await preview.evaluate(el => el.click());
    assert.equal(uploads.length, 0);
    await preview.click();
    await text("Mikrofon açık. Yalnızca ilk 2,5 saniye önizleme için çevrilir.").waitFor();
    await page.getByText(/^Geçici önizleme: /).waitFor();
    assert.equal(uploads.length, 1);
    assert.equal(await button("Kaydı sohbete gönder").count(), 0);
    await page.waitForTimeout(800);
    assert.equal(uploads.length, 1, "there is exactly one bounded preview");
    await button("Kaydı durdur").click();
    assert.equal(await page.getByText(/^Geçici önizleme: /).count(), 0);
    assert.equal(uploads.length, 1, "stopping keeps the full recording local");
    await button("Yazıya çevir").click();
    await page.getByText("Yazıya çevrildi. İstersen düzenleyip mesaj taslağına ekle.").waitFor();
    assert.equal(uploads.length, 2);
    await button("Dönüştürülen metni sil").click();
    await preview.click();
    await page.waitForRequest(r => r.method() === "POST" && r.url().endsWith("/chat/voice/transcribe"));
    await button("Kaydı iptal et").click();
    await page.waitForTimeout(1400);
    assert.equal(await page.getByText(/^Geçici önizleme: /).count(), 0, "delayed preview cannot return after cancel");
    assert.equal(uploads.length, 3);
    assert.equal(chats, 0);
    const segments = button("Parçalı canlı dökümle kaydet");
    await segments.evaluate(el => el.click());
    assert.equal(uploads.length, 3, "synthetic click may not authorize segmented disclosure");
    await segments.click();
    await text("Mikrofon açık. En fazla üç parça önizleme için çevrilir.").waitFor();
    await page.waitForFunction(() => document.body.innerText.includes("Geçici önizleme:"));
    await page.waitForTimeout(8000);
    assert.equal(uploads.length, 6, "exactly three additional chunks, never automatic full upload");
    if (process.env.DEVICE_TEST_STUB === "1") {
      const shown = await page.getByText(/^Geçici önizleme: /).textContent();
      assert.match(shown, /Sesli soru 4 Sesli soru 5 Sesli soru 6/);
    }
    await button("Kaydı iptal et").click();
    assert.equal(await page.getByText(/^Geçici önizleme: /).count(), 0);
    assert.equal(chats, 0);
    console.log("Chromium: ordinary recording transmitted 0 WAVs; live mode sent exactly one 2.5s WAV while recording; full WAV sent only after explicit request; no chat.");
  } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
