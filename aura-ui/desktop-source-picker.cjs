"use strict";

const MAX_CHOICES = 8;
const MAX_SOURCES = 64;

function label(source, index) {
  const title = String(source.name || "").replace(/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g, " ")
    .replaceAll("&", "＆").trim().slice(0, 100);
  return `${index + 1}. ${source.id.startsWith("screen:") ? "Ekran" : "Pencere"}: ${title || "Adsız"}`;
}

/** Electron grants only the explicitly chosen source, never the default or all screens. */
function installDesktopSourcePicker(session, { window, capturer, dialog, origin }) {
  let choosing = false;
  const eligible = request => !window.isDestroyed() && window.isVisible() &&
    request.frame === window.webContents.mainFrame && request.securityOrigin === origin &&
    request.userGesture === true && request.videoRequested === true && request.audioRequested === false;
  session.setDisplayMediaRequestHandler((request, callback) => {
    if (choosing || !eligible(request) || !window.isFocused()) { callback({}); return; }
    choosing = true;
    void (async () => {
      let selected;
      try {
        const choices = (await capturer.getSources({
          types: ["screen", "window"], thumbnailSize: { width: 0, height: 0 }, fetchWindowIcons: false,
        })).filter(source => /^(?:screen|window):/.test(source.id)).slice(0, MAX_SOURCES);
        let offset = 0;
        while (choices.length && eligible(request)) {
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
        const accepted = selected && eligible(request);
        choosing = false;
        callback(accepted ? { video: selected } : {});
      }
    })();
  });
}

module.exports = { installDesktopSourcePicker };
