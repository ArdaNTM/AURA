// Run against the local AURA Vite entry point with a test-only API interception:
// AURA_UI_PORT=5189 npm run dev -- --host 127.0.0.1 --port 5189 --strictPort
// AURA_PLAYWRIGHT_MODULE=/absolute/path/to/playwright-core/index.mjs \
// AURA_TEST_URL=http://127.0.0.1:5189 node --test tests/local-product-camera-browser.mjs
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import test from "node:test";

const testUrl = process.env.AURA_TEST_URL ?? "http://127.0.0.1:5189";
const modulePath = process.env.AURA_PLAYWRIGHT_MODULE;

test("AURA's real image drawer only sends an explicitly confirmed frozen camera frame", { skip: !modulePath }, async () => {
  const { chromium } = await import(pathToFileURL(modulePath).href);
  const browser = await chromium.launch({
    executablePath: process.env.AURA_CHROMIUM ?? "/usr/bin/chromium",
    args: ["--no-sandbox", "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"],
  });
  try {
    const viewport = process.env.AURA_CAMERA_MOBILE === "1"
      ? { width: 390, height: 844 } : { width: 1200, height: 900 };
    const page = await browser.newPage({ viewport });
    page.setDefaultTimeout(7500);
    const browserErrors = [];
    page.on("pageerror", error => browserErrors.push(error.message));
    const requests = [];
    let releaseSlowReply;
    const slowReply = new Promise(resolve => { releaseSlowReply = resolve; });
    await page.route(url => url.origin === new URL(testUrl).origin && url.pathname.startsWith("/api/"), async route => {
      if (new URL(route.request().url()).pathname === "/api/vision/product-frame") {
        assert.equal(route.request().headers()["x-aura-product-frame-format"], "observation-v1");
        requests.push(route.request().postDataJSON());
        if (requests.length === 2) await slowReply;
        return route.fulfill({ json: {
          analysis: JSON.stringify(requests.length === 3 ? { status: "uncertain", description: "Rengi yeşil; türü net değil." }
            : requests.length === 4 ? { status: "no_product" }
            : requests.length === 5 ? { description: "Eski Core yanıtı." }
            : { status: "observed", description: "Yeşil renkli bir deneme nesnesi." }),
          provider: "local_ollama", cloud_used: false,
        } }).catch(() => { /* An already aborted fetch need not receive a reply. */ });
      }
      return route.fulfill({ status: 503, json: { detail: "Test backend unused" } });
    });
    await page.addInitScript(() => {
      const devices = navigator.mediaDevices;
      const get = devices.getUserMedia.bind(devices);
      window.auraTestTracks = [];
      window.auraTestConstraints = [];
      window.auraTestAborts = 0;
      window.auraTestDenyNext = false;
      const fetchOriginal = window.fetch.bind(window);
      window.fetch = (input, init) => {
        if (String(input) === "/api/vision/product-frame") {
          init.signal.addEventListener("abort", () => { window.auraTestAborts++; }, { once: true });
        }
        return fetchOriginal(input, init);
      };
      devices.getUserMedia = async constraints => {
        window.auraTestConstraints.push(constraints);
        if (window.auraTestDenyNext) {
          window.auraTestDenyNext = false;
          throw new DOMException("PRIVATE-CAMERA-IDENTIFIER", "NotAllowedError");
        }
        const stream = await get(constraints);
        window.auraTestTracks.push(...stream.getTracks());
        return stream;
      };
    });
    const landing = await page.goto(testUrl);
    assert.equal(landing.status(), 200);
    await page.getByLabel("Kısayollar", { exact: true }).click();
    const direct = page.getByRole("button", { name: "Görüntü stüdyosu", exact: true });
    try { await direct.click(); } catch (error) {
      throw new Error(`AURA görüntü girişine ulaşılamadı: ${browserErrors.join("; ")} :: ${(await page.locator("body").innerText()).slice(0, 1300)}`, { cause: error });
    }
    const panel = page.getByRole("region", { name: "Kameradan nesne tanıma" });
    assert.deepEqual(await page.evaluate(() => window.auraTestConstraints), []);
    const start = () => panel.getByRole("button", { name: "Kamerayı aç", exact: true }).click();
    const take = () => panel.getByRole("button", { name: "Tek kare al", exact: true }).click();
    const facing = panel.getByLabel("Kamera tercihi");
    assert.equal(await facing.inputValue(), "auto");
    await facing.selectOption("environment");
    await page.evaluate(() => { window.auraTestDenyNext = true; });
    assert.deepEqual(await page.evaluate(() => window.auraTestConstraints), []);
    await start();
    await panel.getByRole("status").filter({ hasText: "Kamera izni verilmedi." }).waitFor();
    assert.doesNotMatch(await panel.innerText(), /PRIVATE-CAMERA-IDENTIFIER/);
    assert.equal(await panel.getByRole("button", { name: "Tek kare al" }).count(), 0);
    assert.deepEqual(requests, []);
    assert.deepEqual(await page.evaluate(() => window.auraTestTracks), []);

    await facing.selectOption("user");
    assert.equal((await page.evaluate(() => window.auraTestConstraints)).length, 1);
    await start();
    await panel.getByText("Kamera açık", { exact: true }).waitFor();
    assert.equal(await facing.isDisabled(), true);
    const constraints = await page.evaluate(() => window.auraTestConstraints);
    assert.equal(constraints.length, 2);
    assert.deepEqual(constraints.map(value => value.video.facingMode), [{ ideal: "environment" }, { ideal: "user" }]);
    assert.ok(constraints.every(value => value.audio === false));
    assert.deepEqual(requests, []);
    await take();
    await panel.getByRole("img", { name: "Gönderilmek üzere seçilen kamera karesi" }).waitFor();
    const preview = await panel.getByRole("img").getAttribute("src");
    assert.deepEqual(await page.evaluate(() => window.auraTestTracks.map(track => track.readyState)), ["ended"]);
    assert.deepEqual(requests, []);
    await panel.getByRole("button", { name: "Bu kareyi yerel modele gönder", exact: true }).click();
    await panel.getByText("Modelin görsel gözlemi: Yeşil renkli bir deneme nesnesi.").waitFor();
    assert.deepEqual(requests, [{ image_base64: preview.split(",")[1], confirmed: true }]);
    assert.equal(await panel.getByRole("button", { name: "Kare incelendi" }).isDisabled(), true);

    await start();
    await take();
    await panel.getByRole("button", { name: "Kareyi sil", exact: true }).click();
    assert.equal(await panel.getByRole("img").count(), 0);
    assert.equal(requests.length, 1);

    await start();
    await panel.getByText("Kamera açık", { exact: true }).waitFor();
    const drawerNavigation = page.getByRole("navigation", { name: "Panel bölümleri" });
    await drawerNavigation.getByRole("button", { name: "Belgeler", exact: true }).click();
    assert.equal(await panel.count(), 0);
    assert.deepEqual(await page.evaluate(() => window.auraTestTracks.map(track => track.readyState)), ["ended", "ended", "ended"]);
    assert.equal(requests.length, 1);

    const imageTab = drawerNavigation.getByRole("button", { name: "Görüntü", exact: true });
    await imageTab.click();
    await start();
    await take();
    const submitted = page.waitForRequest(request => new URL(request.url()).pathname === "/api/vision/product-frame");
    await panel.getByRole("button", { name: "Bu kareyi yerel modele gönder", exact: true }).click();
    await submitted;
    await drawerNavigation.getByRole("button", { name: "Belgeler", exact: true }).click();
    await page.waitForFunction(() => window.auraTestAborts >= 1);
    releaseSlowReply();
    await imageTab.click();
    assert.equal(await panel.getByRole("img").count(), 0);
    assert.equal(await panel.getByText(/^Modelin görsel gözlemi:/).count(), 0);
    assert.equal(requests.length, 2);

    const retryWithNewFrame = async count => {
      const current = await page.evaluate(() => window.auraTestConstraints.length);
      const retry = panel.getByRole("button", { name: "Yeni kareyle dene", exact: true });
      assert.equal(await panel.getByRole("button", { name: "Kamerayı aç", exact: true }).count(), 0);
      assert.equal(await panel.getByRole("button", { name: "Tek kare al", exact: true }).count(), 0);
      await retry.click();
      await panel.getByText("Kamera açık", { exact: true }).waitFor();
      assert.equal(await panel.getByRole("img").count(), 0);
      assert.equal(await retry.count(), 0);
      assert.equal(await page.evaluate(() => window.auraTestConstraints.length), current + 1);
      assert.equal(requests.length, count);
    };
    const send = () => panel.getByRole("button", { name: "Bu kareyi yerel modele gönder", exact: true }).click();
    await start();
    await take();
    assert.equal(requests.length, 2);
    await send();
    await panel.getByText("Nesne belirsiz: Rengi yeşil; türü net değil.", { exact: true }).waitFor();
    await panel.getByText(/Sonuç katalog doğrulaması değildir/).waitFor();
    assert.equal(await panel.getByRole("button", { name: "Kare incelendi" }).isDisabled(), true);
    assert.equal(requests.length, 3);
    await retryWithNewFrame(3);
    await take();
    assert.equal(requests.length, 3);
    await send();
    await panel.getByText("Model bu karede tanımlanabilir bir ürün belirleyemedi.", { exact: true }).waitFor();
    await panel.getByText(/Yeniden denemek için nesneyi tek başına/).waitFor();
    assert.equal(await panel.getByText(/^Modelin görsel gözlemi:/).count(), 0);
    assert.equal(requests.length, 4);
    await retryWithNewFrame(4);
    await take();
    assert.equal(requests.length, 4);
    await send();
    await panel.getByText("Model tahmini (belirsizlik bildirilmedi): Eski Core yanıtı.", { exact: true }).waitFor();
    assert.equal(requests.length, 5);
    assert.deepEqual(await page.evaluate(() => window.auraTestTracks.map(track => track.readyState)), Array(7).fill("ended"));
  } finally {
    await browser.close();
  }
});
