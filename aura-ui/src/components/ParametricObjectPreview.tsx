import { useEffect, useMemo, useRef, useState } from "react";
import { previewParametricObject, reviseParametricObject, type ParametricPrototype } from "../api/client";
import SceneCameraPreview from "./SceneCameraPreview";
import { usePointedPrototypeVoice } from "../voice/usePointedPrototypeVoice";
import type { HandPreview } from "../spatial/sceneHandPreview";
import PrototypeEngineeringReport from "./PrototypeEngineeringReport";
import { hitsLocalMesh, localMeshPath, projectLocalPoints, type LocalGlbPart } from "../spatial/localGlbPreview";
import { encodeParametricGlb, PROTOTYPE_GLB_TYPE } from "../spatial/parametricGlb";

const dimensionLabels: Record<string, string> = {
  width_mm: "genişlik", depth_mm: "derinlik", height_mm: "yükseklik", radius_mm: "yarıçap",
};

function asPart(model: ParametricPrototype): LocalGlbPart {
  if (!["kutu", "silindir"].includes(model.shape) || model.physically_validated !== false
      || model.manufacturing_approved !== false || !/^#[0-9a-f]{6}$/i.test(model.display_color)
      || !Array.isArray(model.vertices_mm) || model.vertices_mm.length > 600
      || !Array.isArray(model.triangles) || model.triangles.length < 4 || model.triangles.length > 2048
      || model.vertices_mm.some(point => !Array.isArray(point) || point.length !== 3 ||
        !point.every(coord => Number.isFinite(coord) && Math.abs(coord) <= 500))) throw new Error("Geçersiz model.");
  const points = model.triangles.flatMap(face => {
    if (!Array.isArray(face) || face.length !== 3 ||
      face.some(index => !Number.isSafeInteger(index) || index < 0 || index >= model.vertices_mm.length)) {
      throw new Error("Geçersiz model üçgeni.");
    }
    return face.map(index => model.vertices_mm[index]);
  });
  return { label: model.shape, points, totalTriangles: model.triangles.length };
}

const sampleBox = "kutu genişlik 30 mm, derinlik 2 cm, yükseklik 15 mm, malzeme ahşap oluştur";
const sampleCylinder = "silindir yarıçap 12 mm, yükseklik 30 mm, malzeme plastik oluştur";

export default function ParametricObjectPreview() {
  const [command, setCommand] = useState(sampleBox);
  const [model, setModel] = useState<ParametricPrototype | null>(null);
  const voice = usePointedPrototypeVoice(model);
  const [pointVoice, setPointVoice] = useState(false);
  const [pointer, setPointer] = useState<HandPreview["pointing"]>(null);
  const [part, setPart] = useState<LocalGlbPart | null>(null);
  const [edit, setEdit] = useState("");
  const [editNotice, setEditNotice] = useState("");
  const [saveNotice, setSaveNotice] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [yaw, setYaw] = useState(30);
  const [dims, setDims] = useState<Record<string, string>>({});
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => { active.current?.abort(); active.current = null; }, []);
  const projected = useMemo(() => part ? projectLocalPoints(part, yaw, 25) : [], [part, yaw]);
  const path = useMemo(() => localMeshPath(projected), [projected]);

  function observePoint(change: HandPreview) {
    if (!model || !pointVoice || change.lost) {
      setPointer(null);
      voice.observe(false);
      return;
    }
    if (change.pointing === undefined) return;
    const point = change.pointing;
    setPointer(point);
    voice.observe(!!point && hitsLocalMesh(projected, point.x, point.y));
  }

  function applyGeometry(result: ParametricPrototype) {
    const shape = asPart(result);
    setSaveNotice("");
    setPart(shape);
    setModel(result);
    setDims(Object.fromEntries(Object.entries(result.parameters_mm).map(([name, mm]) => [name, String(mm)])));
  }

  function saveModel() {
    if (!model || active.current || document.visibilityState !== "visible") return;
    try {
      const file = encodeParametricGlb(model);
      const url = URL.createObjectURL(new Blob([file], { type: PROTOTYPE_GLB_TYPE }));
      try {
        const link = document.createElement("a");
        link.href = url;
        link.download = model.shape === "kutu" ? "aura-kutu.glb" : "aura-silindir.glb";
        link.click();
        setSaveNotice("Tarayıcıya yerel GLB indirme isteği verildi.");
      } finally {
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
    } catch {
      setSaveNotice("GLB dışa aktarılamadı.");
    }
  }

  async function revise(value = edit) {
    if (!model || !value.trim() || active.current || document.visibilityState !== "visible") return;
    const job = new AbortController();
    active.current = job;
    setBusy(true);
    setEditNotice("");
    try {
      const result = await reviseParametricObject(model, value, AbortSignal.any([job.signal, AbortSignal.timeout(10_000)]));
      if (active.current !== job) return;
      if (result.status === "needs_amount") {
        setEditNotice(result.message + " Şu an " + result.current_mm + " mm; model değişmedi.");
      } else {
        applyGeometry(result.model);
        setEditNotice(dimensionLabels[result.field] + ": " + result.before_mm + " → " + result.after_mm + " mm");
        setEdit("");
      }
    } catch {
      if (active.current === job) setEditNotice("Düzenleme uygulanmadı. Örneğin: yüksekliğini 5 mm artır.");
    } finally {
      if (active.current === job) { active.current = null; setBusy(false); }
    }
  }

  async function generate(value: string) {
    if (active.current || !value.trim() || document.visibilityState !== "visible") return;
    const job = new AbortController();
    active.current = job;
    setBusy(true);
    setNotice("");
    try {
      const result = await previewParametricObject(value, AbortSignal.any([job.signal, AbortSignal.timeout(10_000)]));
      if (active.current !== job) return;
      applyGeometry(result);
      setEdit("");
      setEditNotice("");
    } catch {
      if (active.current === job) setNotice("Model oluşturulamadı. Kutu için üç boyutu, silindir için yarıçap ve yüksekliği mm veya cm ile belirt; malzemeyi de yaz.");
    } finally {
      if (active.current === job) { active.current = null; setBusy(false); }
    }
  }

  return <section aria-label="Yerel parametrik model" className="space-y-2">
    <h3>Türkçe komutla basit 3B model</h3>
    <p>Katı kutu veya silindir. Malzeme yalnız görünüm rengidir; sağlamlık ve üretim onayı değildir.</p>
    <button type="button" disabled={busy} onClick={() => setCommand(sampleBox)}>Kutu komutu</button>
    <button type="button" disabled={busy} onClick={() => setCommand(sampleCylinder)}>Silindir komutu</button>
    <label className="block">Boyut ve malzeme komutu
      <textarea className="w-full rounded bg-slate-950 p-2" rows={3} value={command} maxLength={400}
        disabled={busy} onChange={event => setCommand(event.currentTarget.value)} />
    </label>
    <button type="button" disabled={busy || !command.trim()} onClick={() => void generate(command)}>Modeli yerelde oluştur</button>
    {notice && <p role="status">{notice}</p>}
    {model && <>
      <svg viewBox="0 0 320 200" role="img" aria-label="Girilen boyutlarla üretilen 3B tel kafes" className="w-full bg-slate-950">
        <path d={path} fill="none" stroke={model.display_color} strokeWidth="0.7" />
        {pointer && <circle cx={pointer.x * 320} cy={pointer.y * 200} r={voice.ready ? 5 : 3}
          fill={voice.ready ? "#fcd34d" : "#6ee7b7"} aria-hidden="true" />}
      </svg>
      <label className="block">Döndür: {yaw}°
        <input type="range" min={-180} max={180} value={yaw} onChange={event => setYaw(Number(event.currentTarget.value))} />
      </label>
      <p>{model.shape} · Görünüm: {model.material}</p>
      <button type="button" aria-expanded={pointVoice} onClick={() => {
        voice.clear(); setPointer(null); setPointVoice(value => !value);
      }}>{pointVoice ? "İşaret ve ses panelini kapat" : "İşaret ederek sesli düzenle"}</button>
      {pointVoice && <>
        <p>Yalnız bu sahnedeki modeli işaret et. Kamera, el takibi ve mikrofon ayrı ayrı açılır.</p>
        <SceneCameraPreview reportPointer onGesture={observePoint} onTrackingStop={() => {
          voice.clear(); setPointer(null);
        }} />
        <button type="button" disabled={!voice.ready || voice.busy || busy} onClick={() => void voice.start()}>
          İşaret edilen model için sesi kaydet (4 sn)
        </button>
        {voice.busy && <button type="button" onClick={() => voice.clear("Ses kaydı iptal edildi.")}>Kaydı iptal et</button>}
        {voice.draft !== "" && <>
          <label className="block">Ses taslağını kontrol et
            <input maxLength={160} value={voice.draft} onChange={event => voice.editDraft(event.currentTarget.value)} />
          </label>
          <button type="button" disabled={busy || !voice.ready} onClick={() => {
            const value = voice.takeReviewedDraft();
            if (value) void revise(value);
          }}>Bu modele sesli taslağı uygula</button>
        </>}
        {voice.status && <p role="status">{voice.status}</p>}
      </>}

      <label className="block">Bu modeli Türkçe komutla düzenle
        <input value={edit} maxLength={160} disabled={busy} placeholder="yüksekliğini 5 mm artır"
          onChange={event => setEdit(event.currentTarget.value)} />
      </label>
      <button type="button" disabled={busy || !edit.trim()} onClick={() => void revise()}>Düzenlemeyi uygula</button>
      {editNotice && <p role="status">{editNotice}</p>}
      <button type="button" disabled={busy} onClick={saveModel}>Bu modeli yerel GLB olarak indir</button>
      {saveNotice && <p role="status">{saveNotice}</p>}
      <PrototypeEngineeringReport key={JSON.stringify([model.shape, model.parameters_mm, model.material])} current={model} />

      {Object.entries(dims).map(([name, value]) => <label className="block" key={name}>
        {dimensionLabels[name]} (mm)
        <input type="number" min={0.1} max={500} step={0.001} value={value} disabled={busy}
          onChange={event => setDims({ ...dims, [name]: event.currentTarget.value })} />
      </label>)}
      <button type="button" disabled={busy || Object.values(dims).some(value => !value)}
        onClick={() => {
          const updated = model.shape + " " + Object.entries(dims).map(([key, value]) =>
            dimensionLabels[key] + " " + value + " mm").join(", ") + ", malzeme " + model.material + " oluştur";
          setCommand(updated);
          void generate(updated);
        }}>Boyutları uygula</button>
    </>}
  </section>;
}
