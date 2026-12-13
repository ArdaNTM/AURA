/** Apply to compiled /cihaz served by authenticated gateway, with file/PG tasks and clips enabled. */
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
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
const button = (page, name) => page.getByRole("button", { name, exact: true });
const keyOf = page => page.getByLabel("Bu cihazın sohbet anahtarı");
const question = "İzmir ve Iğdır için öneri verir misin?";
const task = "Türkçe toplantı notlarını hazırla";
const createTask = async page => {
  await button(page, "Görev listesini aç").click();
  await page.getByLabel("Görev başlığı", { exact: true }).fill(task);
  await button(page, "Görev ekle").click();
  await page.getByText("Görev eklendi.", { exact: true }).waitFor();
};
try {
  const desktop = await browser.newContext({ ignoreHTTPSErrors: true });
  const tablet = await browser.newContext({ ignoreHTTPSErrors: true, viewport: { width: 390, height: 844 } });
  const desk = await desktop.newPage();
  const tab = await tablet.newPage();
  await Promise.all([desk.goto(url + "/cihaz"), tab.goto(url + "/cihaz")]);
  await keyOf(desk).fill(desktopKey);
  await desk.getByLabel("Mesajın").fill(question);
  await button(desk, "Gönder").click();
  await button(desk, "Bu konuşma parçasını kaydet").click();
  await desk.getByText("Bu konuşma parçası kaydedildi.", { exact: true }).waitFor();
  await createTask(desk);

  await keyOf(tab).fill(tabletKey);
  const localDraft = "Geçici metni dışa aktarma.";
  await tab.getByLabel("Mesajın").fill(localDraft);
  const open = () => tab.getByText("Hesap verilerini dışa aktar", { exact: true }).click();
  const tasks = () => tab.getByLabel("Kişisel görevleri ekle").check();
  const clips = () => tab.getByLabel("Kayıtlı konuşmaları ekle").check();
  const prepare = () => button(tab, "Dışa aktarımı hazırla").click();
  const pending = tab.getByRole("group", { name: "Hazırlanan dışa aktarım" });
  const download = () => Promise.all([
    tab.waitForEvent("download"), button(tab, "JSON dosyasını indir").click(),
  ]).then(async ([file]) => JSON.parse(await readFile(await file.path(), "utf8")));
  const observed = [];
  tab.on("request", r => {
    if (r.method() === "POST") observed.push([new URL(r.url()).pathname, r.postData()]);
  });
  await open();
  await tasks();
  assert.equal(observed.length, 0, "selection should not fetch");
  await prepare();
  await pending.getByText("Kişisel görev: 1", { exact: true }).waitFor();
  assert.deepEqual(await download(), { version: 1, tasks: [{ title: task, completed: false }] });
  await clips();
  await prepare();
  await pending.getByText("Kayıtlı konuşma: 1", { exact: true }).waitFor();
  const both = await download();
  assert.deepEqual(both.tasks, [{ title: task, completed: false }]);
  assert.equal(both.clips[0].message, question);
  assert.equal(typeof both.clips[0].answer, "string");
  assert.deepEqual(Object.keys(both.clips[0]).sort(), ["answer", "message"]);
  assert.ok(!JSON.stringify(both).includes(localDraft));
  assert.deepEqual(observed, [["/chat/tasks/list", "{}"], ["/chat/saved/list", "{}"], ["/chat/tasks/list", "{}"]]);

  await prepare();
  await pending.getByText("Kayıtlı konuşma: 1", { exact: true }).waitFor();
  await keyOf(tab).fill(rejectedKey);
  assert.equal(await button(tab, "JSON dosyasını indir").count(), 0, "key change must remove ready download");
  await open();
  await clips();
  await prepare();
  await tab.getByText("Etkin bir hesap cihaz anahtarı gerekli.", { exact: true }).waitFor();
  assert.equal(await button(tab, "JSON dosyasını indir").count(), 0);
  assert.deepEqual(await tab.evaluate(() => [localStorage.length, sessionStorage.length]), [0, 0]);
  console.log("PASS: one account, separate authenticated devices; subset and combined JSON downloads, changed/invalid key fails closed, no implicit writes.");
} finally {
  await browser.close();
}
