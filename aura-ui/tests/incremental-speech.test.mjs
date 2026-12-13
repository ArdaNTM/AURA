import test from "node:test";
import assert from "node:assert/strict";
import { IncrementalSpeechQueue } from "../src/voice/incrementalSpeech.ts";
import { playIncrementalSpeech } from "../src/voice/prefetchSpeech.ts";
const q = () => new IncrementalSpeechQueue(s => s.trim() ? [s.trim()] : []);

test("plain Turkish sentences flow early; terminal tail emerges once", async () => {
  const queue = q();
  const iterator = queue[Symbol.asyncIterator]();
  queue.push("İlk cümle tamam.");
  let flowed = false;
  const first = iterator.next().then(x => { flowed = true; return x; });
  await Promise.resolve();
  assert.equal(flowed, false);
  queue.push(" İ");
  assert.deepEqual(await first, { value: "İlk cümle tamam.", done: false });
  queue.push("kinci cümle yazılıyor.");
  queue.finish();
  assert.deepEqual(await iterator.next(), { value: "İkinci cümle yazılıyor.", done: false });
  assert.equal((await iterator.next()).done, true);
});

test("incomplete Markdown and URLs wait for full sanitization", async () => {
  const queue = q();
  const iterator = queue[Symbol.asyncIterator]();
  queue.push("[Bu bir etiket. ");
  let flowed = false;
  const first = iterator.next().then(x => { flowed = true; return x; });
  queue.push("Bir başlık](https://ornek.test). Son cümle.");
  await Promise.resolve();
  assert.equal(flowed, false);
  queue.finish();
  assert.equal((await first).value, "[Bu bir etiket. Bir başlık](https://ornek.test). Son cümle.");
});

test("active streaming playback drops unsaid text on abort", async () => {
  const queue = q();
  const abort = new AbortController();
  const spoken = [];
  const run = playIncrementalSpeech(queue,
    async (segment, signal) => {
      assert.equal(signal, abort.signal);
      return segment;
    }, async (segment, began) => {
      spoken.push(segment);
      began();
      abort.abort();
      queue.cancel();
    }, abort.signal, () => true);
  queue.push("İlk cümle. İkinci cümle. Üçüncü");
  await run;
  assert.deepEqual(spoken, ["İlk cümle."]);
});

test("one long leading Turkish clause releases before its sentence finishes; all text stays in order", async () => {
  const queue = q();
  const first = "Kısa bir yanıt vermek için önce en önemli ayrıntıyı ele alalım,";
  const tail = "sonra kalan seçenekleri birlikte değerlendirebilir ve uygulamayı planlayabiliriz, böylece sonuca ulaşırız.";
  const iterator = queue[Symbol.asyncIterator]();
  queue.push(first + " so");
  assert.deepEqual(await iterator.next(), { value: first, done: false });
  queue.push(tail.slice(2));
  queue.finish();
  assert.deepEqual(await iterator.next(), { value: tail, done: false });
  assert.equal((await iterator.next()).done, true);
});

test("leading commas in a list, abbreviation, decimal and incomplete markup do not release audio", async () => {
  for (const prefix of [
    "Evet, kısa yanıt.",
    "[Kısa bir yanıt vermek için önce en önemli ayrıntıyı ele alalım, so",
    "Dr. Ayşe ile kısa bir toplantı yaptıktan sonra en önemli ayrıntıya bakalım, so",
    "Sayıları kıyaslayınca ilk aralığın son değeri tam olarak yaklaşık 42,75",
    "Bir adımla başlayalım sonra ayrıca sayıları gösterelim ki hata kalmasın; 12",
  ]) {
    const queue = q();
    const iterator = queue[Symbol.asyncIterator]();
    queue.push(prefix);
    let spoken = false;
    const pending = iterator.next().then(x => { spoken = true; return x; });
    await Promise.resolve();
    assert.equal(spoken, false, prefix);
    queue.finish();
    assert.equal((await pending).value, prefix);
  }
});

test("valid length terminal releases complete sentences and omits the clipped suffix", async () => {
  const spoken = [];
  const q = new IncrementalSpeechQueue(value => value.trim() ? [value.trim()] : []);
  q.push("Dört eder. 😊 İstersen başka bir sor");
  q.finish({ truncated: true });
  for await (const part of q) spoken.push(part);
  assert.deepEqual(spoken, ["Dört eder."]);
});

test("valid length terminal keeps a complete numeric sentence but not ambiguous endings", async () => {
  for (const [raw, expected] of [
    ["Sonuç 4.", ["Sonuç 4."]],
    ["Dr. S", []],
    ["Sonuç biraz daha...", []],
    ["Bu bir [bağlantı](https://ornek.test", []],
    ["   ", []],
    ["Dört eder. `kesilmiş kod", ["Dört eder."]],
  ]) {
    const q = new IncrementalSpeechQueue(value => value.trim() ? [value.trim()] : []);
    q.push(raw);
    q.finish({ truncated: true });
    const spoken = [];
    for await (const part of q) spoken.push(part);
    assert.deepEqual(spoken, expected, raw);
  }
});

test("spoken first sentence does not wait for terminal when a following sentence starts after an emoji", async () => {
  const q = new IncrementalSpeechQueue(value => value.trim() ? [value.trim()] : []);
  const i = q[Symbol.asyncIterator]();
  q.push("İki iki kaç eder, 4. 😊");
  q.push("\n\nAma senin kafanımda");
  assert.deepEqual(await i.next(), { value: "İki iki kaç eder, 4.", done: false });
  q.finish({ truncated: true });
  assert.equal((await i.next()).done, true);
});

test("emoji does not turn a numeric/list ambiguity or abbreviation into a sentence", () => {
  for (const raw of ["Kalem 4. 😊 5", "Dr. 😊 Selin", "Bir düşünelim... 😊 Şimdilik", "Bir [bağlantı](https://ornek.test). 😊 Sonra"]) {
    const seen = [];
    const q = new IncrementalSpeechQueue(value => { seen.push(value); return [value]; });
    q.push(raw);
    assert.deepEqual(seen, [], raw);
    q.cancel();
  }
});

test("Turkish titles and initials stay attached, without delaying a later complete sentence", async () => {
  for (const [prefix, remaining] of [
    ["Dr. Ayşe yarın burada olacak.", "Ardından ayrıntıları paylaşacak."],
    ["Prof. Dr. Kaya bugün konuşacak.", "Program saat üçte başlayacak."],
    ["T.C. Kimlik Kartı gerekli.", "Yanına bir kopyasını da al."],
    ["Bir bakalım... Önce ayarları aç.", "Sonra bağlantıyı denetle."],
  ]) {
    const queue = q();
    const iterator = queue[Symbol.asyncIterator]();
    let released = false;
    const pending = iterator.next().then(result => { released = true; return result; });
    queue.push(prefix);
    await Promise.resolve();
    assert.equal(released, false, prefix);
    queue.push(" " + remaining.slice(0, 1));
    await new Promise(setImmediate);
    assert.equal(released, true, prefix);
    assert.deepEqual(await pending, { value: prefix, done: false });
    queue.push(remaining.slice(1));
    queue.finish();
    assert.deepEqual(await iterator.next(), { value: remaining, done: false });
    assert.equal((await iterator.next()).done, true);
  }
});

test("period recovery still withholds unfinished URLs, code and Markdown", async () => {
  for (const source of [
    "Dr. Ayşe, https://ornek.test adresini paylaştı. Ardından",
    "T.C. kimlik belgesi [bağlantısı. Ardından",
    "Bir bakalım... `bilgi. Ardından",
  ]) {
    const seen = [];
    const queue = new IncrementalSpeechQueue(value => { seen.push(value); return [value]; });
    queue.push(source);
    assert.deepEqual(seen, [], source);
    queue.cancel();
  }
});
