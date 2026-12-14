/** Optional actual AURA UI check using Chromium fake capture and endpoint fixtures. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)(process.env.AURA_TEST_PLAYWRIGHT ?? "playwright");
const origin = process.env.AURA_TEST_URL || "http://127.0.0.1:5198";
const browser = await chromium.launch({
  executablePath: process.env.AURA_TEST_CHROMIUM,
  args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"],
});
try {
  const page = await browser.newPage({ viewport: process.env.AURA_TEST_MOBILE === "1"
    ? { width: 390, height: 844 } : { width: 1280, height: 900 } });
  page.setDefaultTimeout(7500);
  const plans = [], replies = [], sessionSpeech = [];
  let recognition = 0, duplex = 0;
  const shortTranscript = "Mikrofon deneme cümlesi.";
  const longTranscript = Array.from({ length: 28 }, (_, i) => `Deneme satırı ${i + 1}.`).join("\n");
  await page.route(url => url.origin === origin && url.pathname.startsWith("/api/"), async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/assistant/respond/stream") return route.fulfill({ status: 404 });
    if (path === "/api/speech/transcribe") {
      recognition++;
      return route.fulfill({ json: { text: recognition === 1 ? longTranscript : shortTranscript, language: "tr" } });
    }
    if (path === "/api/speech/health") return route.fulfill({ json: {
      full_duplex_available: true, sherpa_onnx: { enabled: false, available: false },
      tts_readiness: { registered: false, turkish_config_validated: false },
    } });
    if (path === "/api/speech/sessions") {
      const body = route.request().postDataJSON();
      assert.equal(body.confirmed, true);
      return route.fulfill({ json: { session_id: body.session_id, state: "listening" } });
    }
    if (path === "/api/speech/sessions/audio") {
      duplex++;
      assert.equal(route.request().postDataJSON().confirmed, true);
      return route.fulfill({ json: { transcript: "Çift yönlü deneme cümlesi." } });
    }
    if (path === "/api/speech/sessions/speak") {
      sessionSpeech.push(route.request().postDataJSON());
      return route.fulfill({ json: { ok: true } });
    }
    if (path === "/api/tasks/plan") {
      plans.push(route.request().postDataJSON().directive);
      return route.fulfill({ json: { resource_scope: "local-assistant", steps: [] } });
    }
    if (path === "/api/assistant/respond") {
      replies.push(route.request().postDataJSON().message);
      return route.fulfill({ json: { assistant_reply: "Onaylanan Türkçe yanıt.", model: "fixture", degraded: false } });
    }
    if (path === "/api/speech/synthesize") throw new Error("Unexpected fallback synthesis in this fixture");
    return route.fulfill({ status: 503, json: { detail: "Not used by this fixture" } });
  });
  await page.addInitScript(() => {
    window.EventSource = class {
      constructor() { setTimeout(() => this.onopen?.(), 0); }
      close() {}
    };
    let signalUntil = 0;
    window.testSpeech = () => { signalUntil = performance.now() + 380; };
    AnalyserNode.prototype.getFloatTimeDomainData = function (samples) {
      samples.fill(this.fftSize === 1024 && performance.now() < signalUntil ? 0.06 : 0);
    };
  });

  assert.equal((await page.goto(origin)).status(), 200);
  const shortcuts = page.getByLabel("Kısayollar", { exact: true });
  await shortcuts.click();
  await page.getByRole("button", { name: "Sesli yanıtı kapat", exact: true }).click();
  const review = page.getByRole("region", { name: "Ses metnini incele" });
  const transcript = review.getByRole("region", { name: "Algılanan ses metni", exact: true });
  const editButton = review.getByRole("button", { name: "Ses metnini düzelt", exact: true });
  const editor = review.getByRole("textbox", { name: "Ses metnini düzelt", exact: true });
  const saveEdit = review.getByRole("button", { name: "Düzeltmeyi uygula", exact: true });
  const capture = async expected => {
    await page.getByRole("button", { name: "Konuş", exact: true }).click();
    const stop = page.getByRole("button", { name: "Dinlemeyi durdur", exact: true });
    await stop.waitFor();
    await page.waitForTimeout(140);
    await stop.click();
    await transcript.waitFor();
    assert.equal(await transcript.textContent(), expected);
  };
  await capture(longTranscript);
  assert.deepEqual(plans, []);
  await transcript.focus();
  assert.equal(await transcript.evaluate(el => el.scrollHeight > el.clientHeight), true);
  await page.keyboard.press("ArrowDown");
  await page.waitForFunction(() => document.activeElement?.scrollTop > 0);
  await page.keyboard.press("Enter");
  assert.deepEqual(plans, []);
  const composer = page.getByLabel("AURA komutu");
  await page.getByText("Yazarak devam et", { exact: true }).click();
  await composer.fill("Mevcut yazılı taslak");
  assert.equal(await review.getByRole("button", { name: "Bu metni gönder", exact: true }).count(), 0);
  await editButton.click();
  assert.equal(await editor.evaluate(el => el === document.activeElement), true);
  assert.equal(await editor.inputValue(), longTranscript);
  await editor.fill("Gönderilmemesi gereken düzenleme");
  await page.keyboard.press("Enter");
  assert.deepEqual(plans, []);
  assert.equal(await composer.inputValue(), "Mevcut yazılı taslak");
  await review.getByRole("button", { name: "Düzenlemeyi iptal et", exact: true }).click();
  assert.equal(await transcript.textContent(), longTranscript);
  await page.waitForFunction(() => document.activeElement?.textContent === "Ses metnini düzelt");
  const restore = review.getByRole("button", { name: "İlk algılanan metne dön", exact: true });
  assert.equal(await restore.count(), 0);
  for (const localEdit of ["İlk düzeltme.", "İkinci düzeltme."]) {
    await editButton.click();
    await editor.fill(localEdit);
    await saveEdit.click();
    assert.equal(await transcript.textContent(), localEdit);
  }
  assert.equal(await review.getByText("Düzeltilen ses metni onay bekliyor", { exact: false }).isVisible(), true);
  const compare = review.getByText("İlk metinle karşılaştır", { exact: true });
  const original = review.getByRole("region", { name: "İlk algılanan ses metni", exact: true });
  assert.equal(await original.isVisible(), false);
  await compare.focus();
  await page.keyboard.press("Enter");
  await original.waitFor();
  assert.equal(await original.textContent(), longTranscript);
  assert.equal(await transcript.textContent(), "İkinci düzeltme.");
  assert.equal(await composer.inputValue(), "Mevcut yazılı taslak");
  await original.focus();
  await page.keyboard.press("ArrowDown");
  await page.waitForFunction(() => document.activeElement?.scrollTop > 0);
  assert.deepEqual(plans, []);
  assert.deepEqual(replies, []);
  await compare.click();
  assert.equal(await original.isVisible(), false);
  assert.equal(await transcript.textContent(), "İkinci düzeltme.");
  await restore.click();
  await page.waitForFunction(() => document.activeElement?.getAttribute("aria-label") === "Algılanan ses metni");
  assert.equal(await transcript.textContent(), longTranscript);
  assert.equal(await restore.count(), 0);
  assert.deepEqual(plans, []);
  assert.deepEqual(replies, []);
  assert.equal(await composer.inputValue(), "Mevcut yazılı taslak");
  await review.getByRole("button", { name: "Ses metnini bırak", exact: true }).click();
  assert.equal(await composer.inputValue(), "Mevcut yazılı taslak");
  assert.deepEqual(plans, []);
  await composer.fill("");
  await capture(shortTranscript);
  assert.deepEqual(plans, []);
  await editButton.click();
  await editor.fill(" ");
  assert.equal(await saveEdit.isDisabled(), true);
  await editor.fill("a".repeat(4001));
  assert.equal(await saveEdit.isDisabled(), true);
  const correctedTranscript = "Mikrofon denemesi düzeltildi.";
  await editor.fill(correctedTranscript);
  await saveEdit.click();
  assert.equal(await transcript.textContent(), correctedTranscript);
  assert.deepEqual(plans, []);
  await page.waitForFunction(() => document.activeElement?.getAttribute("aria-label") === "Algılanan ses metni");
  await page.keyboard.press("Tab");
  const send = review.getByRole("button", { name: "Bu metni gönder", exact: true });
  assert.equal(await send.evaluate(el => el === document.activeElement), true);
  await page.keyboard.press("Space");
  await review.waitFor({ state: "hidden" });
  await page.waitForFunction(() => document.body.textContent.includes("Son sohbet yanıtı zamanlaması"));
  assert.deepEqual(plans, [correctedTranscript]);
  assert.deepEqual(replies, plans);

  const enableSpeech = page.getByRole("button", { name: "Sesli yanıtı aç", exact: true });
  if (!await enableSpeech.isVisible()) await shortcuts.click();
  await enableSpeech.click();
  const voiceOptions = page.getByRole("button", { name: "Sohbet ve ses", exact: true });
  if (!await voiceOptions.isVisible()) await shortcuts.click();
  await voiceOptions.click();
  await page.getByRole("button", { name: "MİKROFON + SESİ BAŞLAT" }).click();
  await page.getByText("MİKROFON DİNLİYOR", { exact: true }).waitFor();
  await page.keyboard.press("Escape");
  await page.evaluate(() => window.testSpeech());
  await review.getByText("Çift yönlü deneme cümlesi.", { exact: true }).waitFor();
  assert.equal(plans.length, 1);
  assert.equal(sessionSpeech.length, 0);
  await review.getByRole("button", { name: "Bu metni gönder", exact: true }).click();
  await review.waitFor({ state: "hidden" });
  await page.getByText("Son ses metni zamanlaması", { exact: true }).click();
  await page.getByText("Ses metni → inceleme seçimin", { exact: true }).waitFor();
  await page.waitForFunction(() => document.body.textContent.includes("Son sohbet yanıtı zamanlaması"));
  assert.deepEqual(plans, [correctedTranscript, "Çift yönlü deneme cümlesi."]);
  assert.deepEqual(replies, plans);
  assert.equal(sessionSpeech.length, 1);
  assert.equal(sessionSpeech[0].confirmed, true);
  assert.equal(sessionSpeech[0].text, "Onaylanan Türkçe yanıt.");
  assert.equal(recognition, 2);
  assert.equal(duplex, 1);
  console.log(JSON.stringify({ kind: "synthetic_voice_review_send", recorded: recognition + duplex,
    approvedPlanRequests: plans.length, activeSessionSpeech: sessionSpeech.length, draftPreserved: true, explicitCorrection: true, restoredInitialTranscript: true, comparedWithoutReplacing: true }));
} finally {
  await browser.close();
}
