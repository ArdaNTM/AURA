"use strict";
const $ = id => document.getElementById(id);
let pending;
$("chat").addEventListener("submit", async event => {
  event.preventDefault();
  const key = $("key").value;
  const message = $("message").value.trim();
  if (pending || !/^aura-web-[A-Za-z0-9_-]{43}$/u.test(key) || !message) {
    if (!pending) $("status").textContent = "Geçerli cihaz anahtarını ve mesajını gir.";
    return;
  }
  const controller = new AbortController();
  pending = controller;
  $("send").disabled = true;
  $("status").textContent = "AURA yanıtı bekleniyor.";
  const timeout = setTimeout(() => controller.abort(), 45000);
  try {
    const response = await fetch("/chat/reply", {
      method: "POST", credentials: "omit", redirect: "error", cache: "no-store",
      headers: {"Content-Type": "application/json", "Authorization": "Bearer " + key},
      body: JSON.stringify({message}), signal: controller.signal,
    });
    if (!response.ok) throw new Error();
    const data = await response.json();
    if (pending !== controller || typeof data.reply !== "string") return;
    for (const [label, text] of [["Sen", message], ["AURA", data.reply]]) {
      const row = document.createElement("li");
      row.textContent = label + ": " + text;
      $("messages").append(row);
    }
    if ($("message").value.trim() === message) $("message").value = "";
    $("status").textContent = "";
  } catch {
    if (pending === controller) $("status").textContent = "Yanıt alınamadı. Cihaz anahtarını ve yerel Core’u kontrol et.";
  } finally {
    clearTimeout(timeout);
    if (pending === controller) {
      pending = undefined;
      $("send").disabled = false;
    }
  }
});
$("clear").addEventListener("click", () => {
  pending?.abort();
  pending = undefined;
  $("key").value = "";
  $("message").value = "";
  $("messages").replaceChildren();
  $("status").textContent = "Bu sayfadaki sohbet ve anahtar temizlendi.";
  $("send").disabled = false;
  $("key").focus();
});
