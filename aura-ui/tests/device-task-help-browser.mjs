/** Two Chromium contexts using compiled /cihaz against the HTTPS device gateway. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
process.stdin.setEncoding("utf8");
let fixture = "";
for await (const chunk of process.stdin) fixture += chunk;
const { url, desktopKey, tabletKey, rejectedKey } = JSON.parse(fixture);
const { chromium } = createRequire(import.meta.url)(process.env.AURA_TEST_PLAYWRIGHT ?? "playwright");
const browser = await chromium.launch({
  executablePath: process.env.AURA_TEST_CHROMIUM,
  args: ["--disable-dev-shm-usage", "--disable-gpu"],
});
try {
  const desktop = await browser.newContext({ ignoreHTTPSErrors: true });
  const tablet = await browser.newContext({ ignoreHTTPSErrors: true, viewport: { width: 390, height: 844 } });
  const desk = await desktop.newPage();
  const tab = await tablet.newPage();
  const keyOf = page => page.getByLabel("Bu cihazın sohbet anahtarı");
  const button = (page, name) => page.getByRole("button", { name, exact: true });
  const title = "Yarınki planı hazırla";
  const draft = tab.getByLabel("Mesajın");
  const help = button(tab, "AURA’dan yardım iste");
  const outbound = [];
  tab.on("request", request => {
    const path = new URL(request.url()).pathname;
    if (path === "/chat/reply") outbound.push(request.postDataJSON());
    else if (path.startsWith("/chat/tasks/") && !path.endsWith("/list")) outbound.push(path);
  });

  await Promise.all([desk.goto(url + "/cihaz"), tab.goto(url + "/cihaz")]);
  await keyOf(desk).fill(desktopKey);
  await button(desk, "Görev listesini aç").click();
  await desk.getByLabel("Görev başlığı", { exact: true }).fill(title);
  await button(desk, "Görev ekle").click();
  await desk.getByText("Görev eklendi.", { exact: true }).waitFor();

  await keyOf(tab).fill(rejectedKey);
  await button(tab, "Görev listesini aç").click();
  await tab.getByText("Etkin bir hesap cihaz anahtarı gerekli.", { exact: true }).waitFor();
  assert.equal(await help.count(), 0);

  await keyOf(tab).fill(tabletKey);
  const open = () => button(tab, "Görev listesini aç").click();
  await open();
  await draft.fill("Ayrı taslağım");
  await help.waitFor();
  assert.equal(await help.isDisabled(), true);
  await draft.fill("");
  await help.click();
  const expected = "Bu görev için uygulanabilir bir plan öner. Görevi benim adıma yürütme.\n\nGörev başlığı: " + title;
  assert.equal(await draft.inputValue(), expected);
  assert.equal(await draft.evaluate(node => document.activeElement === node), true);
  assert.deepEqual(outbound, []);

  await draft.fill(expected + " Kısa tut.");
  await keyOf(tab).fill(rejectedKey);
  assert.equal(await draft.inputValue(), "");
  assert.equal(await help.count(), 0);
  await keyOf(tab).fill(tabletKey);
  await open();
  await help.click();
  await button(tab, "Gönder").click();
  await tab.getByText("AURA: Merhaba, test yanıtı.", { exact: true }).waitFor();
  assert.deepEqual(outbound, [{ message: expected }]);

  await button(desk, "Tamamlandı işaretle").click();
  await desk.getByText("Görev tamamlandı.", { exact: true }).waitFor();
  await button(tab, "Görev listesini yenile").click();
  await tab.getByText("(Tamamlandı)", { exact: true }).waitFor();
  assert.equal(await help.count(), 0);
  assert.deepEqual(await tab.evaluate(() => [localStorage.length, sessionStorage.length]), [0, 0]);
  console.log("PASS: authenticated second device task → reviewed draft → manual send; no autonomous action.");
} finally {
  await browser.close();
}
