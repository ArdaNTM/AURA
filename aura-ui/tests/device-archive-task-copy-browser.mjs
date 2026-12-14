/** Exact compiled /cihaz against the authenticated gateway, with a disposable same-account PC/tablet. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { sealAccountArchive } from "../src/devices/accountArchive.ts";

process.stdin.setEncoding("utf8");
let fixture = "";
for await (const chunk of process.stdin) fixture += chunk;
const { url, desktopKey, tabletKey, rejectedKey } = JSON.parse(fixture);
const { chromium } = createRequire(import.meta.url)(process.env.AURA_TEST_PLAYWRIGHT ?? "playwright");
const browser = await chromium.launch({ executablePath: process.env.AURA_TEST_CHROMIUM,
  args: ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"] });
const button = (page, name) => page.getByRole("button", { name, exact: true });
const key = (page) => page.getByLabel("Bu cihazın sohbet anahtarı");
const titles = ["İstanbul gezi notları", "Iğdır için plan", "Üçüncü açık iş", "Çarşamba ajandası"];
const archiveLabel = "Şifreli arşivi bu cihazda aç";
const phrase = "açık mavi yolu izleyen yağmur";
const archive = await sealAccountArchive({ version: 1,
  tasks: [...titles.map(title => ({ title, completed: false })), { title: "Tamamlanmış özel görev", completed: true }],
  clips: [{ message: "Özel örnek konuşma", answer: "Sunucuya dönmez." }],
}, phrase);

try {
  const operator = await browser.newContext({ ignoreHTTPSErrors: true });
  const peer = await browser.newContext({ ignoreHTTPSErrors: true, viewport: { width: 390, height: 844 } });
  const page = await operator.newPage(), tab = await peer.newPage();
  await Promise.all([page.goto(url + "/cihaz"), tab.goto(url + "/cihaz")]);
  await key(page).fill(desktopKey);
  await key(tab).fill(tabletKey);
  const calls = [];
  page.on("request", r => { if (r.method() === "POST") calls.push([new URL(r.url()).pathname, r.postDataJSON()]); });
  const area = page.getByRole("region", { name: "Arşivden açık görevleri kopyala" });
  const copy = () => button(page, "Onayla ve açık görevleri kopyala");
  async function open(password) {
    await page.getByText(archiveLabel, { exact: true }).click();
    await page.getByLabel("Şifreli AURA dosyası").setInputFiles({
      name: "local.aura-archive", mimeType: "application/json", buffer: Buffer.from(archive),
    });
    await page.getByLabel("Arşiv açma parolası").fill(password);
    await button(page, "Arşivi aç").click();
  }
  await open(phrase);
  await area.getByRole("checkbox", { name: titles[1], exact: true }).check();
  await area.getByRole("checkbox", { name: titles[0], exact: true }).check();
  assert.equal(await area.getByRole("checkbox", { name: "Tamamlanmış özel görev" }).count(), 0);
  await button(page, "Kopyalanacak görevleri incele").click();
  await copy().waitFor();
  assert.equal(calls.length, 0, "selection and passphrase stay local");
  await key(page).fill(rejectedKey);
  await area.waitFor({ state: "detached" });
  assert.equal(calls.filter(([path]) => path === "/chat/tasks/create-list").length, 0);

  await key(page).fill(desktopKey);
  await open(phrase);
  const select = title => area.getByRole("checkbox", { name: title, exact: true }).check();
  await select(titles[1]);
  await select(titles[0]);
  await button(page, "Kopyalanacak görevleri incele").click();
  // Changing the selected set invalidates the previously reviewed batch.
  await area.getByRole("checkbox", { name: titles[1], exact: true }).uncheck();
  assert.equal(await copy().count(), 0);
  await select(titles[1]);
  await button(page, "Kopyalanacak görevleri incele").click();
  await copy().click();
  await area.getByText("2 görev eklendi. Görmek için görev listesini yenile.", { exact: true }).waitFor();
  const writes = () => calls.filter(([path]) => path === "/chat/tasks/create-list").map(([, body]) => body);
  assert.deepEqual(writes(), [{ titles: titles.slice(0, 2) }]);
  await button(tab, "Görev listesini aç").click();
  const list = tab.getByRole("region", { name: "Kişisel görevler" });
  await list.getByText(titles[0], { exact: false }).waitFor();
  await list.getByText(titles[1], { exact: false }).waitFor();
  assert.equal(await list.getByText("Tamamlanmış özel görev", { exact: false }).count(), 0);
  assert.equal(await list.getByText(titles[2], { exact: false }).count(), 0);

  // One existing title prevents even the new title from being added.
  await select(titles[0]); await select(titles[2]);
  await button(page, "Kopyalanacak görevleri incele").click();
  await copy().click();
  await area.getByText(/^Hiçbir görev eklenmedi/).waitFor();
  await button(tab, "Görev listesini yenile").click();
  assert.equal(await list.getByText(titles[2], { exact: false }).count(), 0);

  // Server commits exactly once; a dropped response cannot trigger a replay.
  await area.getByRole("checkbox", { name: titles[0], exact: true }).uncheck();
  await select(titles[3]);
  await page.route("**/chat/tasks/create-list", async route => {
    const response = await route.fetch();
    assert.equal(response.status(), 200);
    await route.abort();
  });
  await button(page, "Kopyalanacak görevleri incele").click();
  await copy().click();
  await area.getByText(/^Kayıt doğrulanamadı/).waitFor();
  assert.equal(await button(page, "Kopyalanacak görevleri incele").isDisabled(), true);
  assert.equal(writes().length, 3);
  await button(tab, "Görev listesini yenile").click();
  await list.getByText(titles[3], { exact: false }).waitFor();
  assert.equal(await list.getByText(titles[2], { exact: false }).count(), 1);
  assert.equal(await list.getByText(titles[3], { exact: false }).count(), 1);
  console.log("PASS: real encrypted local archive; selected text-only atomic restore through existing TLS route; separate same-account context; rekey/stale preview/duplicates/lost acknowledgment controlled.");
} finally {
  await browser.close();
}
