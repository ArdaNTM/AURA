// Optional real AURA browser smoke; use a local Vite server and synthetic requests.
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import test from "node:test";

const origin = process.env.AURA_TEST_URL || "http://127.0.0.1:5189";
const modulePath = process.env.AURA_PLAYWRIGHT_MODULE;

test("AURA reveals pending memory previews only on request, and hiding clears the view", { skip: !modulePath }, async () => {
  const { chromium } = await import(pathToFileURL(modulePath).href);
  const browser = await chromium.launch({ executablePath: process.env.AURA_CHROMIUM });
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(7500);
    const reads = [];
    await page.addInitScript(() => {
      const fetchOriginal = window.fetch.bind(window);
      window.auraTestAbortedMemoryReads = 0;
      window.fetch = (input, init) => {
        if (String(input).includes("/api/background-thinking/proposals?")) {
          init.signal.addEventListener("abort", () => { window.auraTestAbortedMemoryReads++; }, { once: true });
        }
        return fetchOriginal(input, init);
      };
    });
    let releaseSlow;
    const slow = new Promise(resolve => { releaseSlow = resolve; });
    const data = (id, concept) => ({
      mode: "reviewable_suggestions_only",
      items: [{
        proposal_id: id.repeat(64), kind: "possible_memory_link",
        source_memory_id: "fixture-source", target_memory_id: "fixture-target",
        shared_concepts: [concept], review_required: true, execution_performed: false,
      }],
    });
    await page.route(url => url.origin === origin && url.pathname.startsWith("/api/"), async route => {
      const url = new URL(route.request().url());
      if (url.pathname !== "/api/background-thinking/proposals") {
        return route.fulfill({ status: 503, json: { detail: "Not used by this fixture" } });
      }
      reads.push([route.request().method(), url.searchParams.get("limit")]);
      const current = reads.length;
      if (current === 1) {
        await slow;
        return route.fulfill({ json: data("a", "iptal edilmiş deneme") }).catch(() => {});
      }
      if (current === 4) return route.fulfill({ status: 403, json: { detail: "özel hata ayrıntısı" } });
      return route.fulfill({ json: data("b", "yeni sentetik kavram") });
    });
    const started = (await page.goto(origin)).status();
    assert.equal(started, 200);
    await page.getByLabel("Kısayollar", { exact: true }).click();
    await page.getByRole("button", { name: "Evrim önerileri", exact: true }).click();
    await page.getByRole("button", { name: "HEDEFLERİ VE HAFIZAYI İNCELE" }).click();
    const panel = page.getByRole("region", { name: "Hafıza önerileri" });
    await panel.getByText(/Bunlar onaylı hafıza kayıtları değildir/).waitFor();
    assert.deepEqual(reads, []);
    const show = panel.getByRole("button", { name: "Hafıza önerilerini göster" });
    const first = page.waitForRequest(request => request.url().includes("/api/background-thinking/proposals?"));
    await show.press("Enter");
    await first;
    const cancel = panel.getByRole("button", { name: "Yüklemeyi iptal et" });
    assert.equal(await cancel.evaluate(element => element === document.activeElement), true);
    await cancel.press("Enter");
    await show.waitFor();
    assert.equal(await show.evaluate(element => element === document.activeElement), true);
    assert.equal(await page.evaluate(() => window.auraTestAbortedMemoryReads), 1);
    await show.click();
    const freshConcept = panel.getByText("Ortak kavramlar: yeni sentetik kavram");
    await freshConcept.waitFor();
    const setAside = panel.getByRole("button", { name: "Bu incelemede kenara al", exact: true });
    const undo = panel.getByRole("button", { name: "Son kenara almayı geri al", exact: true });
    await setAside.press("Enter");
    await panel.getByText(/tüm öneriler kenara alındı/).waitFor();
    assert.equal(await freshConcept.count(), 0);
    assert.equal(await panel.getByText(/tüm öneriler kenara alındı/).evaluate(e => e === document.activeElement), true);
    assert.equal(reads.length, 2);
    await undo.press("Enter");
    await freshConcept.waitFor();
    assert.equal(await undo.count(), 0);
    assert.equal(reads.length, 2);
    await setAside.click();
    await undo.waitFor();
    releaseSlow();
    assert.doesNotMatch(await panel.innerText(), /iptal edilmiş deneme/);
    await panel.getByRole("button", { name: "Önerileri gizle" }).click();
    await show.waitFor();
    assert.equal(await freshConcept.count(), 0);
    await show.click();
    await freshConcept.waitFor();
    assert.equal(await undo.count(), 0);
    await panel.getByRole("button", { name: "Önerileri yenile", exact: true }).click();
    const denied = panel.getByRole("alert");
    await denied.waitFor();
    assert.match(await denied.innerText(), /bu hafıza kapsamına erişimi yok/);
    assert.doesNotMatch(await panel.innerText(), /özel hata ayrıntısı|yeni sentetik kavram/);
    assert.deepEqual(reads, [["GET", "50"], ["GET", "50"], ["GET", "50"], ["GET", "50"]]);
  } finally {
    await browser.close();
  }
});
