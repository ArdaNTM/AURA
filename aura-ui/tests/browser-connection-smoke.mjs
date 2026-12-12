/** Real AURA browser shell; fake browser online state and local API responses only. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)(process.env.AURA_TEST_PLAYWRIGHT ?? "playwright");
const origin = process.env.AURA_TEST_URL ?? "http://127.0.0.1:5202";
const browser = await chromium.launch({ executablePath: process.env.AURA_TEST_CHROMIUM });
try {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  page.setDefaultTimeout(7500);
  const plans = [];
  await page.addInitScript(() => {
    let online = true;
    Object.defineProperty(navigator, "onLine", { get: () => online });
    window.setBrowserOnline = value => {
      online = value;
      window.dispatchEvent(new Event(value ? "online" : "offline"));
    };
  });
  await page.route(url => url.origin === origin && url.pathname.startsWith("/api/"), route => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/tasks/plan") {
      plans.push(route.request().postDataJSON().directive);
      return route.fulfill({ json: { resource_scope: "local-assistant", steps: [] } });
    }
    if (path === "/api/assistant/respond") {
      return route.fulfill({ json: { assistant_reply: "Yerel Core yanıtı.", model: "fixture", degraded: false } });
    }
    return route.fulfill({ status: 503, json: { detail: "Not used by this fixture" } });
  });
  assert.equal((await page.goto(origin)).status(), 200);
  const notice = page.locator("#aura-browser-connection");
  await notice.waitFor({ state: "attached" });
  assert.equal((await notice.textContent()).trim(), "");
  await page.getByText("Yazarak devam et", { exact: true }).click();
  const input = page.getByLabel("AURA komutu");
  await input.fill("Gönderilmemiş taslak");
  await page.evaluate(() => window.setBrowserOnline(false));
  await page.getByText("Tarayıcı çevrimdışı görünüyor.", { exact: false }).waitFor();
  assert.equal(await notice.getAttribute("aria-live"), "polite");
  assert.equal(await input.inputValue(), "Gönderilmemiş taslak");
  await page.evaluate(() => window.setBrowserOnline(true));
  await page.getByText("Tarayıcı bağlantıyı yeniden algıladı.", { exact: false }).waitFor();
  assert.equal(await input.inputValue(), "Gönderilmemiş taslak");
  assert.deepEqual(plans, []);
  await page.evaluate(() => window.setBrowserOnline(false));
  await page.getByText("Tarayıcı çevrimdışı görünüyor.", { exact: false }).waitFor();
  await page.getByRole("button", { name: "Gönder", exact: true }).click();
  await page.getByText("Yerel Core yanıtı.", { exact: true }).waitFor();
  assert.deepEqual(plans, ["Gönderilmemiş taslak"]);
  console.log("Tarayıcı uyarısı, korunan taslak, otomatik gönderim yok ve açık yerel gönderim: PASS");
} finally {
  await browser.close();
}
