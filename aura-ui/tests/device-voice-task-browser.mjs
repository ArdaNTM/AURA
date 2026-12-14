/** Test an explicitly reviewed WAV-to-task flow against a real scoped HTTPS task store. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
process.stdin.setEncoding("utf8");
let fixture = "";
for await (const chunk of process.stdin) fixture += chunk;
const { url, desktopKey, tabletKey } = JSON.parse(fixture);
const { chromium } = createRequire(import.meta.url)(process.env.AURA_TEST_PLAYWRIGHT ?? "playwright");
const browser = await chromium.launch({ executablePath: process.env.AURA_TEST_CHROMIUM,
  args: ["--disable-dev-shm-usage", "--disable-gpu"] });
const wav = Buffer.alloc(44 + 64000);
wav.write("RIFF");
wav.writeUInt32LE(wav.length - 8, 4);
wav.write("WAVEfmt ", 8);
wav.writeUInt32LE(16, 16);
wav.writeUInt16LE(1, 20);
wav.writeUInt16LE(1, 22);
wav.writeUInt32LE(16000, 24);
wav.writeUInt32LE(32000, 28);
wav.writeUInt16LE(2, 32);
wav.writeUInt16LE(16, 34);
wav.write("data", 36);
wav.writeUInt32LE(64000, 40);
const first = "Görüşme notlarını hazırla.";
const second = "İzmir ve Iğdır için biletleri karşılaştır.";
const final = "İzmir ve Iğdır tren biletlerini karşılaştır";
const draft = "Ses kaydından görev başlığı";
const stage = "Görev taslağı hazırla";
const save = "İncelenen görevi listeye ekle";
const btn = (page, name) => page.getByRole("button", { name, exact: true });
const key = page => page.getByLabel("Bu cihazın sohbet anahtarı");
try {
  const desktop = await browser.newContext({ ignoreHTTPSErrors: true });
  const tablet = await browser.newContext({ ignoreHTTPSErrors: true, viewport: { width: 390, height: 844 } });
  const page = await desktop.newPage();
  const other = await tablet.newPage();
  const observed = [];
  page.on("request", r => {
    const route = new URL(r.url()).pathname;
    if (r.method() === "POST") observed.push([route, r.postData()]);
  });
  await page.route(url => url.pathname === "/chat/voice/transcribe-status" || url.pathname === "/chat/voice/transcribe",
    async route => {
      const auth = route.request().headers().authorization;
      if (new URL(route.request().url()).pathname.endsWith("-status")) {
        assert.ok([desktopKey, tabletKey].some(k => auth === "Bearer " + k));
        return route.fulfill({ json: { available: true } });
      }
      assert.equal(auth, "Bearer " + desktopKey);
      assert.deepEqual(route.request().postDataBuffer(), wav);
      return route.fulfill({ json: { text: first + "\n" + second } });
    });
  await Promise.all([page.goto(url + "/cihaz"), other.goto(url + "/cihaz")]);
  await key(page).fill(desktopKey);
  await key(other).fill(tabletKey);
  await page.getByText("WAV kaydını yazıya çevir", { exact: true }).click();
  await page.getByLabel("WAV dosyası", { exact: true }).setInputFiles({
    name: "test.wav", mimeType: "audio/wav", buffer: wav,
  });
  await btn(page, "Yazıya çevir").click();
  const transcript = page.getByLabel("Yazıya çevrilen kayıt");
  await transcript.waitFor();
  await btn(page, stage).click();
  await page.getByText("Görev başlığı için en fazla 160", { exact: false }).waitFor();
  assert.equal(await page.getByLabel(draft).count(), 0);
  await transcript.evaluate((el, start) => { el.focus(); el.setSelectionRange(start, el.value.length); }, first.length + 1);
  await btn(page, stage).click();
  const input = page.getByLabel(draft);
  assert.equal(await input.inputValue(), second);
  await btn(page, "Görev taslağından vazgeç").click();
  assert.equal(await input.count(), 0);
  assert.deepEqual(observed.map(x => x[0]), ["/chat/voice/transcribe-status", "/chat/voice/transcribe"]);
  await transcript.evaluate((el, start) => { el.focus(); el.setSelectionRange(start, el.value.length); }, first.length + 1);
  await btn(page, stage).click();
  await input.fill(final);
  await input.press("Enter");
  assert.equal(observed.length, 2, "editing and Enter must not submit");
  await btn(page, save).click();
  await page.getByText("Görev eklendi.", { exact: true }).waitFor();
  assert.deepEqual(observed.slice(2), [["/chat/tasks/create", JSON.stringify({ title: final })]]);
  await btn(other, "Görev listesini aç").click();
  await other.getByText(final, { exact: false }).waitFor();
  assert.equal(await page.getByLabel("Mesajın").inputValue(), "");
  assert.equal(await transcript.inputValue(), first + "\n" + second);
  const planStage = "Seçimden görev planı hazırla";
  const planReview = "Ses planını incele";
  const planApply = "İncelenen ses planını listeye ekle";
  const planInput = page.getByLabel("Ses kaydından plan başlıkları");
  const plan = ["Görüşme notlarını hazırla.", "Tren seferlerini karşılaştır."];
  await transcript.evaluate(el => { el.focus(); el.setSelectionRange(0, 0); });
  await btn(page, planStage).click();
  assert.equal(await planInput.count(), 0, "selection is mandatory");
  await transcript.evaluate(el => { el.focus(); el.select(); });
  await btn(page, planStage).click();
  assert.equal(await planInput.inputValue(), first + "\n" + second);
  await btn(page, planReview).click();
  await btn(page, planApply).waitFor();
  await planInput.fill(plan.join("\n"));
  assert.equal(await btn(page, planApply).count(), 0, "editing invalidates preview");
  await btn(page, planReview).click();
  await page.getByRole("region", { name: "İncelenen ses planı" }).getByText(plan[1], { exact: true }).waitFor();
  assert.equal(observed.filter(x => x[0] === "/chat/tasks/create-list").length, 0);
  await btn(page, planApply).click();
  await page.getByText("İncelenen görevlerin tamamı eklendi.", { exact: true }).waitFor();
  assert.deepEqual(observed.filter(x => x[0] === "/chat/tasks/create-list"),
    [["/chat/tasks/create-list", JSON.stringify({ titles: plan })]]);
  await btn(other, "Görev listesini yenile").click();
  await other.getByText(plan[1], { exact: false }).waitFor();
  const savedTitles = await other.getByRole("list").locator("li > p").allTextContents();
  assert.ok(savedTitles.findIndex(x => x.startsWith(plan[0])) < savedTitles.findIndex(x => x.startsWith(plan[1])));
  await transcript.evaluate(el => { el.focus(); el.select(); });
  await btn(page, planStage).click();
  await btn(page, planReview).click();
  await btn(page, planApply).waitFor();
  await key(page).fill(tabletKey);
  assert.equal(await planInput.count(), 0);
  assert.equal(await btn(page, planApply).count(), 0);
  assert.equal(observed.filter(x => x[0] === "/chat/tasks/create-list").length, 1);
  assert.equal(await input.count(), 0);
  assert.equal(observed.filter(x => x[0] === "/chat/tasks/create").length, 1);
  assert.deepEqual(await page.evaluate(() => [localStorage.length, sessionStorage.length]), [0, 0]);
  console.log("PASS: selected single title and edited multi-task plan persisted separately only on confirmation; same-account second device sees ordered tasks; rekey clears draft, no chat or browser storage.");
} finally {
  await browser.close();
}
