import { useEffect, useRef, useState } from "react";
import { allowChatManagedApps, readConnectedHome, readConnectedHomeState, type HomeInventoryEntry } from "../api/client";
import { compareDeviceInventories, inventoryExample } from "../devices/deviceInventoryPreview";
const states: Record<string, string> = { on: "açık", off: "kapalı", active: "etkin", idle: "boşta" };

function ConnectedHomePanel() {
  const [inventory, setInventory] = useState<HomeInventoryEntry[] | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => { active.current?.abort(); active.current = null; }, []);
  if (!allowChatManagedApps()) return null;

  async function check(entry?: HomeInventoryEntry) {
    if (active.current || (entry && entry.available !== true)) return;
    const job = new AbortController();
    active.current = job;
    setBusy(true);
    setMessage("");
    if (!entry) setInventory(null);
    const signal = AbortSignal.any([job.signal, AbortSignal.timeout(10_000)]);
    try {
      if (entry) {
        const state = await readConnectedHomeState(entry.device_id, signal);
        if (active.current !== job) return;
        if (state.read_only !== true || state.device_id !== entry.device_id || !Object.hasOwn(states, state.state)) {
          throw new Error("Cihazın durumu doğrulanamadı.");
        }
        setMessage(state.device_id + ": " + states[state.state] + " · sağlayıcının son durum bildirimi.");
      } else {
        const result = await readConnectedHome(signal);
        if (active.current !== job) return;
        if (result.read_only !== true || !Array.isArray(result.devices) || result.devices.length > 64) {
          throw new Error("Cihaz envanteri doğrulanamadı.");
        }
        setInventory(result.devices);
        if (!result.devices.length) setMessage("Yetkili envanterde cihaz yok.");
      }
    } catch {
      if (active.current === job) setMessage("Bağlı ve izinli bir sağlayıcıdan güncel bilgi alınamadı.");
    } finally {
      if (active.current === job) { active.current = null; setBusy(false); }
    }
  }

  return <section aria-label="Bağlı ev cihazları" className="space-y-2 border-b border-cyan-900 pb-3">
    <h3 className="font-semibold">Home Assistant · Salt okunur</h3>
    <p>Yalnız yapılandırılmış, izinli envanter sorgulanır. Ağ taranmaz ve cihaz komutu gönderilmez.</p>
    <button className="astral-pill" type="button" disabled={busy} onClick={() => void check()}>İzinli envanteri oku</button>
    {!!inventory?.length && <ul>
      {inventory.map(entry => <li key={entry.device_id}>
        <bdi>{entry.device_id}</bdi>{" "}
        {entry.available === true
          ? <button className="astral-pill" type="button" disabled={busy} onClick={() => void check(entry)}>
            Güncel durumu oku</button>
          : <span>Sağlayıcı cihazı kullanılabilir bildirmedi</span>}
      </li>)}
    </ul>}
    {message && <p role="status">{message}</p>}
  </section>;
}

const groupLabels = { wired:"Kablolu", wireless:"Kablosuz", unassigned:"Bağlantı türü bilinmiyor" };

export default function DeviceInventoryPreview() {
  const [preview, setPreview] = useState<ReturnType<typeof compareDeviceInventories> | null>(null);
  return <div className="space-y-3"><ConnectedHomePanel /><section aria-label="Örnek cihaz envanteri" className="space-y-3 rounded border border-cyan-900 p-4">
    <h3 className="font-semibold text-cyan-100">Örnek cihaz envanteri</h3>
    <p className="text-sm text-slate-400">
      İki kurgusal envanter görüntüsü karşılaştırılır. Bu kart ağ taramaz, gerçek cihazlara bağlanmaz veya canlı bağlantı durumu göstermez.
    </p>
    <button className="astral-pill" type="button" onClick={() =>
      setPreview(compareDeviceInventories(inventoryExample.before, inventoryExample.after))}>Örnek karşılaştırmayı aç</button>
    {preview && <div className="space-y-2 text-sm">
      <p role="status">{preview.added.length} yeni · {preview.missing.length} listede yok · {preview.moved.length} grup değiştirdi</p>
      <ul className="list-disc space-y-1 pl-5">
        {preview.added.map(device => <li key={"add:"+device.id}>Yeni: {device.label}</li>)}
        {preview.missing.map(device => <li key={"missing:"+device.id}>Son listede yok: {device.label}</li>)}
        {preview.moved.map(device => <li key={"move:"+device.id}>{device.label}: {groupLabels[device.from]} → {groupLabels[device.to]}</li>)}
      </ul>
      <div className="grid gap-2 sm:grid-cols-3">
        {preview.groups.map(({group,devices}) => <section key={group} className="rounded border border-cyan-900 p-2" aria-label={groupLabels[group]}>
          <h4 className="font-medium">{groupLabels[group]}</h4>
          <ul>{devices.map(device => <li key={device.id}>{device.label}</li>)}</ul>
          {!devices.length && <span>Bu grupta kayıt yok</span>}
        </section>)}
      </div>
      <button className="astral-pill" type="button" onClick={() => setPreview(null)}>Karşılaştırmayı kapat</button>
    </div>}
  </section></div>;
}
