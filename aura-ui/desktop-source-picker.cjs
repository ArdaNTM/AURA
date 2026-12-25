"use strict";

const MAX_CHOICES = 8;
const MAX_SOURCES = 64;

function safeTitle(name) {
  return String(name || "").replace(/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g, " ")
    .replaceAll("&", "＆").trim().slice(0, 100) || "Adsız";
}

function label(source, index) {
  return `${index + 1}. ${source.id.startsWith("screen:") ? "Ekran" : "Pencere"}: ${safeTitle(source.name)}`;
}

/** Project the same native DIP topology used by the HUD. No EDID or HWND leaves main. */
function projectChosenTopology(source, { displays, primaryId, activeId }) {
  const surface = source.id.startsWith("screen:") ? "monitor" : "window";
  const result = { surface, title: safeTitle(source.name), monitors: [],
    activeMonitor: null, selectedMonitor: null };
  if (!Array.isArray(displays) || displays.length < 1 || displays.length > 8) return result;
  const ids = new Set();
  for (const display of displays) {
    const { id, bounds, scaleFactor } = display;
    if (!Number.isSafeInteger(id) || ids.has(id) || !bounds || typeof scaleFactor !== "number"
        || !Number.isFinite(scaleFactor) || scaleFactor < 0.5 || scaleFactor > 4
        || ![bounds.x, bounds.y, bounds.width, bounds.height].every(Number.isSafeInteger)
        || Math.abs(bounds.x) > 100000 || Math.abs(bounds.y) > 100000
        || bounds.width < 1 || bounds.height < 1 || bounds.width > 16384 || bounds.height > 16384) return result;
    ids.add(id);
  }
  if (!ids.has(primaryId)) return result;
  const ordered = displays.slice().sort((a, b) => a.bounds.x - b.bounds.x || a.bounds.y - b.bounds.y || a.id - b.id);
  result.monitors = ordered.map(({ id, bounds: { x, y, width, height }, scaleFactor }, index) =>
    ({ number: index + 1, x, y, width, height, scaleFactor, primary: id === primaryId }));
  const indexFor = predicate => {
    const index = ordered.findIndex(predicate);
    return index < 0 ? null : index + 1;
  };
  result.activeMonitor = indexFor(display => display.id === activeId);
  result.selectedMonitor = source.display_id
    ? indexFor(display => String(display.id) === source.display_id) : null;
  return result;
}

/** Electron grants only the explicitly chosen source, never the default or all screens. */
function installDesktopSourcePicker(session, { window: target, capturer, dialog, origin, topology }) {
  let choosing = false;
  const current = () => typeof target === "function" ? target() : target;
  session.setDisplayMediaRequestHandler((request, callback) => {
    const window = current();
    const eligible = () => window && current() === window && !window.isDestroyed() && window.isVisible() &&
      request.frame === window.webContents.mainFrame && request.securityOrigin === origin &&
      request.userGesture === true && request.videoRequested === true && request.audioRequested === false;
    if (choosing || !eligible() || !window.isFocused()) { callback({}); return; }
    choosing = true;
    void (async () => {
      let selected;
      try {
        const choices = (await capturer.getSources({
          types: ["screen", "window"], thumbnailSize: { width: 0, height: 0 }, fetchWindowIcons: false,
        })).filter(source => /^(?:screen|window):/.test(source.id)).slice(0, MAX_SOURCES);
        let offset = 0;
        while (choices.length && eligible()) {
          const page = choices.slice(offset, offset + MAX_CHOICES);
          const labels = ["İptal", ...page.map((choice, index) => label(choice, offset + index))];
          const next = offset + page.length < choices.length ? labels.push("Sonraki kaynaklar") - 1 : -1;
          const previous = offset > 0 ? labels.push("Önceki kaynaklar") - 1 : -1;
          const { response } = await dialog.showMessageBox(window, {
            title: "AURA · Ekran veya pencere seç",
            type: "question", buttons: labels, defaultId: 0, cancelId: 0, noLink: true,
            message: "Yalnız seçtiğin kaynaktan tek kare alınacak.",
            detail: "Ses, diğer ekranlar ve diğer pencereler paylaşılmayacak. Hiçbir şey sunucuya gönderilmeyecek.",
          });
          if (response === next && next !== -1) { offset += MAX_CHOICES; continue; }
          if (response === previous && previous !== -1) { offset -= MAX_CHOICES; continue; }
          if (response >= 1 && response <= page.length) selected = page[response - 1];
          break;
        }
      } catch {
        // Cancellation, permissions, or a stale source always fail closed.
      } finally {
        const accepted = selected && eligible();
        choosing = false;
        if (accepted && topology) {
          try {
            request.frame.send("aura-selected-source-topology", projectChosenTopology(selected, topology()));
          } catch {
            // Metadata unavailable does not create an alternate capture source.
          }
        }
        callback(accepted ? { video: selected } : {});
      }
    })();
  });
}

module.exports = { installDesktopSourcePicker, projectChosenTopology };
