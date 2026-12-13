/** Actual stock Web microphone + Web Audio with bounded endpoint/audio fixtures. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)(process.env.AURA_TEST_PLAYWRIGHT ?? "playwright");
const origin = process.env.AURA_TEST_URL || "http://127.0.0.1:5205";
const rate = 16000, frames = 12800;
const fixture = Buffer.alloc(44 + frames * 2);
fixture.write("RIFF", 0); fixture.writeUInt32LE(fixture.length - 8, 4); fixture.write("WAVEfmt ", 8);
fixture.writeUInt32LE(16, 16); fixture.writeUInt16LE(1, 20); fixture.writeUInt16LE(1, 22);
fixture.writeUInt32LE(rate, 24); fixture.writeUInt32LE(rate * 2, 28);
fixture.writeUInt16LE(2, 32); fixture.writeUInt16LE(16, 34); fixture.write("data", 36);
fixture.writeUInt32LE(frames * 2, 40);
for (let i = 0; i < frames; i++) fixture.writeInt16LE(Math.round(4000 * Math.sin(i / 12)), 44 + i * 2);
const audio = (process.env.AURA_TEST_PIPER_WAV ? readFileSync(process.env.AURA_TEST_PIPER_WAV) : fixture).toString("base64");
const browser = await chromium.launch({ executablePath: process.env.AURA_TEST_CHROMIUM,
  args: ["--no-sandbox", "--autoplay-policy=no-user-gesture-required",
    "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"],
});
try {
  for (const mode of ["success", "barge", "close"]) {
    const page = await browser.newPage({ viewport: mode === "success" ? { width: 390, height: 844 } : { width: 1280, height: 900 } });
    page.setDefaultTimeout(7500);
    const replies = [], requests = [], latencies = [];
    let session, arm = false, capturing = false, wakeCount = 0, releaseDelayed;
    let interrupted = 0, finalizing = false, framesDuringFinalization = 0;
    const delayed = new Promise(resolve => { releaseDelayed = resolve; });
    let notifySpeak;
    const speakArrived = new Promise(resolve => { notifySpeak = resolve; });
    await page.route(url => url.origin === origin && url.pathname.startsWith("/api/"), async route => {
      const path = new URL(route.request().url()).pathname;
      if (path === "/api/speech/health") return route.fulfill({ json: {
        full_duplex_available: true, sherpa_onnx: { enabled: true, available: true, asr_language: "tr" },
        tts_readiness: { registered: true, turkish_config_validated: true, provider: "piper" },
      } });
      if (path === "/api/speech/sessions") {
        const body = route.request().postDataJSON();
        assert.equal(body.confirmed, true);
        session = body.session_id;
        return route.fulfill({ json: { session_id: session, state: "listening" } });
      }
      if (path === "/api/speech/sessions/pcm") {
        const body = route.request().postDataJSON();
        assert.equal(body.session_id, session);
        if (!arm && !body.end && capturing) {
          arm = true; wakeCount++;
          return route.fulfill({ json: { wake_detected: true, listening: true, transcript: "" } });
        }
        const transcript = arm && body.end ? "Bugün hava nasıl?" : "";
        if (!body.end && finalizing) framesDuringFinalization++;
        if (transcript) {
          arm = false;
          capturing = false;
          if (mode === "success") {
            finalizing = true;
            await new Promise(resolve => setTimeout(resolve, 1650));
            finalizing = false;
          }
        }
        return route.fulfill({ json: { wake_detected: false, listening: arm, transcript } });
      }
      if (path === "/api/tasks/plan") return route.fulfill({ json: { resource_scope: "local-assistant", steps: [] } });
      if (path === "/api/assistant/respond/stream") {
        replies.push(route.request().postDataJSON().message);
        const lines = [
          { delta: "Bugün hava açık. " }, { delta: "İyi günler dilerim." },
          { done: true, model: "fixture", finish_reason: "stop" },
        ].map(x => JSON.stringify(x)).join("\n") + "\n";
        return route.fulfill({ contentType: "application/x-ndjson", body: lines });
      }
      if (path === "/api/speech/sessions/speak") {
        const post = route.request().postDataJSON();
        assert.equal(post.return_audio, true);
        assert.equal(post.confirmed, true);
        assert.equal(post.session_id, session);
        requests.push(post.text);
        notifySpeak();
        if (mode === "close" || (mode === "barge" && requests.length === 2)) await delayed;
        if (mode === "success" && requests.length === 2) await new Promise(resolve => setTimeout(resolve, 450));
        return route.fulfill({ json: {
          session_id: session, audio: { audio_base64: audio, mime_type: "audio/wav" },
        } }).catch(() => undefined);
      }
      if (path === "/api/speech/sessions/latency") {
        latencies.push(route.request().postDataJSON());
        return route.fulfill({ json: { accepted: true } });
      }
      if (path === "/api/speech/sessions/interrupt") interrupted++;
      if (path.startsWith("/api/speech/sessions/")) return route.fulfill({ json: { ok: true } });
      return route.fulfill({ status: 503 });
    });
    await page.addInitScript(() => {
      const nativeStart = AudioBufferSourceNode.prototype.start;
      const nativeStop = AudioBufferSourceNode.prototype.stop;
      window.phases = [];
      window.audioTimings = [];
      const nativeFetch = window.fetch.bind(window);
      window.fetch = (input, options) => {
        if (String(input) === "/api/speech/sessions/speak") {
          const text = JSON.parse(options.body).text;
          window.audioTimings.push(["request", performance.now(), text]);
          options.signal.addEventListener("abort", () => {
            window.audioTimings.push(["abort", performance.now(), text]);
          }, { once: true });
        }
        return nativeFetch(input, options);
      };
      AudioBufferSourceNode.prototype.start = function (...args) {
        window.phases.push("start");
        window.audioTimings.push(["start", performance.now()]);
        this.addEventListener("ended", () => {
          window.phases.push("end");
          window.audioTimings.push(["end", performance.now()]);
        });
        return nativeStart.apply(this, args);
      };
      AudioBufferSourceNode.prototype.stop = function (...args) {
        window.phases.push("stop");
        return nativeStop.apply(this, args);
      };
      window.EventSource = class {
        constructor() { window.testEvents = this; setTimeout(() => this.onopen?.(), 0); }
        close() {}
      };
      const nativeTime = AnalyserNode.prototype.getFloatTimeDomainData;
      let signalUntil = 0;
      window.testSpeech = () => { signalUntil = performance.now() + 400; };
      AnalyserNode.prototype.getFloatTimeDomainData = function(samples) {
        if (this.fftSize === 1024) samples.fill(performance.now() < signalUntil ? 0.06 : 0);
        else nativeTime.call(this, samples);
      };
    });
    assert.equal((await page.goto(origin)).status(), 200);
    async function openVoice() {
      await page.getByLabel("Kısayollar", { exact: true }).click();
      await page.getByRole("button", { name: "Sohbet ve ses", exact: true }).click();
    }
    await openVoice();
    await page.getByRole("button", { name: "Yerel ses hazırlığını kontrol et" }).click();
    await page.getByLabel("Bu oturumda yerel uyandırma kelimesi için mikrofonu kullanmayı onaylıyorum.").check();
    await page.getByRole("button", { name: "MİKROFON + SESİ BAŞLAT" }).click();
    await page.getByRole("button", { name: "OTURUMU KAPAT" }).waitFor();
    assert.deepEqual(replies, []);
    capturing = true;
    await page.evaluate(() => window.testSpeech());
    await page.getByText("Uyandırma kelimesi algılandı. Komut gönderilmedi.").waitFor();
    await page.keyboard.press("Escape");
    const review = page.getByRole("region", { name: "Ses metnini incele" });
    await review.getByRole("region", { name: "Algılanan ses metni" }).waitFor();
    assert.equal(wakeCount, 1);
    assert.deepEqual(replies, [], "a microphone transcript is never submitted without clicking");
    await review.getByRole("button", { name: "Bu metni gönder" }).click();

    if (mode === "success") {
      assert.equal(interrupted, 0, "slow final STT must not spuriously interrupt");
      assert.equal(framesDuringFinalization, 0, "no PCM uploads while final STT is outstanding");
      await page.waitForFunction(() => window.phases.length > 0);
      await page.waitForFunction(() => window.phases.filter(item => item === "end").length === 2);
      assert.deepEqual(await page.evaluate(() => window.phases), ["start", "end", "start", "end"]);
      assert.deepEqual(requests, ["Bugün hava açık.", "İyi günler dilerim."]);
      assert.equal(latencies.filter(row => row.stage === "tts_browser_first_signal").length, 1);
      assert.equal(latencies.filter(row => row.stage === "browser_first_audio").length, 2);
      const timings = (await page.evaluate(() => window.audioTimings)).filter(x => x[0] !== "abort");
      assert.deepEqual(timings.map(x => x[0]), ["request", "start", "request", "end", "start", "end"]);
      const gapMs = Math.round(timings[4][1] - timings[3][1]);
      assert.ok(gapMs >= 0 && gapMs < 350, `second PCM buffer gap was ${gapMs} ms`);
      console.log(`İkinci WAV için 450 ms yanıt gecikmesinde analiz edilen aralık: ${gapMs} ms.`);
    } else if (mode === "barge") {
      await page.waitForFunction(() => window.audioTimings.filter(x => x[0] === "request").length === 2);
      await page.evaluate(() => window.testSpeech());
      await page.waitForFunction(() => window.phases.includes("stop"));
      await page.waitForFunction(() => window.audioTimings.some(x => x[0] === "abort" && x[2] === "İyi günler dilerim."));
      releaseDelayed();
      await page.waitForTimeout(300);
      assert.equal(await page.evaluate(() => window.phases.filter(item => item === "start").length), 1);
      assert.deepEqual(requests, ["Bugün hava açık.", "İyi günler dilerim."]);
    } else {
      await speakArrived;
      await openVoice();
      await page.getByRole("button", { name: "OTURUMU KAPAT" }).click();
      await page.getByRole("button", { name: "MİKROFON + SESİ BAŞLAT" }).waitFor();
      releaseDelayed();
      await page.evaluate(({ session, audio }) => {
        window.testEvents.onmessage({ data: JSON.stringify({ event: "SpeechAudioReady",
          data: { session_id: session, audio_base64: audio, mime_type: "audio/wav" } }) });
      }, { session, audio });
      await page.waitForTimeout(300);
      assert.deepEqual(await page.evaluate(() => window.phases), []);
      assert.deepEqual(requests, ["Bugün hava açık."]);
    }
    assert.deepEqual(replies, ["Bugün hava nasıl?"]);
    await page.close();
  }
  console.log("Gerçek Web Audio: iki cümle sırayla bitti; araya giriş ve kapatma eski sesi düşürdü.");
} finally {
  await browser.close();
}
