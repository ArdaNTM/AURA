/** Two independent Chromium contexts against the compiled /cihaz and real HTTPS gateway. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
process.stdin.setEncoding("utf8");
let fixture = "";
for await (const chunk of process.stdin) fixture += chunk;
const { url, desktopKey, tabletKey, rejectedKey, question, followup } = JSON.parse(fixture);
const { chromium } = createRequire(import.meta.url)(process.env.AURA_TEST_PLAYWRIGHT ?? "playwright");
const browser = await chromium.launch({
  executablePath: process.env.AURA_TEST_CHROMIUM,
  args: ["--disable-dev-shm-usage", "--disable-gpu"],
});
const reply = "/chat/reply";
const save = "Bu konuşma parçasını kaydet";
const open = "Kayıtlı konuşma parçalarını aç";
const resume = "Bu kayıttan devam et";
try {
  const desktop = await browser.newContext({ ignoreHTTPSErrors: true });
  const tablet = await browser.newContext({ ignoreHTTPSErrors: true, viewport: { width: 390, height: 844 } });
  const desk = await desktop.newPage();
  const tab = await tablet.newPage();
  tab.setDefaultTimeout(15000);
  const keyOf = page => page.getByLabel("Bu cihazın sohbet anahtarı");
  const composerOf = page => page.getByLabel("Mesajın");
  const writes = [];
  tab.on("request", request => {
    const path = new URL(request.url()).pathname;
    if ([reply, "/chat/saved/save", "/chat/saved/delete"].includes(path)) {
      writes.push({ path, value: request.postDataJSON() });
    }
  });
  await Promise.all([desk.goto(url + "/cihaz"), tab.goto(url + "/cihaz")]);
  await keyOf(desk).fill(desktopKey);
  await composerOf(desk).fill(question);
  await desk.getByRole("button", { name: "Gönder", exact: true }).click();
  await desk.getByRole("button", { name: save }).click();
  await desk.getByText("Bu konuşma parçası kaydedildi.", { exact: true }).waitFor();

  await keyOf(tab).fill(rejectedKey);
  await tab.getByRole("button", { name: open }).click();
  await tab.getByText("Etkin bir hesap cihaz anahtarı gerekli.", { exact: true }).waitFor();
  assert.equal(await tab.getByRole("button", { name: resume }).count(), 0);

  await keyOf(tab).fill(tabletKey);
  const openSaved = () => tab.getByRole("button", { name: open }).click();
  const button = tab.getByRole("button", { name: resume });
  await openSaved();
  await button.click();
  const draft = composerOf(tab);
  const selected = tab.getByRole("region", { name: "Seçilen kayıtlı alıntılar" });
  assert.equal(await draft.inputValue(), question);
  assert.equal(await draft.evaluate(node => document.activeElement === node), true);
  assert.match(await selected.innerText(), /1 kayıt/);
  assert.equal(writes.length, 0);

  await draft.fill("Benim mevcut taslağım");
  await button.click();
  assert.equal(await draft.inputValue(), "Benim mevcut taslağım");
  assert.match(await selected.innerText(), /1 kayıt/);
  assert.equal(writes.length, 0);

  // The restored text and edited derivatives cannot carry across a credential boundary.
  await keyOf(tab).fill(rejectedKey);
  assert.equal(await draft.inputValue(), "");
  assert.equal(await selected.count(), 0);
  assert.equal(await button.count(), 0);

  await keyOf(tab).fill(tabletKey);
  await openSaved();
  await button.click();
  await draft.fill(followup);
  await tab.getByRole("button", { name: "Gönder", exact: true }).click();
  await tab.getByRole("button", { name: save }).waitFor();
  assert.equal(writes.length, 1);
  assert.equal(writes[0].path, reply);
  assert.deepEqual(Object.keys(writes[0].value).sort(), ["message", "saved_clip_id"]);
  assert.match(writes[0].value.saved_clip_id, /^[0-9a-f]{32}$/);
  assert.equal(writes[0].value.message, followup);
  assert.equal(await selected.count(), 0);
  await draft.fill("Bağımsız bir taslak");
  await keyOf(tab).fill(rejectedKey);
  assert.equal(await draft.inputValue(), "Bağımsız bir taslak", "a consumed clip cannot taint a fresh draft");

  await keyOf(tab).fill(tabletKey);
  await draft.fill("");
  await openSaved();
  await button.click();
  await draft.fill("");
  await draft.fill("Temizledikten sonra yeni taslak");
  await keyOf(tab).fill(rejectedKey);
  assert.equal(await draft.inputValue(), "Temizledikten sonra yeni taslak");
  assert.equal(writes.length, 1);
  assert.deepEqual(await tab.evaluate(() => [localStorage.length, sessionStorage.length]), [0, 0]);
  console.log("PASS: desktop save, second HTTPS device resume, rejected key, draft preservation, zero autosends, one-shot context.");
} finally {
  await browser.close();
}
