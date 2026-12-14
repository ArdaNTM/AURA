/** Optional Chromium acceptance with generated pixels and a disposable TLS gateway. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)(process.env.AURA_TEST_PLAYWRIGHT ?? "playwright");
const { url, key } = JSON.parse(readFileSync(0, "utf8"));
const browser = await chromium.launch({ executablePath: process.env.AURA_TEST_CHROMIUM,
  args: ["--disable-dev-shm-usage", "--disable-gpu"] });
try {
  const page = await browser.newPage({ ignoreHTTPSErrors: true });
  let imagePosts = 0;
  page.on("request", request => {
    if (new URL(request.url()).pathname === "/chat/vision/describe") imagePosts++;
  });
  await page.addInitScript(() => {
    const original = globalThis.fetch;
    globalThis.fetch = function(input, options) {
      if (input === "/chat/vision/describe") globalThis.__testOutgoingPng = options.body;
      return original.call(this, input, options);
    };
  });
  await page.goto(new URL("/cihaz", url).href);
  await page.getByLabel("Bu cihazın sohbet anahtarı").fill(key);
  await page.getByText("Ürün fotoğrafını incele", { exact: true }).click();
  const png = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 1400;
    canvas.height = 720;
    const context = canvas.getContext("2d");
    context.fillStyle = "#00ccaa";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.fillStyle = "#ff00ff";
    context.fillRect(50, 40, 150, 90);
    context.fillRect(1150, 480, 150, 130);
    return canvas.toDataURL("image/png").split(",")[1];
  });
  await page.getByLabel("JPG veya PNG seç").setInputFiles({
    name: "generated.png", mimeType: "image/png", buffer: Buffer.from(png, "base64"),
  });
  const prepare = page.getByRole("button", { name: "Bölgeyi önizle" });
  const send = page.getByRole("button", { name: "Fotoğrafı incele" });
  const getCanvas = page.getByRole("img", { name: "Gönderilecek piksellerin yerel önizlemesi" });
  await prepare.click();
  await getCanvas.waitFor();
  await page.getByRole("button", { name: "Özel alanları karart" }).click();
  assert.ok(await send.isDisabled(), "entering redaction invalidates unredacted preview");
  assert.ok(await prepare.isDisabled(), "finish the editing session before preparing a sendable PNG");

  // Add the top-left marking using the keyboard-accessible inputs.
  for (const [label, value] of [["Soldan başlangıç", "30"], ["Üstten başlangıç", "20"],
    ["Genişlik", "190"], ["Yükseklik", "130"]]) {
    await page.getByLabel(`Karartma: ${label} (px)`, { exact: true }).fill(value);
  }
  await page.getByRole("button", { name: "Karartma alanı ekle" }).click();

  // Add a marking over the second purple block by dragging on the local source.
  const source = page.getByRole("img", { name: "Bölge seçimi için yerel kaynak görsel" });
  await source.scrollIntoViewIfNeeded();
  const box = await source.boundingBox();
  await page.mouse.move(box.x + box.width * 1120 / 1400, box.y + box.height * 455 / 720);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 1330 / 1400, box.y + box.height * 640 / 720);
  await page.mouse.up();
  await page.getByRole("button", { name: "2. karartmayı kaldır", exact: true }).waitFor();
  await page.getByRole("button", { name: "Gizleme düzenlemesini bitir" }).click();
  // Crop change still keeps both masks aligned to source pixels.
  await page.getByLabel("Soldan başlangıç (px)", { exact: true }).fill("40");
  assert.ok(await send.isDisabled());
  await prepare.click();
  const readPixels = (canvas) => {
    const { width, height } = canvas;
    const pixels = canvas.getContext("2d").getImageData(0, 0, width, height).data;
    let purple = 0, opaqueBlack = 0;
    for (let index = 0; index < pixels.length; index += 4) {
      if (pixels[index] >= 100 && pixels[index + 1] < 20 && pixels[index + 2] >= 100) purple++;
      if (pixels[index] === 0 && pixels[index + 1] === 0 && pixels[index + 2] === 0 && pixels[index + 3] === 255) opaqueBlack++;
    }
    const offset = (Math.floor(height / 2) * width + Math.floor(width / 2)) * 4;
    return { width, height, purple, opaqueBlack, center: Array.from(pixels.slice(offset, offset + 4)) };
  };
  await getCanvas.waitFor();
  await page.waitForFunction(() => !Array.from(document.querySelectorAll("button")).find(
    b => b.textContent === "Fotoğrafı incele")?.disabled);
  const preview = await getCanvas.evaluate(readPixels);
  assert.equal(imagePosts, 0, "no image bytes transmitted until explicit inspection");
  assert.equal(preview.width, 1024);
  assert.equal(preview.purple, 0);
  assert.ok(preview.opaqueBlack > 30000);
  assert.deepEqual(preview.center, [0, 204, 170, 255]);
  await send.click();
  await page.getByRole("region", { name: "Yerel görsel açıklama" }).waitFor();
  assert.equal(imagePosts, 1);
  const handle = await page.evaluateHandle(async () => {
    const bitmap = await createImageBitmap(globalThis.__testOutgoingPng);
    const canvas = document.createElement("canvas");
    canvas.width = bitmap.width;
    canvas.height = bitmap.height;
    canvas.getContext("2d").drawImage(bitmap, 0, 0);
    bitmap.close();
    return canvas;
  });
  const actual = await handle.evaluate(readPixels);
  assert.deepEqual(actual, preview, "sent PNG reproduces the visible masked preview");
  await handle.dispose();
  console.log(`PASS: actual Chromium HTTPS PNG, ${preview.width}×${preview.height}, ${preview.opaqueBlack} opaque black pixels, no private-colored source pixels.`);
} finally {
  await browser.close();
}
