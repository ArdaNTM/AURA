import { useEffect, useRef, useState, type FormEvent } from "react";

type Turn = { message: string; answer: string };
const keyPattern = /^aura-web-[A-Za-z0-9_-]{43}$/;

export default function DeviceChat() {
  const [message, setMessage] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const credential = useRef<HTMLInputElement>(null);
  const pending = useRef<AbortController | null>(null);
  const available = location.protocol === "https:" && location.hostname === "127.0.0.1";
  useEffect(() => () => { pending.current?.abort(); pending.current = null; }, []);

  function stop(clear: boolean) {
    pending.current?.abort();
    pending.current = null;
    setBusy(false);
    if (clear) {
      if (credential.current) credential.current.value = "";
      setMessage("");
      setTurns([]);
      credential.current?.focus();
    }
    setStatus(clear ? "Bu sayfadaki sohbet ve anahtar temizlendi." : "Yanıtı bekleme durduruldu. Mesaj yeniden gönderilmedi.");
  }

  async function send(event: FormEvent) {
    event.preventDefault();
    if (!available || pending.current) return;
    const key = credential.current?.value ?? "";
    const text = message.trim();
    if (!keyPattern.test(key) || !text || text.includes(key)) {
      setStatus("Geçerli cihaz anahtarını ayrı alana, mesajını mesaj alanına gir.");
      return;
    }
    const controller = new AbortController();
    pending.current = controller;
    setBusy(true);
    setStatus("AURA yanıtı bekleniyor.");
    const timer = setTimeout(() => controller.abort(), 45000);
    let answer = "", buffer = "", bytes = 0;
    let reader: ReadableStreamDefaultReader<Uint8Array> | undefined;
    try {
      const response = await fetch("/chat/reply", {
        method: "POST", credentials: "omit", redirect: "error", cache: "no-store",
        headers: { "Content-Type": "application/json", "Authorization": "Bearer " + key, "Accept": "application/x-ndjson" },
        body: JSON.stringify({ message: text }), signal: controller.signal,
      });
      if (response.status === 401) throw new Error("Cihaz anahtarı geçersiz veya iptal edilmiş.");
      if (!response.ok || response.headers.get("content-type")?.split(";", 1)[0] !== "application/x-ndjson"
          || !response.body) throw new Error();
      if (pending.current !== controller) return;
      setTurns(previous => [...previous.slice(-19), { message: text, answer: "" }]);
      reader = response.body.getReader();
      const decoder = new TextDecoder("utf-8", { fatal: true });
      for (;;) {
        const { done, value } = await reader.read();
        if (pending.current !== controller) return;
        if (done) throw new Error();
        bytes += value.byteLength;
        if (bytes > 262144) throw new Error();
        buffer += decoder.decode(value, { stream: true });
        for (let newline; (newline = buffer.indexOf("\n")) >= 0;) {
          const part = JSON.parse(buffer.slice(0, newline));
          buffer = buffer.slice(newline + 1);
          if (!part || Object.keys(part).length !== 1) throw new Error();
          if (typeof part.delta === "string" && part.delta) {
            answer += part.delta;
            if (answer.length > 16000) throw new Error();
            const current = answer;
            setTurns(previous => [...previous.slice(0, -1), { message: text, answer: current }]);
          } else if (part.done === true && answer.trim()) {
            setMessage(previous => previous.trim() === text ? "" : previous);
            setStatus("");
            return;
          } else if (part.error === "authorization_revoked") {
            throw new Error("Cihaz anahtarı akış sırasında iptal edildi.");
          } else throw new Error();
        }
      }
    } catch (error) {
      if (pending.current === controller) {
        const reason = error instanceof Error ? error.message : "";
        setStatus(reason.startsWith("Cihaz anahtarı") ? reason :
          answer ? "Yanıt tamamlanmadı." : "Yanıt alınamadı. Cihaz anahtarını ve yerel Core’u kontrol et.");
      }
    } finally {
      clearTimeout(timer);
      if (reader) void reader.cancel().catch(() => {});
      if (pending.current === controller) { pending.current = null; setBusy(false); }
    }
  }

  return <main className="h-dvh overflow-auto px-4 py-8">
    <section className="mx-auto max-w-2xl rounded-xl border border-cyan-900 bg-slate-950/85 p-5 shadow-xl sm:p-8">
      <img src="/app-icons/aura.svg" alt="" className="mb-4 h-10 w-10" />
      <h1 className="mb-2 text-2xl font-semibold">AURA cihaz sohbeti</h1>
      <p className="mb-5 text-sm text-cyan-200/80">Yalnız bu bilgisayardaki HTTPS metin sohbeti. Araç, görev, kamera, mikrofon veya Owner yetkisi verilmez.</p>
      {!available && <p role="alert">Bu sayfayı doğrulanmış yerel HTTPS geçidinden aç.</p>}
      <ol role="log" aria-label="Sohbet" className="my-4 space-y-3">
        {turns.map((turn, i) => <li key={i} className="whitespace-pre-wrap break-words rounded-lg border border-cyan-900/70 p-3">
          <p>Sen: {turn.message}</p>{turn.answer && <p className="mt-2 text-cyan-200">AURA: {turn.answer}</p>}
        </li>)}
      </ol>
      <form onSubmit={send} className="grid gap-3">
        <label className="grid gap-1">Bu cihazın sohbet anahtarı
          <input ref={credential} type="password" autoComplete="off" maxLength={60}
            required className="rounded border border-cyan-900 bg-slate-950 p-2" />
        </label>
        <label className="grid gap-1">Mesajın
          <textarea value={message} onChange={event => setMessage(event.target.value)} maxLength={4000}
            required rows={3} className="rounded border border-cyan-900 bg-slate-950 p-2" />
        </label>
        <div className="flex flex-wrap gap-2">
          <button type="submit" disabled={!available || busy} className="astral-pill">Gönder</button>
          <button type="button" disabled={!busy} onClick={() => stop(false)} className="astral-pill">Yanıtı durdur</button>
          <button type="button" onClick={() => stop(true)} className="astral-pill">Anahtarı ve sohbeti temizle</button>
        </div>
      </form>
      <p role="status" className="mt-3 text-sm text-cyan-200">{status}</p>
    </section>
  </main>;
}
