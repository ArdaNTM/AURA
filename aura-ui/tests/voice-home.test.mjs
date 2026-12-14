import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { homeSessionLabel, homeShortcut } from "../src/components/homeShortcuts.ts";

const shortcut = (key, extra = {}) => ({
  key, code: "Key" + key.toUpperCase(), shiftKey: true, altKey: true,
  ctrlKey: false, metaKey: false, isComposing: false, repeat: false, defaultPrevented: false, ...extra,
});
const clear = { modalOpen: false, editable: false };

test("home shortcuts open only explicit in-app actions, never an operating-system picker", () => {
  assert.equal(homeShortcut(shortcut("K"), clear), "actions");
  assert.equal(homeShortcut(shortcut("D"), clear), "documents");
  assert.equal(homeShortcut(shortcut("M"), clear), null);
  assert.equal(homeShortcut(shortcut("D", { code: "Unidentified" }), clear), "documents");
});

test("home shortcuts don't interrupt typing, dialogs, composition or system modifier combinations", () => {
  for (const extra of [{defaultPrevented: true}, {repeat: true}, {isComposing: true},
    {altKey:false}, {shiftKey:false}, {ctrlKey:true}, {metaKey:true}]) {
    assert.equal(homeShortcut(shortcut("D", extra), clear), null);
  }
  assert.equal(homeShortcut(shortcut("D"), {...clear, editable: true}), null);
  assert.equal(homeShortcut(shortcut("K"), {...clear, modalOpen: true}), null);
});

test("session labels distinguish listening, thinking, speaking and owner approval", () => {
  assert.equal(homeSessionLabel("idle"), "");
  assert.equal(homeSessionLabel("listening"), "Dinliyorum.");
  assert.equal(homeSessionLabel("processing"), "İsteğini işliyorum.");
  assert.equal(homeSessionLabel("responding"), "Yanıtı hazırlıyorum.");
  assert.equal(homeSessionLabel("speaking"), "Yanıtı seslendiriyorum.");
  assert.equal(homeSessionLabel("awaiting_approval"), "Onay gerekiyor.");
  assert.equal(homeSessionLabel("error"), "İşlem tamamlanamadı.");
});

test("home keeps document, HUD, permission and microphone handling on their existing surfaces", () => {
  const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  const actions = readFileSync(new URL("../src/components/HomeActions.tsx", import.meta.url), "utf8");
  assert.match(actions, /onOpen\("documents"\)/);
  assert.doesNotMatch(actions, /getUserMedia|showOpenFilePicker|fetch\(/);
  assert.match(app, /documents: <LocalDocumentPreview \/>/);
  assert.match(app, /visibleSessionState === "awaiting_approval"/);
  assert.match(app, /fullDuplex\.active \? \(\) => void fullDuplex\.stop\(\) : micCapturing \|\| classicMicPending \? voice\.stop : voice\.start/);
  assert.match(app, /<DynamicHologram3D /);
});

test("classic microphone is local-only and stale permission or STT cannot stage text", () => {
  const voice = readFileSync(new URL("../src/voice/useAuraVoice.ts", import.meta.url), "utf8");
  assert.doesNotMatch(voice, /SpeechRecognition|webkitSpeechRecognition/);
  assert.match(voice, /if \(!current\(\)\) \{\s+stream\.getTracks\(\)\.forEach\(track => track\.stop\(\)\)/);
  assert.match(voice, /if \(!capture\.explicitlyStopped\) return fail/);
  assert.match(voice, /transcribeLocalAudio\(blob, capture\.request\.signal\)\.then\(result => \{\s+if \(!current\(\)\) return/);
});
