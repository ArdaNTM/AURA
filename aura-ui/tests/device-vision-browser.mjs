/** Optional actual Chromium test for the image disclosure boundary, against an installed test page or local HTTPS fixture. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)(process.env.AURA_TEST_PLAYWRIGHT ?? "playwright");
const origin = process.env.AURA_TEST_URL || "https://127.0.0.1:5201";
const browser = await chromium.launch({ executablePath: process.env.AURA_TEST_CHROMIUM, args: ["--disable-dev-shm-usage"] });
try {
  const page = await browser.newPage({ ignoreHTTPSErrors: true, viewport: { width: 390, height: 844 } });
  page.setDefaultTimeout(7500);
  const key = "aura-web-" + "x".repeat(43);
  const next = "aura-web-" + "y".repeat(43);
  const marker = Buffer.from("Exif\x00\x00do-not-upload-private-metadata", "latin1");
  let images = 0, statuses = 0, chat = 0, release;
  let delay = false;
  const descriptions = ["Kırmızı kutu.", "Bu yanıt iptal edilen cihaz için."];
  await page.addInitScript(() => {
    const original = window.fetch;
    window.sentVision = [];
    window.fetch = async (target, options) => {
      if (target === "/chat/vision/describe") {
        window.sentVision.push(Array.from(new Uint8Array(await options.body.arrayBuffer())));
      }
      return original(target, options);
    };
  });
  await page.route(url => url.origin === origin && url.pathname.startsWith("/chat/"), async route => {
    const auth = route.request().headers().authorization;
    if (new URL(route.request().url()).pathname === "/chat/vision/status") {
      assert.ok([key, next].map(token => "Bearer " + token).includes(auth));
      statuses++;
      assert.deepEqual(route.request().postDataJSON(), {});
      return route.fulfill({ json: { available: true } });
    }
    if (new URL(route.request().url()).pathname === "/chat/vision/describe") {
      assert.equal(auth, "Bearer " + key);
      assert.equal(route.request().headers()["content-type"], "image/png");
      const body = Buffer.from((await page.evaluate(() => window.sentVision)).at(-1));
      assert.ok(body.subarray(0, 8).equals(Buffer.from([137,80,78,71,13,10,26,10])));
      assert.ok(body.length > 100 && body.length <= 2 * 1024 * 1024);
      assert.equal(body.readUInt32BE(16), 1024);
      assert.equal(body.readUInt32BE(20), 512);
      assert.equal(body.includes(marker), false);
      const n = images++;
      if (delay) await new Promise(resolve => { release = resolve; });
      return route.fulfill({ json: { description: descriptions[n] } }).catch(() => undefined);
    }
    if (new URL(route.request().url()).pathname === "/chat/reply") chat++;
    return route.fulfill({ status: 404 });
  });
  await page.goto(origin + "/cihaz");
  const button = page.getByText("Ürün fotoğrafını incele", { exact: true });
  const photo = page.getByLabel("JPG veya PNG seç");
  const camera = page.getByLabel("Kamerayla fotoğraf çek");
  const preview = page.getByRole("img", { name: /yerel önizlemesi/ });
  await button.click();
  await page.getByRole("status").filter({ hasText: "Önce geçerli cihaz anahtarını gir." }).waitFor();
  assert.equal(statuses, 0);
  await page.getByLabel("Bu cihazın sohbet anahtarı").fill(key);
  await button.click();
  await photo.waitFor();
  assert.equal(await camera.getAttribute("capture"), "environment");
  const src = Buffer.from(await page.evaluate(async () => {
    const canvas = document.createElement("canvas");
    canvas.width = 1600; canvas.height = 800;
    const context = canvas.getContext("2d");
    context.fillStyle = "rgb(170, 35, 18)";
    context.fillRect(0, 0, canvas.width, canvas.height);
    return Array.from(new Uint8Array(await (await new Promise(r => canvas.toBlob(r, "image/jpeg"))).arrayBuffer()));
  }));
  const meta = Buffer.alloc(4);
  meta.writeUInt16BE(0xffe1, 0); meta.writeUInt16BE(2 + marker.length, 2);
  const withMetadata = Buffer.concat([src.subarray(0, 2), meta, marker, src.subarray(2)]);
  const upload = { name: "fixture.jpg", mimeType: "image/jpeg", buffer: withMetadata };
  await photo.setInputFiles(upload);
  await preview.waitFor();
  await page.waitForFunction(() => {
    const canvas = document.querySelector("canvas[aria-label*='ürün fotoğrafının']");
    return canvas && canvas.getContext("2d").getImageData(0, 0, 1, 1).data[0] > 100;
  });
  assert.equal(images, 0);
  await page.getByRole("button", { name: "Fotoğrafı incele" }).click();
  await page.getByRole("region", { name: "Yerel görsel açıklama" }).getByText("Kırmızı kutu.").waitFor();
  assert.equal(images, 1);
  assert.equal(chat, 0);
  assert.equal(await page.getByLabel("Mesajın").inputValue(), "");
  delay = true;
  await camera.setInputFiles(upload);
  await preview.waitFor();
  await page.getByRole("button", { name: "Fotoğrafı incele" }).click();
  await page.waitForFunction(() => window.sentVision.length === 2);
  for (let i = 0; i < 50 && !release; i++) await new Promise(resolve => setTimeout(resolve, 20));
  assert.equal(typeof release, "function");
  await page.getByLabel("Bu cihazın sohbet anahtarı").fill(next);
  release();
  assert.equal(await preview.count(), 0);
  assert.equal(await page.getByText(descriptions[1], { exact: true }).count(), 0);
  assert.deepEqual(await page.evaluate(() => [localStorage.length, sessionStorage.length]), [0, 0]);
  console.log("PASS: native Chromium strict HTTPS/CSP; explicit PNG-only JPEG/camera draft, dimensions and EXIF, key rotation abort, no chat or persistence.");
} finally {
  await browser.close();
}
