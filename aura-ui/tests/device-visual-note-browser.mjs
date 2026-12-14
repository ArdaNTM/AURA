/** Optional installed HTTPS test. Uses public PNG fixture, never captures a real screen. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)(process.env.AURA_TEST_PLAYWRIGHT ?? "playwright");
const { url, desktopKey, tabletKey, image } = JSON.parse(readFileSync(0, "utf8"));
const origin = new URL(url).origin;
const browser = await chromium.launch({ executablePath: process.env.AURA_TEST_CHROMIUM,
  args: ["--disable-dev-shm-usage", "--disable-gpu"] });
try {
  const desk = await browser.newPage({ ignoreHTTPSErrors: true });
  const tablet = await browser.newPage({ ignoreHTTPSErrors: true });
  let images = 0, messages = 0;
  const saves = [];
  let dropAck = false;
  desk.on("request", request => {
    const path = new URL(request.url()).pathname;
    if (path === "/chat/vision/describe") images++;
    if (path === "/chat/reply") messages++;
    if (path === "/chat/saved/save") saves.push(request.postDataJSON());
  });
  await desk.route(origin + "/chat/saved/save", async route => {
    if (!dropAck) return route.continue();
    const res = await route.fetch({ maxRetries: 0 });
    assert.equal(res.status(), 200);
    await route.abort("connectionreset");
  });
  for (const [page, key] of [[desk, desktopKey], [tablet, tabletKey]]) {
    page.setDefaultTimeout(12000);
    await page.goto(origin + "/cihaz");
    await page.getByLabel("Bu cihazın sohbet anahtarı").fill(key);
  }
  await desk.getByText("Ürün fotoğrafını incele", { exact: true }).click();
  async function describe() {
    await desk.getByLabel("JPG veya PNG seç").setInputFiles(image);
    await desk.getByRole("button", { name: "Bölgeyi önizle" }).click();
    await desk.getByRole("button", { name: "Fotoğrafı incele" }).click();
    await desk.getByText(/fincan veya bardak/iu).waitFor();
    await desk.getByRole("button", { name: "Görsel notu hazırla" }).click();
  }
  const confirm = desk.getByRole("button", { name: "Onayla ve hesabıma kaydet" });
  const title = desk.getByLabel("Görsel notu başlığı", { exact: true });
  const body = desk.getByLabel("Görsel notu metni", { exact: true });
  const preview = desk.getByRole("button", { name: "Kaydedilecek notu önizle" });
  const readTablet = async () => tablet.getByRole("button", { name: "Kayıtlı konuşma parçalarını aç" }).click();

  await describe();
  assert.equal(images, 1);
  assert.match(await body.inputValue(), /fincan veya bardak/iu);
  assert.equal(await confirm.count(), 0);
  await title.fill("Kahve fincanı");
  await preview.click();
  await confirm.waitFor();
  await body.fill("Beyaz fincan; koleksiyon notu.");
  assert.equal(await confirm.count(), 0, "an edit invalidates the previously approved payload");
  await preview.click();
  assert.equal(saves.length, 0, "preview never writes to the account");
  await readTablet();
  await tablet.getByText("Henüz kayıt yok.").waitFor();
  await confirm.click();
  await desk.getByText("Görsel notu hesabına kaydedildi.", { exact: false }).waitFor();
  assert.deepEqual(saves, [{ message: "Görsel notu: Kahve fincanı", answer: "Beyaz fincan; koleksiyon notu." }]);
  await readTablet();
  await tablet.getByText("AURA: Beyaz fincan; koleksiyon notu.", { exact: true }).waitFor();

  await describe();
  await title.fill("Teslimi belirsiz ikinci not");
  await preview.click();
  dropAck = true;
  await confirm.click();
  await desk.getByText(/Kaydın sonucu bilinmiyor/).waitFor();
  assert.equal(await confirm.count(), 0, "no automatic or one-click retry after lost acknowledgment");
  await readTablet();
  await tablet.getByText("Sen: Görsel notu: Teslimi belirsiz ikinci not", { exact: true }).waitFor();

  await describe();
  await title.fill("İptal edilecek not");
  await preview.click();
  await desk.getByLabel("Bu cihazın sohbet anahtarı").fill(tabletKey);
  assert.equal(await confirm.count(), 0, "credential changes discard a previous image and pending confirmation");
  assert.equal(saves.length, 2);
  assert.equal(images, 3);
  assert.equal(messages, 0);
  console.log("PASS: native description, human edit invalidates review, consented text-only save, second HTTPS device sees it, lost-ack reconciliation, rekey cleanup.");
} finally {
  await browser.close();
}
