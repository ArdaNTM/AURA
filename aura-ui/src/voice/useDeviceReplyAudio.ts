import { useCallback, useEffect, useRef, useState } from "react";

type State = "idle" | "loading" | "playing" | "ready";
type Output = { player: HTMLAudioElement; url: string };
const MAX_TEXT_BYTES = 800;
const MAX_WAV_BYTES = 4 * 1024 * 1024;
const keyPattern = /^aura-web-[A-Za-z0-9_-]{43}$/;

export const deviceReplyCanBeSpoken = (answer: string) => {
  const size = new TextEncoder().encode(answer.trim()).byteLength;
  return size > 0 && size <= MAX_TEXT_BYTES;
};

function post(path: "/chat/voice/status" | "/chat/voice/synthesize", key: string, body: object, signal: AbortSignal) {
  return fetch(path, {
    method: "POST", cache: "no-store", credentials: "omit", redirect: "error", signal,
    headers: {
      "Authorization": "Bearer " + key, "Content-Type": "application/json",
      "Accept": path === "/chat/voice/status" ? "application/json" : "audio/wav",
    },
    body: JSON.stringify(body),
  });
}

async function boundedWav(response: Response) {
  if (response.headers.get("content-type")?.split(";", 1)[0].toLowerCase() !== "audio/wav" || !response.body) {
    throw new Error("wav");
  }
  const header = response.headers.get("content-length");
  if (header !== null && (!/^\d+$/.test(header) || Number(header) < 44 || Number(header) > MAX_WAV_BYTES)) {
    throw new Error("wav");
  }
  const reader = response.body.getReader();
  const parts: ArrayBuffer[] = [];
  let size = 0;
  try {
    for (;;) {
      const row = await reader.read();
      if (row.done) break;
      size += row.value.byteLength;
      if (size > MAX_WAV_BYTES) throw new Error("wav");
      const copy = new Uint8Array(row.value.byteLength);
      copy.set(row.value);
      parts.push(copy.buffer);
    }
  } finally {
    void reader.cancel().catch(() => {});
  }
  if (size < 44 || (header !== null && size !== Number(header))) throw new Error("wav");
  const file = new Blob(parts, { type: "audio/wav" });
  const prefix = await file.slice(0, 12).arrayBuffer();
  const view = new DataView(prefix);
  if (view.getUint32(0) !== 0x52494646 || view.getUint32(8) !== 0x57415645 || view.getUint32(4, true) !== size - 8) {
    throw new Error("wav");
  }
  return file;
}

export function useDeviceReplyAudio() {
  const [available, setAvailable] = useState(false);
  const [state, setState] = useState<State>("idle");
  const [notice, setNotice] = useState("");
  const [autoRead, setAutoRead] = useState(false);
  const automatic = useRef({ enabled: false, generation: 0 });
  const request = useRef<AbortController | null>(null);
  const availability = useRef<AbortController | null>(null);
  const output = useRef<Output | null>(null);
  const queued = useRef<{ key: string; text: string; generation: number } | null>(null);

  const release = useCallback(() => {
    const active = request.current;
    request.current = null;
    active?.abort();
    const media = output.current;
    output.current = null;
    if (media) {
      media.player.onended = null;
      media.player.onerror = null;
      media.player.pause();
      media.player.removeAttribute("src");
      media.player.load();
      URL.revokeObjectURL(media.url);
    }
  }, []);

  const clearAvailability = useCallback(() => {
    const current = availability.current;
    availability.current = null;
    current?.abort();
  }, []);

  const stop = useCallback(() => {
    ++automatic.current.generation;
    queued.current = null;
    release();
    setState("idle");
    setNotice("");
  }, [release]);

  const setAutomatic = useCallback((enabled: boolean) => {
    automatic.current.enabled = enabled;
    setAutoRead(enabled);
    stop();
  }, [stop]);

  const reset = useCallback(() => {
    stop();
    clearAvailability();
    setAvailable(false);
  }, [clearAvailability, stop]);

  const forget = useCallback(() => {
    setAutomatic(false);
    clearAvailability();
    setAvailable(false);
  }, [clearAvailability, setAutomatic]);

  useEffect(() => {
    const onVisibilityChange = () => { if (document.hidden) stop(); };
    document.addEventListener("visibilitychange", onVisibilityChange);
    window.addEventListener("pagehide", stop);
    return () => {
      document.removeEventListener("visibilitychange", onVisibilityChange);
      window.removeEventListener("pagehide", stop);
      release();
      clearAvailability();
    };
  }, [clearAvailability, release, stop]);

  async function check(key: string, auto?: { answer: string; generation: number }) {
    clearAvailability();
    setAvailable(false);
    if (!keyPattern.test(key)) return;
    const controller = new AbortController();
    availability.current = controller;
    const deadline = setTimeout(() => controller.abort(), 5000);
    try {
      const response = await post("/chat/voice/status", key, {}, controller.signal);
      if (availability.current !== controller || controller.signal.aborted) return;
      if (response.status === 401) {
        forget();
        return;
      }
      if (!response.ok || response.headers.get("content-type")?.split(";", 1)[0] !== "application/json") return;
      const data: unknown = await response.json();
      if (availability.current === controller && data && typeof data === "object"
          && Object.keys(data).length === 1 && "available" in data && data.available === true) {
        setAvailable(true);
        if (auto && automatic.current.enabled && automatic.current.generation === auto.generation
            && !controller.signal.aborted) {
          void synthesize(key, auto.answer);
        }
      }
    } catch {
      // Text chat remains usable even on an earlier or text-only gateway.
    } finally {
      clearTimeout(deadline);
      if (availability.current === controller) availability.current = null;
    }
  }

  async function play(media: Output) {
    try {
      await media.player.play();
      if (output.current === media) {
        setState("playing");
        setNotice("Yanıt sesli okunuyor.");
      }
    } catch (error) {
      if (output.current !== media) return;
      if (error instanceof DOMException && error.name === "NotAllowedError") {
        // Some mobile browsers require another direct tap after async fetch.
        setState("ready");
        setNotice("Sesi başlatmak için tekrar dokun.");
      } else {
        stop();
        setNotice("Ses oynatılamadı. Yazılı yanıt açık.");
      }
    }
  }

  async function synthesize(key: string, answer: string, generation?: number) {
    const text = answer.trim();
    if (request.current || output.current || document.hidden
        || !keyPattern.test(key) || !deviceReplyCanBeSpoken(text) || text.includes(key)) return;
    const controller = new AbortController();
    request.current = controller;
    setState("loading");
    setNotice("Ses hazırlanıyor.");
    const deadline = setTimeout(() => controller.abort(), 20000);
    try {
      const response = await post("/chat/voice/synthesize", key, { text }, controller.signal);
      if (request.current !== controller) return;
      if (response.status === 401) {
        forget();
        setNotice("Cihaz anahtarı geçersiz veya iptal edilmiş.");
        return;
      }
      if (!response.ok) throw new Error("voice");
      const wav = await boundedWav(response);
      if (request.current !== controller) return;
      if (controller.signal.aborted || document.hidden) throw new Error("cancel");
      const player = new Audio();
      const url = URL.createObjectURL(wav);
      const media = { player, url };
      output.current = media;
      player.onended = () => {
        if (output.current !== media) return;
        const next = queued.current;
        queued.current = null;
        if (generation === undefined || generation !== automatic.current.generation) { stop(); return; }
        release();
        setState("idle");
        setNotice("");
        if (next?.generation === generation && !document.hidden)
          void synthesize(next.key, next.text, generation);
      };
      player.onerror = () => {
        if (output.current !== media) return;
        stop();
        setNotice("Ses oynatılamadı. Yazılı yanıt açık.");
      };
      player.src = url;
      // Do not await playback: a mobile autoplay policy or stalled media
      // promise cannot retain ownership of the request or disable Stop.
      void play(media);
    } catch {
      if (request.current === controller) {
        stop();
        setNotice("Ses hazırlanamadı. Yazılı yanıt açık.");
      }
    } finally {
      clearTimeout(deadline);
      if (request.current === controller) request.current = null;
    }
  }

  function speakSegment(key: string, text: string, generation: number) {
    if (!automatic.current.enabled || automatic.current.generation !== generation || document.hidden
        || !keyPattern.test(key) || !deviceReplyCanBeSpoken(text) || text.includes(key)) return;
    if (request.current || output.current) {
      if (!queued.current) queued.current = { key, text, generation };
    } else {
      void synthesize(key, text, generation);
    }
  }

  function beginReply() {
    reset();
    return automatic.current.enabled ? automatic.current.generation : null;
  }

  return { available, state, notice, check, stop, forget, beginReply, autoRead, setAutomatic, speakSegment,
    listen: (key: string, answer: string) => available ? synthesize(key, answer) : undefined,
    playReady: () => {
      if (state === "ready" && !document.hidden && output.current) {
        setState("loading");
        void play(output.current);
      }
    },
  };
}
