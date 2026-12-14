import test from "node:test";
import assert from "node:assert/strict";
import { createDecipheriv, pbkdf2Sync } from "node:crypto";
import { openAccountArchive, sealAccountArchive } from "../src/devices/accountArchive.ts";

const data = { version: 1, tasks: [{ title: "İzmir ve Iğdır", completed: false }],
  clips: [{ message: "Merhaba", answer: "<img src='https://invalid.example/'>" }] };
const phrase = "açık mavi yolu izleyen yağmur";

test("protects the same records with independent salt and nonce; portable AES-GCM format", async () => {
  const first = await sealAccountArchive(data, phrase);
  const second = await sealAccountArchive(data, phrase);
  assert.doesNotMatch(first, /İzmir|Merhaba|img src|yağmur/);
  const a = JSON.parse(first), b = JSON.parse(second);
  assert.notEqual(a.salt, b.salt);
  assert.notEqual(a.iv, b.iv);
  assert.deepEqual(await openAccountArchive(first, phrase), data);
  const raw = Buffer.from(a.ciphertext, "base64");
  const key = pbkdf2Sync(phrase, Buffer.from(a.salt, "base64"), 600000, 32, "sha256");
  const dec = createDecipheriv("aes-256-gcm", key, Buffer.from(a.iv, "base64"));
  dec.setAAD(Buffer.from("aura.account-archive.v1"));
  dec.setAuthTag(raw.subarray(-16));
  const result = Buffer.concat([dec.update(raw.subarray(0, -16)), dec.final()]);
  assert.deepEqual(JSON.parse(result), data);
});

test("rejects altered, unknown and oversized containers, weak/key-shaped passwords, and secret fields", async () => {
  const original = JSON.parse(await sealAccountArchive(data, phrase));
  const raw = Buffer.from(original.ciphertext, "base64");
  raw[1] ^= 1;
  await assert.rejects(openAccountArchive(JSON.stringify({ ...original, ciphertext: raw.toString("base64") }), phrase));
  await assert.rejects(openAccountArchive(JSON.stringify(original), phrase + "!"));
  await assert.rejects(openAccountArchive(JSON.stringify({ ...original, format: "other" }), phrase));
  await assert.rejects(openAccountArchive(JSON.stringify({ ...original, rounds: -1 }), phrase));
  await assert.rejects(openAccountArchive(" ".repeat(1_400_001), phrase));
  await assert.rejects(sealAccountArchive(data, "çok kısa"));
  await assert.rejects(sealAccountArchive(data, "aura-web-" + "L".repeat(43)));
  await assert.rejects(sealAccountArchive({ ...data, tasks: [{ title: "Task", id: "ignored", completed: false }] }, phrase));
  await assert.rejects(sealAccountArchive({ ...data, tasks: [{ title: "aura-chat-" + "S".repeat(43), completed: false }] }, phrase));
});

test("opening refreshed clips discards stale quote approvals and only clears an archive-derived draft", async () => {
  const { readFileSync } = await import("node:fs");
  const source = readFileSync(new URL("../src/DeviceChat.tsx", import.meta.url), "utf8");
  const list = source.split('if (action === "list") {')[1].split('} else {')[0];
  assert.match(list, /setSnippets\(result\.snippets\);[\s\S]*setSelectedClips\(\[\]\);[\s\S]*clearRestoredDraft\(\)/);
  assert.match(source, /setDraft\(previous => previous\.accountDerived \? emptyDraft : previous\)/);
});

test("every validated archive refresh discards a pending edit even when the record ID is unchanged", async () => {
  const { readFileSync } = await import("node:fs");
  const source = readFileSync(new URL("../src/DeviceChat.tsx", import.meta.url), "utf8");
  const response = source.split('if (action === "list") {')[1].split('} else {')[0];
  assert.match(response, /throw new Error\(\);[\s\S]*setSnippets\(result\.snippets\);[\s\S]*setClipReviewRevision\(previous => previous \+ 1\)/);
  assert.match(source, /<DeviceSavedClipEditor key=\{clipReviewRevision\} clip=\{item\}/);
});
