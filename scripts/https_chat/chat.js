"use strict";
const $ = id => document.getElementById(id);
let pending;

function idle() {
  pending = undefined;
  $("send").disabled = false;
  $("stop").disabled = true;
}

function append(text) {
  const row = document.createElement("li");
  row.textContent = text;
  $("messages").append(row);
  return row;
}

$("chat").addEventListener("submit", async event => {
  event.preventDefault();
  const key = $("key").value;
  const message = $("message").value.trim();
  if (pending || !/^aura-web-[A-Za-z0-9_-]{43}$/u.test(key) || !message) {
    if (!pending) $("status").textContent = "Geçerli cihaz anahtarını ve mesajını gir.";
    return;
  }
  if (message.includes(key)) {
    $("status").textContent = "Cihaz anahtarını mesaj alanına yazma.";
    return;
  }
  const controller = new AbortController();
  pending = controller;
  $("send").disabled = true;
  $("stop").disabled = false;
  $("status").textContent = "AURA yanıtı bekleniyor.";
  const timeout = setTimeout(() => controller.abort(), 45000);
  let reader, answerRow, answer = "", buffer = "", bytes = 0;
  try {
    const response = await fetch("/chat/reply", {
      method: "POST", credentials: "omit", redirect: "error", cache: "no-store",
      headers: {"Content-Type": "application/json", "Authorization": "Bearer " + key,
                "Accept": "application/x-ndjson"},
      body: JSON.stringify({message}), signal: controller.signal,
    });
    if (!response.ok || response.headers.get("content-type")?.split(";", 1)[0] !== "application/x-ndjson"
        || !response.body) throw new Error();
    append("Sen: " + message);
    reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8", {fatal: true});
    for (;;) {
      const {done, value} = await reader.read();
      if (pending !== controller) return;
      if (done) throw new Error();
      bytes += value.byteLength;
      if (bytes > 262144) throw new Error();
      buffer += decoder.decode(value, {stream: true});
      for (let newline; (newline = buffer.indexOf("\n")) >= 0;) {
        const part = JSON.parse(buffer.slice(0, newline));
        buffer = buffer.slice(newline + 1);
        if (!part || Object.keys(part).length !== 1) throw new Error();
        if (typeof part.delta === "string" && part.delta) {
          answer += part.delta;
          if (answer.length > 16000) throw new Error();
          answerRow ??= append("");
          answerRow.textContent = "AURA: " + answer;
        } else if (part.done === true && answer.trim()) {
          if ($("message").value.trim() === message) $("message").value = "";
          $("status").textContent = "";
          return;
        } else if (part.error === "response_truncated") {
          if (answerRow) answerRow.textContent = "AURA (eksik yanıt): " + answer;
          $("status").textContent = "Yanıt modelin çıktı sınırında kesildi.";
          return;
        } else {
          throw new Error();
        }
      }
    }
  } catch {
    if (pending === controller) {
      $("status").textContent = answerRow ? "Yanıt tamamlanmadı."
        : "Yanıt alınamadı. Cihaz anahtarını ve yerel Core’u kontrol et.";
    }
  } finally {
    clearTimeout(timeout);
    if (reader) void reader.cancel().catch(() => {});
    if (pending === controller) idle();
  }
});
$("stop").addEventListener("click", () => {
  pending?.abort();
  idle();
  $("status").textContent = "Yanıtı bekleme durduruldu. Mesaj yeniden gönderilmedi.";
});
$("clear").addEventListener("click", () => {
  pending?.abort();
  idle();
  $("key").value = "";
  $("message").value = "";
  $("messages").replaceChildren();
  $("status").textContent = "Bu sayfadaki sohbet ve anahtar temizlendi.";
  $("key").focus();
});
