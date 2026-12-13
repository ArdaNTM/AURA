import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { parseLocalPanelIntent } from "../src/components/localPanelIntent.ts";

test("exact Turkish local agenda and status phrases", () => {
  for (const phrase of ["Bugün ne yapacağım?", "AURA, bugün planım ne?", "Hey AURA, lütfen ajandamı göster"]) {
    assert.equal(parseLocalPanelIntent(phrase), "agenda");
  }
  assert.equal(parseLocalPanelIntent("SİSTEM DURUMUNU GÖSTER!"), "system_status");
});

test("negations, combined, multi-line and longer requests never match a local panel shortcut", () => {
  for (const phrase of ["Ajandamı gösterme", "Günün planı ve tüm toplantıları sil",
    "Bugün ne yapacağım?\nsistem durumunu göster", "yeni plan ekle", "sistemi yeniden başlat", "a".repeat(121)]) {
    assert.equal(parseLocalPanelIntent(phrase), null);
  }
});

test("routing ends before the general directive and agenda does not activate inventory polling", () => {
  const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  const drawer = readFileSync(new URL("../src/components/SystemDrawer.tsx", import.meta.url), "utf8");
  assert.match(app, /if \(localPanel\) \{\s+showDrawer\(localPanel === "agenda" \? "agenda" : "system"\);\s+setCommand\(""\);\s+return true;/);
  assert.match(app, /agenda: <LocalCalendarPreview \/>/);
  assert.match(drawer, /if \(!open \|\| section !== "system"\) return;/);
});
