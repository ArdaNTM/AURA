/** Optional Chromium fixture: simulate the OS picker, do not capture a physical screen. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)(process.env.AURA_TEST_PLAYWRIGHT ?? "playwright");
const live = process.env.AURA_SCREEN_LIVE === "1";
const { url, key } = live
  ? JSON.parse(readFileSync(0, "utf8"))
  : { url: process.env.AURA_TEST_URL || "https://127.0.0.1:5201", key: "aura-web-" + "x".repeat(43) };
const origin = new URL(url).origin;
const photo = process.env.AURA_SCREEN_CAPTURE_PNG;
const crop = process.env.AURA_SCREEN_CROP ? JSON.parse(process.env.AURA_SCREEN_CROP) : null;
const browser = await chromium.launch({ executablePath: process.env.AURA_TEST_CHROMIUM,
  args: ["--disable-dev-shm-usage"] });
try {
  const page = await browser.newPage({ ignoreHTTPSErrors: true });
  page.setDefaultTimeout(20000);
  await page.addInitScript(photoData => {
    window.pickerCalls = [];
    window.fixtureTracks = [];
    window.fixtureMode = "window";
    window.cameraCalls = 0;
    navigator.mediaDevices.getUserMedia = () => {
      window.cameraCalls++;
      throw new Error("Camera must never be used by window preview");
    };
    navigator.mediaDevices.getDisplayMedia = async options => {
      window.pickerCalls.push(options);
      const canvas = document.createElement("canvas");
      if (photoData) {
        const image = await createImageBitmap(new Blob([Uint8Array.from(atob(photoData), b => b.charCodeAt(0))], { type: "image/png" }));
        canvas.width = image.width;
        canvas.height = image.height;
        canvas.getContext("2d").drawImage(image, 0, 0);
        image.close();
      } else {
        canvas.width = 1600;
        canvas.height = 800;
        canvas.getContext("2d").fillStyle = "rgb(170, 35, 18)";
        canvas.getContext("2d").fillRect(0, 0, canvas.width, canvas.height);
      }
      const stream = canvas.captureStream(12);
      const track = stream.getVideoTracks()[0];
      track.getSettings = () => ({ displaySurface: window.fixtureMode });
      window.fixtureTracks.push(track);
      const paint = setInterval(() => {
        if (track.readyState === "ended") { clearInterval(paint); return; }
        canvas.getContext("2d").fillRect(canvas.width - 1, canvas.height - 1, 1, 1);
      }, 50);
      if (window.fixtureMode === "pending") {
        await new Promise(resolve => { window.releasePicker = resolve; });
        track.getSettings = () => ({ displaySurface: "window" });
      }
      return stream;
    };
    window.transfers = [];
    const fetcher = window.fetch;
    window.fetch = async (target, options) => {
      if (target === "/chat/vision/describe") {
        window.transfers.push(Array.from(new Uint8Array(await options.body.arrayBuffer())));
      }
      return fetcher(target, options);
    };
  }, photo ? readFileSync(photo).toString("base64") : "");
  let imagePosts = 0, chatPosts = 0;
  page.on("request", request => {
    const path = new URL(request.url()).pathname;
    if (path === "/chat/vision/describe") imagePosts++;
    if (path === "/chat/reply") chatPosts++;
  });
  const expected = live ? new RegExp(process.env.AURA_SCREEN_EXPECT ?? "şişe") : /Kırmızı kutu/;
  if (!live) await page.route(url => url.origin === origin && url.pathname.startsWith("/chat/"), async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/chat/vision/status") return route.fulfill({ json: { available: true } });
    if (path === "/chat/vision/describe") {
      assert.equal(route.request().headers().authorization, "Bearer " + key);
      assert.equal(route.request().headers()["content-type"], "image/png");
      return route.fulfill({ json: { description: "Kırmızı kutu." } });
    }
    return route.fulfill({ status: 404 });
  });
  await page.goto(origin + "/cihaz");
  await page.getByLabel("Bu cihazın sohbet anahtarı").fill(key);
  await page.getByText("Ürün fotoğrafını incele", { exact: true }).click();
  const consent = page.getByRole("checkbox", { name: /uygulama penceresinden tek kare/ });
  const pick = page.getByRole("button", { name: "Pencereyi seç ve tek kare al" });
  const preview = page.getByRole("img", { name: /Gönderilecek piksellerin yerel önizlemesi/ });
  assert.equal(await pick.isDisabled(), true);
  assert.equal(await page.evaluate(() => window.pickerCalls.length), 0);
  await page.evaluate(() => { window.fixtureMode = "monitor"; });
  await consent.check();
  await pick.click();
  await page.getByText(/Yalnızca türü doğrulanmış tek bir uygulama penceresi/).waitFor();
  assert.equal(await preview.count(), 0);
  assert.deepEqual(await page.evaluate(() => window.fixtureTracks.map(track => track.readyState)), ["ended"]);
  assert.equal(imagePosts, 0);

  await page.evaluate(() => { window.fixtureMode = "pending"; });
  await consent.check();
  await pick.click();
  await page.waitForFunction(() => typeof window.releasePicker === "function");
  await page.getByRole("button", { name: "Pencere önizlemesini iptal et" }).click();
  assert.equal(await pick.isDisabled(), true);
  await page.evaluate(() => window.releasePicker());
  await page.waitForFunction(() => window.fixtureTracks.length === 2
    && window.fixtureTracks.every(track => track.readyState === "ended"));
  assert.equal(await preview.count(), 0);
  assert.equal(imagePosts, 0);

  await page.evaluate(() => { window.fixtureMode = "window"; });
  await consent.check();
  await pick.click();
  const source = page.getByRole("img", { name: /Bölge seçimi için yerel kaynak görsel/ });
  await source.waitFor();
  assert.equal(await page.getByText(/paylaşımı kapatıldı; henüz gönderilmedi/).count(), 1);
  assert.equal(await page.evaluate(() => window.fixtureTracks.every(track => track.readyState === "ended")), true);
  assert.deepEqual(await page.evaluate(() => window.pickerCalls),
    Array.from({ length: 3 }, () => ({ video: { displaySurface: "window" }, audio: false })));
  assert.equal(await page.evaluate(() => window.cameraCalls), 0);
  assert.equal(imagePosts, 0);
  const save = page.getByRole("button", { name: "Önizlemeyi PNG olarak indir" });
  assert.equal(await save.isDisabled(), true);
  const send = page.getByRole("button", { name: "Fotoğrafı incele", exact: true });
  assert.equal(await send.isDisabled(), true);
  if (crop) {
    await page.getByRole("spinbutton", { name: "Soldan başlangıç (px)" }).fill(String(crop.x));
    await page.getByRole("spinbutton", { name: "Üstten başlangıç (px)" }).fill(String(crop.y));
    await page.getByRole("spinbutton", { name: "Genişlik (px)" }).fill(String(crop.width));
    await page.getByRole("spinbutton", { name: "Yükseklik (px)" }).fill(String(crop.height));
  }
  await page.getByRole("button", { name: "Bölgeyi önizle", exact: true }).click();
  await preview.waitFor();
  assert.equal(imagePosts, 0);
  if (!live && !photo && !crop) {
    await page.getByRole("button", { name: "Özel alanları karart" }).click();
    assert.equal(await save.isDisabled(), true);
    for (const [label, value] of [["Genişlik", 100], ["Yükseklik", 100]]) {
      await page.getByRole("spinbutton", { name: `Karartma: ${label} (px)`, exact: true }).fill(String(value));
    }
    await page.getByRole("button", { name: "Karartma alanı ekle" }).click();
    await page.getByRole("button", { name: "Gizleme düzenlemesini bitir" }).click();
    assert.equal(await save.isDisabled(), true);
    await page.getByRole("button", { name: "Bölgeyi önizle", exact: true }).click();
    await preview.waitFor();
    assert.deepEqual(await preview.evaluate(canvas => [
      Array.from(canvas.getContext("2d").getImageData(1, 1, 1, 1).data),
      Array.from(canvas.getContext("2d").getImageData(100, 100, 1, 1).data),
    ]), [[0, 0, 0, 255], [170, 35, 18, 255]]);
  }
  const [exported] = await Promise.all([page.waitForEvent("download"), save.click()]);
  assert.equal(exported.suggestedFilename(), "aura-gorsel-kopyasi.png");
  const saved = readFileSync(await exported.path());
  assert.equal(imagePosts, 0, "offline PNG export must not send image pixels");
  assert.equal(chatPosts, 0);
  await send.click();
  await page.getByRole("region", { name: "Yerel görsel açıklama" }).getByText(expected).waitFor();
  assert.equal(imagePosts, 1);
  assert.equal(chatPosts, 0);
  const bytes = Buffer.from((await page.evaluate(() => window.transfers))[0]);
  assert.ok(bytes.subarray(0, 8).equals(Buffer.from([137,80,78,71,13,10,26,10])));
  assert.ok(bytes.equals(saved), "download differs from the previewed PNG sent by the separately approved action");
  assert.ok(bytes.length <= 2 * 1024 * 1024);
  if (crop || !photo) {
    const { width, height } = crop || { width: 1600, height: 800 };
    const scale = Math.min(1, 1024 / Math.max(width, height));
    assert.equal(bytes.readUInt32BE(16), Math.max(1, Math.round(width * scale)));
    assert.equal(bytes.readUInt32BE(20), Math.max(1, Math.round(height * scale)));
  }
  assert.equal(await preview.evaluate(async canvas => {
    const sent = await createImageBitmap(new Blob([Uint8Array.from(window.transfers[0])], { type: "image/png" }));
    const replay = Object.assign(document.createElement("canvas"), { width: sent.width, height: sent.height });
    const ctx = replay.getContext("2d");
    ctx.drawImage(sent, 0, 0);
    sent.close();
    const actual = ctx.getImageData(0, 0, replay.width, replay.height).data;
    const displayed = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height).data;
    return actual.every((value, i) => value === displayed[i]);
  }), true, "uploaded raster differs from the displayed preview");
  await page.getByLabel("Bu cihazın sohbet anahtarı").fill("");
  assert.equal(await preview.count(), 0);
  assert.deepEqual(await page.evaluate(() => [localStorage.length, sessionStorage.length]), [0, 0]);
  console.log("PASS: verified window only, one-shot track release, no pre-send/canceled upload, offline redacted PNG equals explicitly sent PNG, cleared on key change.");
} finally {
  await browser.close();
}
