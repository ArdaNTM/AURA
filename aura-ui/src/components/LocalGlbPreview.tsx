import { useEffect, useMemo, useRef, useState } from "react";
import SceneCameraPreview from "./SceneCameraPreview";
import type { HandPreview } from "../spatial/sceneHandPreview";
import { MAX_LOCAL_GLB_BYTES, projectLocalPart, readLocalGlbModel, type LocalGlbModel } from "../spatial/localGlbPreview";

export default function LocalGlbPreview() {
  const request = useRef(0);
  const [sourceName, setSourceName] = useState("");
  const [handControls, setHandControls] = useState(false);
  const [pointer, setPointer] = useState<HandPreview["pointing"]>(null);
  const [grabbed, setGrabbed] = useState(false);
  const activeGrab = useRef(false);
  const [picked, setPicked] = useState<File | null>(null);
  const [model, setModel] = useState<LocalGlbModel | null>(null);
  const [selected, setSelected] = useState(-1);
  const [yaw, setYaw] = useState(30);
  const [pitch, setPitch] = useState(20);
  const [zoom, setZoom] = useState(1);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => () => { request.current++; }, []);

  const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));
  function clearGesture() {
    activeGrab.current = false;
    setGrabbed(false);
    setPointer(null);
  }

  function handleGesture(change: HandPreview) {
    if (!handControls || !part) return;
    if (change.lost) { clearGesture(); return; }
    if (change.released) { activeGrab.current = false; setGrabbed(false); }
    if (change.pointing !== undefined) setPointer(change.pointing);
    if (change.selection) { activeGrab.current = true; setGrabbed(true); }
    if (!activeGrab.current) return;
    const degrees = 180 / Math.PI;
    if (Number.isFinite(change.yaw) && change.yaw) setYaw(value => clamp(value + change.yaw * degrees, -180, 180));
    if (Number.isFinite(change.pitch) && change.pitch) setPitch(value => clamp(value + change.pitch * degrees, -90, 90));
  }

  function reset(file: File | null) {
    setHandControls(false);
    clearGesture();
    request.current++;
    setPicked(file);
    setSourceName("");
    setModel(null);
    setSelected(-1);
    setYaw(30);
    setPitch(20);
    setZoom(1);
    setWorking(false);
    setError("");
  }

  async function openFile() {
    if (!picked || working) return;
    if (!/\.glb$/i.test(picked.name) || !picked.size || picked.size > MAX_LOCAL_GLB_BYTES) {
      setError("En fazla 4 MB boyutunda dolu bir GLB dosyası seç.");
      return;
    }
    const token = ++request.current;
    setWorking(true);
    setError("");
    try {
      const bytes = await picked.arrayBuffer();
      if (token !== request.current) return;
      const parsed = readLocalGlbModel(bytes);
      setModel(parsed);
      setSourceName(picked.name.replace(/[\p{Cc}\p{Cf}]/gu, "").slice(0, 120));
      setSelected(parsed.assembly ? -1 : 0);
      setPicked(null);
    } catch (reason) {
      if (token === request.current) setError(reason instanceof Error ? reason.message : "GLB okunamadı.");
    } finally {
      if (token === request.current) setWorking(false);
    }
  }

  const part = selected === -1 ? model?.assembly : model?.parts[selected];
  const path = useMemo(() => part ? projectLocalPart(part, yaw, pitch, zoom) : "", [part, yaw, pitch, zoom]);
  return <section aria-label="Yerel GLB önizleme" className="space-y-3 rounded border border-cyan-900 p-4">
    <h3 className="font-semibold text-cyan-100">Yerel GLB parça önizleme</h3>
    <p className="text-sm text-slate-400">
      Seçtiğin GLB’yi çevrimdışı, döndürülebilir tel kafes olarak incele. Birleşik sahne desteklenen parça konumlarını gösterir;
      malzeme, doku ve animasyon gösterilmez.
    </p>
    <label className="block text-sm">GLB dosyası seç
      <input type="file" accept=".glb" className="mt-2 block max-w-full" onChange={event => {
        const file = event.currentTarget.files?.[0];
        event.currentTarget.value = "";
        if (file) reset(file);
      }} />
    </label>
    {picked && <button className="astral-pill" type="button" disabled={working} onClick={() => void openFile()}>
      {working ? "Yerelde okunuyor…" : "Seçtiğim GLB’yi yerelde aç"}
    </button>}
    {(picked || part) && <button className="astral-pill" type="button" onClick={() => reset(null)}>Önizlemeyi temizle</button>}
    {error && <p role="alert" className="text-amber-300">{error}</p>}
    {part && <>
      <p className="text-xs">Kaynak: senin seçtiğin yerel model · <bdi>{sourceName}</bdi></p>
      <label className="block text-sm">Görünüm
        <select className="ml-2 max-w-full" value={selected} onChange={event => {
          clearGesture();
          setHandControls(false);
          setSelected(Number(event.currentTarget.value));
        }}>
          {model?.assembly && <option value={-1}>Birleşik sahne</option>}
          {model?.parts.map(({ label }, i) => <option key={i} value={i}>{label}</option>)}
        </select>
      </label>
      <svg viewBox="0 0 320 200" role="img" aria-label="Seçilen parçanın döndürülebilir tel kafes görünümü"
        className="w-full rounded bg-slate-950 text-cyan-300">
        <path d={path} fill="none" stroke="currentColor" strokeWidth="0.65" />
        {pointer && <circle cx={pointer.x * 320} cy={pointer.y * 200} r={grabbed ? 5 : 3}
          fill={grabbed ? "#fcd34d" : "#6ee7b7"} aria-hidden="true" />}
      </svg>
      <label className="block text-sm">Yatay döndürme: {yaw}°
        <input type="range" min={-180} max={180} value={yaw} className="ml-2"
          onChange={event => setYaw(Number(event.currentTarget.value))} />
      </label>
      <label className="block text-sm">Dikey eğim: {pitch}°
        <input type="range" min={-90} max={90} value={pitch} className="ml-2"
          onChange={event => setPitch(Number(event.currentTarget.value))} />
      </label>
      <label className="block text-sm">Yakınlık: %{Math.round(zoom * 100)}
        <input type="range" min={0.5} max={2.5} step={0.05} value={zoom} className="ml-2"
          onChange={event => setZoom(Number(event.currentTarget.value))} />
      </label>
      <button type="button" className="astral-pill" onClick={() => { setYaw(30); setPitch(20); setZoom(1); }}>
        Görünümü sıfırla
      </button>
      <button type="button" className="astral-pill" aria-expanded={handControls}
        onClick={() => { clearGesture(); setHandControls(value => !value); }}>
        {handControls ? "El kontrolünü kapat" : "Bu modeli el hareketleriyle incele"}
      </button>
      {handControls && <>
        <p>İşaretçi yalnız bu önizlemede görünür. Sıkıştır ve hareket ettir; parmaklarını açınca modeli bırakır.</p>
        <p aria-live="polite">{grabbed ? "Seçili görünüm tutuluyor." : "Seçili görünüm serbest."}</p>
        <SceneCameraPreview onGesture={handleGesture} reportPointer onTrackingStop={clearGesture}
          onZoom={delta => { if (Number.isFinite(delta)) setZoom(value => clamp(value - delta, 0.5, 2.5)); }} />
      </>}
      <p className="text-xs text-slate-400">
        {part.points.length / 3} / {part.totalTriangles} üçgen çiziliyor. Karmaşık parçalar örneklenir.
      </p>
    </>}
  </section>;
}
