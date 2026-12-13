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
  const descriptions = ["Kırmızı kutu.", "Bu yanıt iptal edilen cihaz için.", "Yeşil bölge."];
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
      assert.equal(body.readUInt32BE(20), images === 2 ? 683 : 512);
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
  const preview = page.getByRole("img", { name: /Gönderilecek piksellerin yerel önizlemesi/ });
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
  await page.getByRole("button", { name: "Bölgeyi önizle" }).click();
  await preview.waitFor();
  await page.waitForFunction(() => {
    const canvas = document.querySelector("canvas[aria-label*='Gönderilecek piksellerin']");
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
  await page.getByRole("button", { name: "Bölgeyi önizle" }).click();
  await preview.waitFor();
  await page.getByRole("button", { name: "Fotoğrafı incele" }).click();
  await page.waitForFunction(() => window.sentVision.length === 2);
  for (let i = 0; i < 50 && !release; i++) await new Promise(resolve => setTimeout(resolve, 20));
  assert.equal(typeof release, "function");
  await page.getByLabel("Bu cihazın sohbet anahtarı").fill(next);
  release();
  assert.equal(await preview.count(), 0);
  assert.equal(await page.getByText(descriptions[1], { exact: true }).count(), 0);
  delay = false;
  await page.getByLabel("Bu cihazın sohbet anahtarı").fill(key);
  await button.click();
  const multicolor = Buffer.from(await page.evaluate(async () => {
    const canvas = Object.assign(document.createElement("canvas"), { width: 2400, height: 800 });
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#ff0000";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = "#00ff00";
    ctx.fillRect(600, 0, 1200, canvas.height);
    return Array.from(new Uint8Array(await (await new Promise(r => canvas.toBlob(r, "image/png"))).arrayBuffer()));
  }));
  await photo.setInputFiles({ name: "crop.png", mimeType: "image/png", buffer: multicolor });
  const source = page.getByRole("img", { name: /Bölge seçimi için yerel kaynak görsel/ });
  await source.waitFor();
  const width = page.getByRole("spinbutton", { name: "Genişlik (px)" });
  const left = page.getByRole("spinbutton", { name: "Soldan başlangıç (px)" });
  const send = page.getByRole("button", { name: "Fotoğrafı incele", exact: true });
  const prepare = page.getByRole("button", { name: "Bölgeyi önizle", exact: true });
  assert.equal(await send.isDisabled(), true);
  await left.fill("600");
  await width.fill("1200");
  await prepare.click();
  await preview.waitFor();
  assert.equal(images, 2);
  await left.fill("601");
  assert.equal(await preview.count(), 0);
  assert.equal(await send.isDisabled(), true);
  await left.fill("600");
  await prepare.click();
  await send.click();
  await page.getByText("Yeşil bölge.", { exact: true }).waitFor();
  const exact = await preview.evaluate(async canvas => {
    const bytes = Uint8Array.from(window.sentVision.at(-1));
    const sent = await createImageBitmap(new Blob([bytes], { type: "image/png" }));
    const replay = Object.assign(document.createElement("canvas"), { width: sent.width, height: sent.height });
    const ctx = replay.getContext("2d");
    ctx.drawImage(sent, 0, 0);
    sent.close();
    const actual = ctx.getImageData(0, 0, replay.width, replay.height).data;
    const displayed = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height).data;
    return actual.every((value, i) => value === displayed[i] && value === [0, 255, 0, 255][i % 4]);
  });
  assert.equal(exact, true, "red pixels outside crop must not contaminate the downsampled upload");
  assert.equal(images, 3);
  assert.equal(chat, 0);
  const box = await source.boundingBox();
  await page.mouse.move(box.x + box.width / 4, box.y + box.height / 4);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.up();
  assert.equal(await send.isDisabled(), true);
  assert.ok(Math.abs(Number(await width.inputValue()) - 600) <= 16);
  assert.deepEqual(await page.evaluate(() => [localStorage.length, sessionStorage.length]), [0, 0]);
  console.log("PASS: native Chromium strict HTTPS/CSP; explicit PNG-only JPEG/camera draft, dimensions and EXIF, key rotation abort, no chat or persistence.");
} finally {
  await browser.close();
}
