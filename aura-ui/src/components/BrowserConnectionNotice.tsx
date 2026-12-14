import { useEffect, useState } from "react";

type ConnectionNotice = "offline" | "reconnected" | null;

// A browser connectivity hint does not prove that Core (especially local Core) is reachable.
export default function BrowserConnectionNotice() {
  const [notice, setNotice] = useState<ConnectionNotice>(() =>
    typeof navigator !== "undefined" && navigator.onLine === false ? "offline" : null);
  useEffect(() => {
    let wasOffline = navigator.onLine === false;
    function refresh() {
      const offline = navigator.onLine === false;
      if (offline === wasOffline) return;
      wasOffline = offline;
      setNotice(offline ? "offline" : "reconnected");
    }
    window.addEventListener("offline", refresh);
    window.addEventListener("online", refresh);
    setNotice(wasOffline ? "offline" : null);
    refresh();
    return () => {
      window.removeEventListener("offline", refresh);
      window.removeEventListener("online", refresh);
    };
  }, []);
  useEffect(() => {
    if (notice !== "reconnected") return;
    const timer = window.setTimeout(() => setNotice(current => current === "reconnected" ? null : current), 8000);
    return () => window.clearTimeout(timer);
  }, [notice]);

  return <div id="aura-browser-connection" role="status" aria-live="polite" aria-atomic="true"
    className={notice ? "astral-status" : "sr-only"}>
    {notice === "offline" ? "Tarayıcı çevrimdışı görünüyor. Uzak AURA’ya gönderim başarısız olabilir."
      : notice === "reconnected" ? "Tarayıcı bağlantıyı yeniden algıladı. Gerekirse gönderimi yeniden deneyebilirsin." : ""}
  </div>;
}
