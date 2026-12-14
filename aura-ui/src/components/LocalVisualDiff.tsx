import { useEffect, useRef, useState } from "react";
import { readLocalOcrImage } from "../vision/localOcrImage";
import { compareAlignedPixels, makeChangedPixelLayer, makeVisualReviewReport, DIFF_SIDE_LIMIT, validateDiffRegion, type DiffRect } from "../vision/localVisualDiff";

type Side = "before" | "after";
const labels = { before: "Önceki görsel", after: "Sonraki görsel" };
const number = new Intl.NumberFormat("tr-TR", { maximumFractionDigits: 2 });

function SourceOverview({ image, rect, label }: { image: ImageData; rect: DiffRect; label: string }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const scale = Math.min(1, 320 / image.width, 240 / image.height);
  const width = Math.max(1, Math.round(image.width * scale));
  const height = Math.max(1, Math.round(image.height * scale));
  useEffect(() => {
    let active = true;
    void createImageBitmap(image, { resizeWidth: width, resizeHeight: height }).then(bitmap => {
      try {
        if (active) ref.current?.getContext("2d", { alpha: false })?.drawImage(bitmap, 0, 0);
      } finally { bitmap.close(); }
    }).catch(() => { /* Exact pixel comparison does not depend on the scaled overview. */ });
    return () => { active = false; };
  }, [image, width, height]);
  return <div className="relative inline-block max-w-full">
    <canvas ref={ref} width={width} height={height} role="img" aria-label={label + " önizlemesi"}
      className="block h-auto max-w-full rounded" />
    {validateDiffRegion(image.width, image.height, rect) && <span aria-hidden="true"
      className="pointer-events-none absolute border-2 border-cyan-300"
      style={{ left: (rect.x / image.width * 100) + "%", top: (rect.y / image.height * 100) + "%",
        width: (rect.width / image.width * 100) + "%", height: (rect.height / image.height * 100) + "%" }} />}
  </div>;
}

function PixelCanvas({ pixels, width, height, label, alpha = false }: {
  pixels: Uint8ClampedArray;
  width: number;
  height: number;
  label: string;
  alpha?: boolean;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    ref.current?.getContext("2d", { alpha })
      ?.putImageData(new ImageData(new Uint8ClampedArray(pixels), width, height), 0, 0);
  }, [pixels, width, height, alpha]);
  return <figure className="space-y-1">
    <figcaption>{label}</figcaption>
    <canvas ref={ref} width={width} height={height} role="img" aria-label={label}
      className="h-auto max-w-full rounded border border-slate-700" />
  </figure>;
}

// The parent unmounts this viewer whenever the reviewed image or region changes.
function VisualReviewWipe({ result, rect }: {
  result: ReturnType<typeof compareAlignedPixels>; rect: DiffRect;
}) {
  const [cut, setCut] = useState(50);
  const split = Math.round(rect.width * cut / 100);
  const before = useRef<HTMLCanvasElement>(null);
  const after = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    before.current?.getContext("2d", { alpha: false })
      ?.putImageData(new ImageData(new Uint8ClampedArray(result.beforeCrop), rect.width, rect.height), 0, 0);
    after.current?.getContext("2d", { alpha: false })
      ?.putImageData(new ImageData(new Uint8ClampedArray(result.afterCrop), rect.width, rect.height), 0, 0);
  }, [result, rect.width, rect.height]);

  const edge = (split / rect.width * 100) + "%";
  return <figure className="space-y-2">
    <figcaption>Hizalı geçiş: solda önceki, sağda sonraki bölge</figcaption>
    <div role="img" aria-label="Önce ve sonra aynı konumda" className="relative inline-block max-w-full">
      <canvas aria-hidden="true" ref={after} width={rect.width} height={rect.height} className="block h-auto max-w-full" />
      <canvas aria-hidden="true" ref={before} width={rect.width} height={rect.height}
        className="absolute inset-0 block h-full w-full" style={{ clipPath: "inset(0 calc(100% - " + edge + ") 0 0)" }} />
      {split > 0 && split < rect.width && <div aria-hidden="true"
        className="pointer-events-none absolute inset-y-0 border-l-2 border-cyan-300" style={{ left: edge }} />}
    </div>
    <label className="grid gap-1">
      Görsel geçişi
      <input type="range" min={0} max={100} step={1} value={cut}
        aria-valuetext={"Önceki bölgenin yüzde " + number.format(split / rect.width * 100) + " kadarı görünür"}
        onChange={event => setCut(event.currentTarget.valueAsNumber)} />
    </label>
    <div className="flex flex-wrap gap-2">
      <button type="button" className="astral-pill" onClick={() => setCut(100)}>Yalnız önceki</button>
      <button type="button" className="astral-pill" onClick={() => setCut(50)}>Ortadan böl</button>
      <button type="button" className="astral-pill" onClick={() => setCut(0)}>Yalnız sonraki</button>
    </div>
  </figure>;
}

export default function LocalVisualDiff() {
  const pending = useRef<Partial<Record<Side, AbortController>>>({});
  const inputs = useRef<Partial<Record<Side, HTMLInputElement | null>>>({});
  const [pictures, setPictures] = useState<Partial<Record<Side, ImageData>>>({});
  const [rect, setRect] = useState<DiffRect>({ x: 0, y: 0, width: 1, height: 1 });
  const [threshold, setThreshold] = useState(12);
  const [loading, setLoading] = useState<Partial<Record<Side, boolean>>>({});
  const [problems, setProblems] = useState<Partial<Record<Side, string>>>({});
  const [result, setResult] = useState<ReturnType<typeof compareAlignedPixels> | null>(null);
  const [layer, setLayer] = useState<Uint8ClampedArray | null>(null);
  const [open, setOpen] = useState(false);
  const [showWipe, setShowWipe] = useState(false);

  function cancelReads() {
    Object.values(pending.current).forEach(item => item.abort());
    pending.current = {};
  }

  function clear() {
    cancelReads();
    Object.values(inputs.current).forEach(input => { if (input) input.value = ""; });
    setPictures({}); setLoading({}); setResult(null); setLayer(null); setShowWipe(false); setProblems({});
  }

  useEffect(() => {
    const hide = () => { if (document.visibilityState !== "visible") clear(); };
    document.addEventListener("visibilitychange", hide);
    window.addEventListener("pagehide", clear);
    return () => {
      cancelReads();
      document.removeEventListener("visibilitychange", hide);
      window.removeEventListener("pagehide", clear);
    };
  }, []);

  useEffect(() => {
    const image = pictures.before ?? pictures.after;
    if (image) setRect({ x: 0, y: 0, width: Math.min(DIFF_SIDE_LIMIT, image.width),
      height: Math.min(DIFF_SIDE_LIMIT, image.height) });
  }, [pictures.before, pictures.after]);

  async function select(side: Side, file: File | undefined) {
    pending.current[side]?.abort();
    delete pending.current[side];
    setPictures(previous => ({ ...previous, [side]: undefined }));
    setProblems(previous => ({ ...previous, [side]: undefined }));
    setLoading(previous => ({ ...previous, [side]: false }));
    setResult(null); setLayer(null); setShowWipe(false);
    if (!file || document.visibilityState !== "visible") return;
    const job = new AbortController();
    pending.current[side] = job;
    setLoading(previous => ({ ...previous, [side]: true }));
    try {
      const image = await readLocalOcrImage(file, job.signal);
      if (pending.current[side] === job && !job.signal.aborted && document.visibilityState === "visible")
        setPictures(previous => ({ ...previous, [side]: image }));
    } catch (error) {
      if (pending.current[side] === job && !job.signal.aborted)
        setProblems(previous => ({ ...previous, [side]: error instanceof Error ? error.message : "Görsel açılamadı." }));
    } finally {
      if (pending.current[side] === job) {
        delete pending.current[side];
        setLoading(previous => ({ ...previous, [side]: false }));
      }
    }
  }

  const before = pictures.before, after = pictures.after;
  const aligned = before && after && before.width === after.width && before.height === after.height;
  const valid = aligned && validateDiffRegion(before.width, before.height, rect)
    && Number.isInteger(threshold) && threshold >= 1 && threshold <= 255;
  const coordinates = [["x", "Soldan başlangıç (X)"], ["y", "Üstten başlangıç (Y)"],
    ["width", "Bölge genişliği"], ["height", "Bölge yüksekliği"]] as const;

  return <section className="astral-card" aria-label="Yerel görsel karşılaştırma">
    <h3>Görsel farkını incele</h3>
    <button className="astral-pill" type="button" aria-expanded={open} onClick={() => {
      if (open) clear();
      setOpen(!open);
    }}>{open ? "Karşılaştırmayı kapat" : "Yerel karşılaştırmayı aç"}</button>
    {open && <>
      <p>İki aynı boyutlu, hizalı PNG veya JPEG seç. İkisinde de aynı piksel bölgesi karşılaştırılır.
        Görseller cihazda kalır. Görsel sıkıştırması veya hizalama farkı da değişim olarak sayılır.</p>
      <div className="grid gap-2 sm:grid-cols-2">
        {(["before", "after"] as const).map(side => <div key={side}>
          <label className="grid gap-1">{labels[side]}
            <input ref={node => { inputs.current[side] = node; }} type="file" accept="image/png,image/jpeg"
              onChange={event => { void select(side, event.currentTarget.files?.[0]); }} />
          </label>
          {loading[side] && <p role="status">Yerelde açılıyor…</p>}
          {pictures[side] && <>
            <p>{pictures[side].width} × {pictures[side].height} piksel</p>
            <SourceOverview image={pictures[side]} rect={rect} label={labels[side]} />
          </>}
          {problems[side] && <p role="alert">{problems[side]}</p>}
        </div>)}
      </div>
      {before && after && !aligned && <p role="alert">Görseller eş boyutlu değil. Yeniden boyutlandırma yapılmadı.</p>}
      {aligned && <>
        <div className="grid gap-2 sm:grid-cols-2">
          {coordinates.map(([key, label]) => <label key={key} className="grid gap-1">{label}
            <input type="number" step={1} min={key === "x" || key === "y" ? 0 : 1}
              max={key === "x" ? before.width - 1 : key === "y" ? before.height - 1 : DIFF_SIDE_LIMIT}
              value={Number.isNaN(rect[key]) ? "" : rect[key]}
              onChange={event => {
                const value = event.currentTarget.valueAsNumber;
                setResult(null); setLayer(null); setShowWipe(false); setRect(current => ({ ...current, [key]: value }));
              }} />
          </label>)}
          <label className="grid gap-1">Piksel fark eşiği (1–255)
            <input type="number" min={1} max={255} step={1} value={Number.isNaN(threshold) ? "" : threshold}
              onChange={event => { setResult(null); setLayer(null); setShowWipe(false); setThreshold(event.currentTarget.valueAsNumber); }} />
          </label>
        </div>
        <p>Bir piksel, en az bir RGB kanalı eşik kadar değiştiyse kırmızı işaretlenir.</p>
        <button type="button" className="astral-pill" disabled={!valid} onClick={() => {
          if (valid && document.visibilityState === "visible" && !Object.keys(pending.current).length)
          { setLayer(null); setShowWipe(false); setResult(compareAlignedPixels(before, after, rect, threshold)); }
        }}>Bu bölgeyi karşılaştır</button>
        {!valid && <p role="alert">Bölge görsellere sığmalı; kenar başına en fazla {DIFF_SIDE_LIMIT} piksel.</p>}
      </>}
      <button className="astral-pill ml-2" type="button" onClick={clear}>Görselleri ve farkı temizle</button>
      {result && <div role="group" aria-label="Görsel fark sonucu" className="space-y-2">
        <p role="status">{number.format(result.count)} / {number.format(result.total)} piksel farklı
          {" "}(yüzde {number.format(result.count / result.total * 100)}).
          {" "}En büyük kanal farkı: {result.peak} / 255. Ortalama: {number.format(result.mean)} / 255.</p>
        {result.bounds && <p>İşaretli alanın sınırı: X {result.bounds.x}, Y {result.bounds.y},
          {" "}{result.bounds.width} × {result.bounds.height} piksel.</p>}
        {result.bounds && (result.bounds.width < rect.width || result.bounds.height < rect.height) &&
          <button type="button" className="astral-pill" onClick={event => {
            const region = result.bounds;
            if (!event.nativeEvent.isTrusted || document.visibilityState !== "visible"
              || !valid || !region || Object.keys(pending.current).length) return;
            setRect(region);
            setLayer(null);
            setShowWipe(false);
            setResult(compareAlignedPixels(before, after, region, threshold));
          }}>Farklı alanı tek başına karşılaştır</button>}
        <button type="button" className="astral-pill" aria-expanded={showWipe}
          onClick={event => {
            if (event.nativeEvent.isTrusted && document.visibilityState === "visible")
              setShowWipe(value => !value);
          }}>{showWipe ? "Hizalı geçişi kapat" : "Hizalı geçişi aç"}</button>
        {showWipe && <VisualReviewWipe result={result} rect={rect} />}
        {result.count > 0 && <button className="astral-pill" type="button" onClick={event => {
          if (event.nativeEvent.isTrusted && document.visibilityState === "visible")
            setLayer(makeChangedPixelLayer(result));
        }}>Değişen pikselleri ayır</button>}
        <button className="astral-pill" type="button" onClick={event => {
          if (!event.nativeEvent.isTrusted || document.visibilityState !== "visible") return;
          const report = makeVisualReviewReport(result, rect, threshold);
          const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2) + "\n"], {
            type: "application/json",
          }));
          const link = document.createElement("a");
          link.href = url;
          link.download = "aura-gorsel-inceleme.json";
          try { link.click(); } finally { window.setTimeout(() => URL.revokeObjectURL(url), 1000); }
        }}>Yerel inceleme raporunu indir (JSON)</button>
        <p>Rapor, en çok değişen 64 piksel boyutlu alanları sıraya dizer; görselleri veya dosya adlarını içermez.</p>
        {layer && <PixelCanvas label="Yalnız değişen pikseller (saydam katman)" pixels={layer} width={rect.width} height={rect.height} alpha />}
        <div className="grid gap-2 md:grid-cols-3">
          <PixelCanvas label="Önceki bölge" pixels={result.beforeCrop} width={rect.width} height={rect.height} />
          <PixelCanvas label="Sonraki bölge" pixels={result.afterCrop} width={rect.width} height={rect.height} />
          <PixelCanvas label="Piksel fark haritası" pixels={result.heat} width={rect.width} height={rect.height} />
        </div>
      </div>}
    </>}
  </section>;
}
