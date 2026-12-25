import { useEffect, useRef, useState } from "react";
import { allowChatManagedApps, chatStartManagedApplication, AuraApiError } from "../api/client";

export default function ChatManagedApp({ onResult }: { onResult: (message: string) => void }) {
  const [appId, setAppId] = useState("");
  const [pending, setPending] = useState<{ appId: string; approvalId: string } | null>(null);
  const [status, setStatus] = useState("");
  const [working, setWorking] = useState(false);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => { active.current?.abort(); active.current = null; }, []);

  if (!allowChatManagedApps()) return <p>Uygulama açma yalnız bu cihazdaki yerel AURA oturumunda kullanılabilir.</p>;
  async function start(useApproval: boolean) {
    if (active.current || document.visibilityState !== "visible") return;
    if (useApproval && !pending) return;
    const target = useApproval && pending ? pending.appId : appId.trim();
    const approval = useApproval && pending ? pending.approvalId : null;
    const controller = new AbortController();
    active.current = controller;
    setWorking(true);
    setStatus("");
    try {
      const result = await chatStartManagedApplication(target, approval, AbortSignal.any([
        controller.signal, AbortSignal.timeout(15_000),
      ]));
      if (active.current !== controller || controller.signal.aborted) return;
      if (result.state === "approval_required" && result.approval_id) {
        setPending({ appId: target, approvalId: result.approval_id });
        setStatus("İstek kaydedildi. Bu cihazdaki bağımsız Owner incelemesinde onaylanmadan başlatılmaz.");
      } else {
        setPending(null);
        setStatus("Yerel sağlayıcı uygulamayı çalışıyor olarak bildirdi.");
        onResult(target + ": Yerel sağlayıcı uygulamayı çalışıyor olarak bildirdi.");
      }
    } catch (reason) {
      if (active.current !== controller || controller.signal.aborted) return;
      setStatus(reason instanceof AuraApiError && reason.status === 403
        ? "İzin veya bu istek için tüketilebilir bağımsız onay yok."
        : reason instanceof AuraApiError && (reason.status === 404 || reason.status === 503)
        ? "Uygulama sağlayıcısı yapılandırılmamış veya kullanılamıyor. Başlatma doğrulanmadı."
        : "Başlatma doğrulanmadı. Otomatik tekrar yapılmadı.");
    } finally {
      if (active.current === controller) { active.current = null; setWorking(false); }
    }
  }

  return <section aria-label="Sohbetten yönetilen uygulama aç" className="space-y-2">
    <h3>Yönetilen uygulama aç</h3>
    <p>Yalnız Owner’ın önceden yapılandırdığı uygulamalar. Dosya yolu, kabuk komutu veya argüman kabul edilmez.</p>
    <label className="block">Kayıtlı uygulama kimliği
      <input value={appId} maxLength={48} disabled={working || pending !== null}
        onChange={event => setAppId(event.currentTarget.value)} />
    </label>
    {!pending ? <button type="button" className="astral-pill"
      disabled={working || !/^[a-z][a-z0-9_-]{0,47}$/.test(appId.trim())} onClick={() => void start(false)}>
      Açmak için onay iste</button>
    : <>
      <p>Kayıtlı istek: <bdi>{pending.appId}</bdi> · <bdi>{pending.approvalId}</bdi></p>
      <button type="button" className="astral-pill" disabled={working} onClick={() => void start(true)}>
        Bağımsız onaydan sonra aç</button>
      <button type="button" className="astral-pill" disabled={working} onClick={() => { setPending(null); setStatus(
        "Bu karttaki istek temizlendi. Var olan onay kaydı bağımsız incelemede kalır."); }}>
        Kartı temizle</button>
    </>}
    {status && <p role="status">{status}</p>}
  </section>;
}
