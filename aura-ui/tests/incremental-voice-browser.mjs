/** Real AURA browser path, controlled NDJSON and audible PCM fixtures. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)(process.env.AURA_TEST_PLAYWRIGHT ?? "playwright");
const origin = process.env.AURA_TEST_URL ?? "http://127.0.0.1:5205";
const rate = 24_000, frames = 4800;
const audio = Buffer.alloc(44 + frames * 2);
audio.write("RIFF", 0); audio.writeUInt32LE(audio.length - 8, 4); audio.write("WAVEfmt ", 8);
audio.writeUInt32LE(16, 16); audio.writeUInt16LE(1, 20); audio.writeUInt16LE(1, 22);
audio.writeUInt32LE(rate, 24); audio.writeUInt32LE(rate * 2, 28);
audio.writeUInt16LE(2, 32); audio.writeUInt16LE(16, 34); audio.write("data", 36);
audio.writeUInt32LE(frames * 2, 40);
for (let i = 0; i < frames; i++) audio.writeInt16LE(Math.round(4000 * Math.sin(i / 12)), 44 + i * 2);
const browser = await chromium.launch({ executablePath: process.env.AURA_TEST_CHROMIUM,
  args: ["--no-sandbox", "--autoplay-policy=no-user-gesture-required"],
});
const lead = "Kısa bir yanıt vermek için önce en önemli ayrıntıyı ele alalım,";
const tail = "sonra kalan seçenekleri birlikte değerlendirebiliriz.";
const audioPaths = process.env.AURA_TEST_CLAUSE_AUDIO_DIR;
const baseline = process.env.AURA_TEST_CLAUSE_BASELINE === "1";
const emojiBaseline = process.env.AURA_TEST_EMOJI_BASELINE === "1";
const emojiWav = process.env.AURA_TEST_EMOJI_WAV;
const cases = process.env.AURA_TEST_EMOJI_ONLY === "1" ? ["emoji"] : process.env.AURA_TEST_CLAUSE_ONLY === "1" ? ["lead-clause"]
  : ["success", "barge", "partial-error", "lead-clause", "length", "emoji"];
try {
  for (const mode of cases) {
    const page = await browser.newPage({ viewport: mode === "success" ? { width: 390, height: 844 } : { width: 1280, height: 900 } });
    const requested = [];
    let legacy = 0;
    await page.route(url => url.origin === origin && url.pathname.startsWith("/api/"), async route => {
      const path = new URL(route.request().url()).pathname;
      if (path === "/api/tasks/plan") return route.fulfill({ json: { resource_scope: "local-assistant", steps: [] } });
      if (path === "/api/assistant/respond") {
        legacy++;
        return route.fulfill({ status: 500 });
      }
      if (path === "/api/speech/synthesize") {
        const text = route.request().postDataJSON().text;
        requested.push(text);
        const clip = mode === "lead-clause" && audioPaths
          ? readFileSync(`${audioPaths}/${text === lead ? "lead" : text === tail ? "tail" : "full"}.wav`)
          : mode === "emoji" && emojiWav ? readFileSync(emojiWav) : audio;
        return route.fulfill({ json: { audio_base64: clip.toString("base64"), mime_type: "audio/wav" } });
      }
      return route.fulfill({ status: 503 });
    });
    await page.addInitScript(({ mode, lead, tail }) => {
      const nativeFetch = window.fetch.bind(window);
      const nativeStart = AudioBufferSourceNode.prototype.start;
      const state = window.incrementalVoice = { starts: 0, posts: 0, aborted: false, finished: false };
      AudioBufferSourceNode.prototype.start = function (...args) {
        state.starts++;
        state.firstAudioAt ??= performance.now();
        if (mode === "emoji") {
          const analyser = this.context.createAnalyser();
          const silent = this.context.createGain();
          analyser.fftSize = 256;
          silent.gain.value = 0;
          this.connect(analyser);
          analyser.connect(silent);
          silent.connect(this.context.destination);
          const samples = new Float32Array(analyser.fftSize);
          let ended = false;
          this.addEventListener("ended", () => { ended = true; silent.disconnect(); analyser.disconnect(); });
          const meter = () => {
            if (ended) return;
            analyser.getFloatTimeDomainData(samples);
            const rms = Math.sqrt(samples.reduce((sum, v) => sum + v * v, 0) / samples.length);
            if (rms > 0.003) {
              state.firstSignalAt = performance.now();
              state.terminalSeenAtFirstSignal = state.finished;
            } else requestAnimationFrame(meter);
          };
          requestAnimationFrame(meter);
        }
        return nativeStart.apply(this, args);
      };
      window.fetch = (input, options) => {
        if (String(input) !== "/api/assistant/respond/stream") return nativeFetch(input, options);
        state.posts++;
        if (options.method !== "POST") throw new Error("Missing speech request");
        const encoder = new TextEncoder();
        const body = new ReadableStream({
          start(controller) {
            const send = value => controller.enqueue(encoder.encode(JSON.stringify(value) + "\n"));
            send({ status: "waiting" });
            if (mode === "lead-clause") {
              state.leadAt = performance.now();
              send({ delta: lead + " so" });
              setTimeout(() => {
                if (state.aborted) return;
                state.finished = true;
                send({ delta: tail.slice(2) });
                send({ done: true, model: "fixture", finish_reason: "stop" });
                controller.close();
              }, 1200);
            } else if (mode === "emoji") {
              send({ delta: "İki iki kaç eder, 4. 😊" });
              state.leadAt = performance.now();
              send({ delta: "\n\nAma senin kafanımda" });
              setTimeout(() => {
                if (state.aborted) return;
                state.finished = true;
                send({ done: true, model: "fixture", finish_reason: "length" });
                controller.close();
              }, 1400);
            } else if (mode === "length") {
              send({ delta: "İki iki kaç eder, 4. 😊\n\nAma senin kafanımda" });
              send({ done: true, model: "fixture", finish_reason: "length" });
              controller.close();
            } else send({ delta: "İlk cümle tamam. İkinci" });
            window.finishIncrementalVoice = failure => {
              if (state.aborted) return;
              state.finished = true;
              if (failure) send({ error: "fixture", message: "Deneme akışı kesildi." });
              else {
                send({ delta: " cümle sonradan geldi." });
                send({ done: true, model: "fixture", finish_reason: "stop" });
              }
              controller.close();
            };
            options.signal.addEventListener("abort", () => {
              state.aborted = true;
              if (!state.finished) controller.error(new DOMException("İptal edildi.", "AbortError"));
            }, { once: true });
          },
        });
        return Promise.resolve(new Response(body, { headers: { "Content-Type": "application/x-ndjson" } }));
      };
    }, { mode, lead, tail });
    assert.equal((await page.goto(origin)).status(), 200);
    await page.getByText("Yazarak devam et", { exact: true }).click();
    await page.getByLabel("AURA komutu").fill("İki cümleyle Türkçe yanıt ver");
    await page.getByRole("button", { name: "Gönder", exact: true }).click();
    await page.waitForFunction(() => window.incrementalVoice.starts === 1);
    if (mode === "emoji") {
      await page.waitForFunction(() => window.incrementalVoice.firstSignalAt !== undefined);
      const measured = await page.evaluate(() => ({
        firstSignalMs: Math.round(window.incrementalVoice.firstSignalAt - window.incrementalVoice.leadAt),
        modelFinishedAtSignal: window.incrementalVoice.terminalSeenAtFirstSignal,
      }));
      assert.equal(measured.modelFinishedAtSignal, emojiBaseline);
      await page.getByText(/Model yanıtı token sınırında kesildi/).first().waitFor();
      assert.deepEqual(requested, ["İki iki kaç eder, 4."]);
      assert.equal(legacy, 0);
      console.log(JSON.stringify({ mode, piperPcm: Boolean(emojiWav), ...measured }));
      await page.close();
      continue;
    }
    if (mode === "length") {
      await page.getByText(/Model yanıtı token sınırında kesildi/).first().waitFor();
      assert.deepEqual(requested, ["İki iki kaç eder, 4."], "only the delimiter-confirmed prefix is spoken");
      assert.equal(legacy, 0, "a length terminal is never retried");
      assert.equal(await page.evaluate(() => window.incrementalVoice.starts), 1);
      await page.close();
      continue;
    }
    if (mode === "lead-clause") {
      const timing = await page.evaluate(() => ({
        firstBufferMs: Math.round(window.incrementalVoice.firstAudioAt - window.incrementalVoice.leadAt),
        modelFinishedAtSample: window.incrementalVoice.finished,
      }));
      assert.equal(timing.modelFinishedAtSample, baseline);
      await page.waitForFunction(count => window.incrementalVoice.starts === count, baseline ? 1 : 2);
      assert.deepEqual(requested, baseline ? [lead + " " + tail] : [lead, tail]);
      assert.equal(legacy, 0);
      console.log(JSON.stringify({ baseline, piperPcm: Boolean(audioPaths), ...timing }));
      await page.close();
      continue;
    }
    assert.deepEqual(requested, ["İlk cümle tamam."]);
    assert.equal(await page.evaluate(() => window.incrementalVoice.finished), false,
      "the first real browser WAV must start while the model stream remains open");
    if (mode === "barge") {
      await page.evaluate(() => window.dispatchEvent(new Event("aura:voice-barge-in")));
      await page.waitForFunction(() => window.incrementalVoice.aborted);
    } else {
      await page.evaluate(failed => window.finishIncrementalVoice(failed), mode === "partial-error");
      if (mode === "success") await page.waitForFunction(() => window.incrementalVoice.starts === 2);
      else await page.getByText(/Yerel model akışı başarısız oldu/).first().waitFor();
    }
    assert.equal(await page.evaluate(() => window.incrementalVoice.posts), 1);
    assert.equal(legacy, 0, "never replay a streamed turn via the legacy endpoint");
    assert.deepEqual(requested, mode === "success"
      ? ["İlk cümle tamam.", "İkinci cümle sonradan geldi."] : ["İlk cümle tamam."]);
    await page.close();
  }
  console.log("İlk ses terminal parçadan önce; sıra korundu, kesilen akış tekrar gönderilmedi.");
} finally {
  await browser.close();
}
