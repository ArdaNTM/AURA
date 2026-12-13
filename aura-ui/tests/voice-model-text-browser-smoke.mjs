import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { setTimeout as deadline } from "node:timers/promises";
const { chromium } = createRequire(import.meta.url)("playwright");
const origin = process.env.AURA_TEST_URL || "http://127.0.0.1:5198";
const browser = await chromium.launch({ executablePath: process.env.AURA_TEST_CHROMIUM });
try {
  const page = await browser.newPage();
  page.setDefaultTimeout(7500);
  let planning = 0, inference = 0, finishLate;
  let enteredLate;
  const lateReady = new Promise(resolve => { enteredLate = resolve; });
  const lateReply = new Promise(resolve => { finishLate = resolve; });
  await page.route(url => url.origin === origin && url.pathname.startsWith("/api/"), async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/assistant/respond/stream") return route.fulfill({ status: 404 });
    if (path === "/api/tasks/plan") {
      planning++;
      await new Promise(resolve => setTimeout(resolve, 110));
      return route.fulfill({ json: { resource_scope: "local-assistant", steps: [] } });
    }
    if (path === "/api/assistant/respond") {
      inference++;
      if (inference === 2) {
        enteredLate();
        await lateReply;
        return route.fulfill({ json: { assistant_reply: "Eski cevap.", model: "fixture", degraded: false } }).catch(() => undefined);
      }
      if (inference === 3) return route.fulfill({ json: { assistant_reply: "Yerel hata.", model: "fixture", degraded: true } });
      await new Promise(resolve => setTimeout(resolve, 90));
      return route.fulfill({ json: { assistant_reply: "Türkçe deneme.", model: "fixture", degraded: false } });
    }
    return route.fulfill({ status: 503, json: { detail: "Not used by this fixture" } });
  });
  assert.equal((await page.goto(origin)).status(), 200);
  const shortcuts = page.getByLabel("Kısayollar", { exact: true });
  await shortcuts.click();
  await page.getByRole("button", { name: "Sesli yanıtı kapat", exact: true }).click();
  const summary = page.getByText("Son sohbet yanıtı zamanlaması", { exact: true });
  const send = async text => {
    const command = page.getByLabel("AURA komutu");
    if (!await command.isVisible()) await page.getByText("Yazarak devam et", { exact: true }).click();
    await command.fill(text);
    await page.getByRole("button", { name: "Gönder", exact: true }).click();
  };
  await send("Bana günaydın de");
  await summary.click();
  const timing = await summary.locator("..").getByText(/Gönder → ilk görünür model metni:/).innerText();
  const ms = Number(/([0-9]+) ms/.exec(timing)[1]);
  assert.ok(ms >= 180, timing);
  await send("İkinci yanıtı bekle");
  await Promise.race([
    lateReady,
    deadline(7500, undefined, { ref: false }).then(() => { throw new Error("No held model response"); }),
  ]);
  assert.equal(await summary.count(), 0);
  await page.evaluate(() => window.dispatchEvent(new Event("aura:voice-barge-in")));
  finishLate();
  await page.waitForTimeout(100);
  assert.equal(await summary.count(), 0);
  await send("Üçüncü yanıtı dene");
  await page.getByText("LLM OFFLINE / DEGRADED", { exact: false }).first().waitFor();
  assert.equal(await summary.count(), 0);
  assert.equal(planning, 3);
  assert.equal(inference, 3);
  console.log(JSON.stringify({ kind: "synthetic_local_model_fixture", ms, cancelledIgnored: true, degradedIgnored: true }));
} finally {
  await browser.close();
}
