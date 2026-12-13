"use strict";

const form = document.querySelector("#chat");
const input = document.querySelector("#message");
const list = document.querySelector("#messages");
const statusLine = document.querySelector("#status");
const send = document.querySelector("#send");
const stop = document.querySelector("#stop");
const clear = document.querySelector("#clear");
const preview = document.body.dataset.chatMode === "preview";
let pending = null;

function append(role, text) {
  const item = document.createElement("li");
  item.dataset.role = role;
  item.textContent = role + ": " + text;
  list.append(item);
  while (list.childElementCount > 40) list.firstElementChild.remove();
  list.scrollTop = list.scrollHeight;
  clear.disabled = false;
}

function endWait() {
  pending = null;
  send.disabled = false;
  stop.hidden = true;
}

stop.addEventListener("click", () => {
  pending?.abort();
  endWait();
  input.focus();
  statusLine.textContent = "Yanıtı beklemeyi bıraktın.";
});

clear.addEventListener("click", () => {
  pending?.abort();
  endWait();
  list.replaceChildren();
  clear.disabled = true;
  input.focus();
  statusLine.textContent = "Sohbet temizlendi. Yazdığın taslak korundu.";
});

form.addEventListener("submit", async event => {
  event.preventDefault();
  if (pending) return;
  const message = input.value.trim();
  if (!message) {
    statusLine.textContent = "Önce bir mesaj yaz.";
    input.focus();
    return;
  }
  input.value = "";
  append("Sen", message);
  const request = new AbortController();
  pending = request;
  send.disabled = true;
  stop.hidden = false;
  input.focus();
  statusLine.textContent = preview ? "AURA yanıtı bekleniyor." : "Demo yanıtı bekleniyor.";
  const timeout = setTimeout(() => request.abort(), preview ? 45000 : 8000);
  try {
    const response = await fetch("/demo/reply", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({message}),
      credentials: "omit",
      cache: "no-store",
      redirect: "error",
      signal: request.signal,
    });
    if (!response.ok) throw new Error("Yanıt alınamadı.");
    const result = await response.json();
    if (pending !== request) return;
    if (typeof result.reply !== "string") throw new Error("Geçersiz yanıt.");
    append(preview ? "AURA" : "AURA demo", result.reply);
    statusLine.textContent = "";
  } catch {
    if (pending !== request) return;
    if (!input.value.trim()) input.value = message;
    statusLine.textContent = preview
      ? "Yerel AURA yanıt vermedi. Core ve yerel modeli kontrol edip mesajı yeniden gönderebilirsin."
      : "Demo yanıt vermedi. Mesajı yeniden gönderebilirsin.";
  } finally {
    clearTimeout(timeout);
    if (pending === request) endWait();
  }
});
