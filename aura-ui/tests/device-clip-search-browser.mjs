/** Two independent Chromium contexts against the compiled /cihaz and real HTTPS gateway. */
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
const question = "İzmir ve Iğdır için öneri verir misin?";
const unrelated = "Kütüphane saatleri";
const button = (page, name) => page.getByRole("button", { name, exact: true });
const keyOf = page => page.getByLabel("Bu cihazın sohbet anahtarı");
try {
  const desktop = await browser.newContext({ ignoreHTTPSErrors: true });
  const tablet = await browser.newContext({ ignoreHTTPSErrors: true, viewport: { width: 390, height: 844 } });
  const desk = await desktop.newPage();
  const tab = await tablet.newPage();
  tab.setDefaultTimeout(15000);
  const outgoing = [];
  tab.on("request", request => {
    const path = new URL(request.url()).pathname;
    if (path.startsWith("/chat/saved/") || path === "/chat/reply") {
      outgoing.push([path, request.postDataJSON()]);
    }
  });

  await Promise.all([desk.goto(url + "/cihaz"), tab.goto(url + "/cihaz")]);
  await keyOf(desk).fill(desktopKey);
  for (const [index, title] of [unrelated, question].entries()) {
    await desk.getByLabel("Mesajın").fill(title);
    await button(desk, "Gönder").click();
    await button(desk, "Bu konuşma parçasını kaydet").nth(index).click();
    await desk.getByText("Bu konuşma parçası kaydedildi.", { exact: true }).waitFor();
  }

  await keyOf(tab).fill(tabletKey);
  const open = () => button(tab, "Kayıtlı konuşma parçalarını aç").click();
  await open();
  const history = tab.getByRole("region", { name: "Kayıtlı konuşma parçaları" });
  const search = history.getByRole("searchbox", { name: "Kayıtlarda ara" });
  await search.waitFor();
  assert.equal(await button(history, "Bu kayıttan devam et").count(), 2);

  await search.fill("I\u0307ZMİR  IĞDIR YANITI");
  await history.getByText("1 / 2 kayıt eşleşiyor.", { exact: true }).waitFor();
  assert.equal(await history.getByText("Sen: " + question, { exact: true }).count(), 1);
  assert.equal(await history.getByText("Sen: " + unrelated, { exact: true }).count(), 0);
  await button(history, "Bu kayıttan devam et").click();

  const draft = tab.getByLabel("Mesajın");
  assert.equal(await draft.inputValue(), question);
  await search.fill("yok-böyle-kayıt");
  await history.getByText("Aramaya uyan kayıt yok.", { exact: true }).waitFor();
  const selected = tab.getByRole("region", { name: "Seçilen kayıtlı alıntılar" });
  assert.match(await selected.innerText(), /1 kayıt/);
  assert.deepEqual(outgoing, [["/chat/saved/list", {}]], "query, clip or draft never sent on search");

  const close = button(history, "Kayıt görünümünü kapat");
  await close.evaluate(element => element.click());
  assert.equal(await selected.count(), 1, "an artificial click must not dismiss the review");
  await close.click();
  assert.equal(await search.count(), 0);
  assert.equal(await selected.count(), 0);
  assert.equal(await draft.inputValue(), "", "the account-derived draft is cleared");
  assert.deepEqual(outgoing, [["/chat/saved/list", {}]], "closing performs no additional network request");

  await draft.fill("Bağımsız bir taslak");
  await open();
  await search.waitFor();
  await button(history, "Bu kayıttan devam et").first().click();
  await close.click();
  assert.equal(await draft.inputValue(), "Bağımsız bir taslak", "a manually written draft is preserved");

  await keyOf(tab).fill(rejectedKey);
  assert.equal(await draft.inputValue(), "");
  assert.equal(await selected.count(), 0);
  assert.equal(await search.count(), 0);
  await open();
  await tab.getByText("Etkin bir hesap cihaz anahtarı gerekli.", { exact: true }).waitFor();
  assert.equal(await search.count(), 0);
  await keyOf(tab).fill(tabletKey);
  await open();
  await search.waitFor();
  assert.equal(await search.inputValue(), "");
  assert.equal(await button(history, "Bu kayıttan devam et").count(), 2);
  assert.deepEqual(await tab.evaluate(() => [localStorage.length, sessionStorage.length]), [0, 0]);
  assert.deepEqual(outgoing, Array(4).fill(["/chat/saved/list", {}]));
  console.log("PASS: Turkish Unicode search over both sides; no search/draft uploads; key reset clears query/context.");
} finally {
  await browser.close();
}
