// Run against a disposable device-enabled HTTPS pair with native Whisper and
// Piper, an already-pinned local Ollama model and a public Turkish WAV fixture.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)(process.env.AURA_TEST_PLAYWRIGHT);
const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const { url, key } = JSON.parse(Buffer.concat(chunks).toString("utf8"));
const browser = await chromium.launch({
  executablePath: process.env.AURA_TEST_CHROMIUM,
  args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
    "--use-file-for-fake-audio-capture=" + process.env.AURA_TEST_FAKE_MIC_WAV,
    "--autoplay-policy=no-user-gesture-required", "--disable-dev-shm-usage", "--disable-gpu"],
});

try {
  const page = await browser.newPage({ ignoreHTTPSErrors: true, permissions: ["microphone"] });
  page.setDefaultTimeout(30_000);
  await page.addInitScript(() => {
    window.testTracks = [];
    const capture = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = async constraints => {
      const stream = await capture(constraints);
      window.testTracks.push(...stream.getTracks());
      return stream;
    };
    const play = HTMLMediaElement.prototype.play;
    window.testPlayback = 0;
    HTMLMediaElement.prototype.play = function (...args) {
      this.addEventListener("playing", () => { window.testPlayback = performance.now(); }, { once: true });
      return play.apply(this, args);
    };
  });

  const phaseNames = ["/chat/voice/transcribe", "/chat/reply", "/chat/voice/synthesize"];
  const requests = [];
  const responses = [];
  page.on("request", r => {
    const path = new URL(r.url()).pathname;
    if (phaseNames.includes(path)) requests.push([path, path === "/chat/reply" ? r.postDataJSON().reply_style : null]);
  });
  page.on("response", r => {
    if (phaseNames.includes(new URL(r.url()).pathname)) responses.push(r.status());
  });
  const heldButton = page.getByRole("button", { name: "Basılı tut ve konuş", exact: true });
  const optIn = page.getByRole("checkbox", { name: /Tek adımda sesli sohbet/ });
  const prep = async () => {
    assert.equal((await page.goto(url + "/cihaz")).status(), 200);
    await page.getByLabel("Bu cihazın sohbet anahtarı").fill(key);
    await page.getByText("WAV kaydını yazıya çevir", { exact: true }).click();
    await optIn.waitFor();
    assert.equal(await heldButton.count(), 0, "opt-in must be explicit");
    await optIn.check();
    await page.getByRole("checkbox", { name: /^Yeni yanıtları sesli oku/ }).check();
  };
  const hold = async () => {
    await heldButton.scrollIntoViewIfNeeded();
    const box = await heldButton.boundingBox();
    assert.ok(box);
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
  };
  const recording = page.getByText("Mikrofon açık. Düğmenin üzerinde bıraktığında kayıt yerel sohbete gönderilecek.", { exact: true });
  const waitStopped = () => page.waitForFunction(() => window.testTracks.every(track => track.readyState === "ended"));

  await prep();
  await heldButton.click();
  await waitStopped();
  assert.deepEqual(requests, [], "a quick click must not send a fragment");

  await hold();
  await recording.waitFor();
  await page.waitForTimeout(600);
  assert.deepEqual(requests, [], "recording must remain on the device while held");
  await page.mouse.move(2, 2);
  await page.mouse.up();
  await waitStopped();
  assert.deepEqual(requests, [], "release outside must discard even spoken audio");

  await hold();
  await recording.waitFor();
  await page.waitForTimeout(400);
  await page.keyboard.press("Escape");
  await page.mouse.up();
  await waitStopped();
  assert.deepEqual(requests, [], "Escape must invalidate the pending release");

  await hold();
  await recording.waitFor();
  await page.waitForTimeout(Number(process.env.AURA_TEST_MIC_MS ?? "5200"));
  assert.deepEqual(requests, [], "no silence-triggered submission");
  const released = await page.evaluate(() => performance.now());
  await page.mouse.up();
  await waitStopped();
  const chat = page.getByRole("log", { name: "Sohbet" });
  await chat.getByText(/^AURA: /).waitFor();
  await page.waitForFunction(() => window.testPlayback > 0);
  assert.deepEqual(requests, phaseNames.map((name, i) => [name, i === 1 ? "voice_short" : null]));
  assert.deepEqual(responses, [200, 200, 200]);
  const said = (await chat.getByText(/^Sen: /).innerText()).slice(5);
  assert.ok(said.trim().length > 4);
  console.log(JSON.stringify({ result: "hold_voice_played", requests: phaseNames, responses, transcript: said,
    release_to_browser_playing_ms: Math.round(await page.evaluate(() => window.testPlayback) - released),
    excluded: ["physical microphone", "physical speaker", "naturalness", "1-second production acceptance"] }));
  const followupBodies = [];
  page.on("request", r => {
    if (new URL(r.url()).pathname === "/chat/reply") followupBodies.push(r.postDataJSON());
  });
  const replyText = (await chat.getByText(/^AURA: /).innerText()).slice(6);
  if (process.env.AURA_TEST_VOICE_FOLLOWUP === "1") {
    await chat.getByRole("button", {name: "Sesli takip için seç", exact: true}).click();
    const context = page.getByRole("region", {name: "Sesli takip alıntısı"});
    await context.getByText("Sen: " + said, {exact: true}).waitFor();
    assert.deepEqual(followupBodies, []);
    await hold();
    await recording.waitFor();
    await page.waitForTimeout(Number(process.env.AURA_TEST_MIC_MS ?? "5200"));
    await page.mouse.up();
    await waitStopped();
    await chat.getByText(/^AURA: /).nth(1).waitFor();
    await context.waitFor({state: "hidden"});
    assert.equal(followupBodies.length, 1);
    assert.deepEqual(followupBodies[0].voice_context, {message: said, answer: replyText});
    await chat.getByText("Bu konuşma parçasını kaydet", {exact: true}).nth(1).waitFor();
    await hold();
    await recording.waitFor();
    await page.waitForTimeout(Number(process.env.AURA_TEST_MIC_MS ?? "5200"));
    await page.mouse.up();
    await waitStopped();
    await chat.getByText(/^AURA: /).nth(2).waitFor();
    assert.equal(followupBodies.length, 2);
    assert.equal("voice_context" in followupBodies[1], false);
    await page.getByText("Bu konuşma parçasını kaydet", {exact: true}).nth(2).waitFor();
    console.log(JSON.stringify({result: "one_explicit_voice_followup_only", turns: 3}));
  }
} finally {
  await browser.close();
}
