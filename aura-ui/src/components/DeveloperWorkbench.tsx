import { useEffect, useRef, useState } from "react";

type Report = {
  source_sha256: string;
  findings: { line: number; category: string }[];
  graph: { local_edges: [string, string][]; missing_local_modules: [string, string][]; cycles: string[][] };
  documentation: string;
  preview: { source: string } | null;
};
type Probe = { syntax: boolean; line: number | null; source_sha256: string };

const api = import.meta.env.VITE_API_BASE_URL ?? "";
const labels = new Map([
  ["mutable_default", "Değişebilir varsayılan değer"], ["unreachable_after_exit", "Ulaşılamayan satır"],
  ["bare_except", "Tür belirtilmeden yakalanan hata"], ["dynamic_code_call", "Dinamik kod çağrısı"],
]);

export default function DeveloperWorkbench() {
  const [module, setModule] = useState("app");
  const [source, setSource] = useState("");
  const [others, setOthers] = useState("");
  const [oldText, setOldText] = useState("");
  const [newText, setNewText] = useState("");
  const [baseline, setBaseline] = useState<Report | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [probe, setProbe] = useState<Probe | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const request = useRef<AbortController | null>(null);

  useEffect(() => () => request.current?.abort(), []);

  function invalidate(clearBaseline: boolean) {
    request.current?.abort();
    request.current = null;
    setBusy(false);
    setProbe(null);
    setNotice("");
    if (clearBaseline) {
      setBaseline(null);
      setReport(null);
    } else {
      setReport(baseline);
    }
  }

  async function submit(action: "inspect" | "change" | "verify") {
    if (busy) return;
    let body;
    try {
      if (action === "verify") {
        if (!report || !window.confirm("Yalıtılmış ortamda yalnız Python sözdizimi denetlensin mi? Kod çalıştırılmaz.")) return;
        body = { source: report.preview?.source ?? source, expected_sha256: report.source_sha256, confirmed: true };
      } else {
        const extra: unknown = others.trim() ? JSON.parse(others) : {};
        if (extra === null || typeof extra !== "object" || Array.isArray(extra) ||
            Object.values(extra).some(value => typeof value !== "string") ||
            Object.prototype.hasOwnProperty.call(extra, module)) throw new Error();
        body = { primary_module: module, sources: { ...extra, [module]: source },
          ...(action === "change" && baseline ? { change: {
            expected_sha256: baseline.source_sha256, old_text: oldText, new_text: newText,
          } } : {}) };
      }
    } catch {
      setNotice("Ek modülleri, modül adı ve kaynak metni içeren bir JSON nesnesi olarak gir.");
      return;
    }
    const controller = new AbortController();
    request.current?.abort();
    request.current = controller;
    setBusy(true);
    setNotice("");
    setProbe(null);
    const timeout = window.setTimeout(() => controller.abort(), 12000);
    try {
      const response = await fetch(`${api}/api/developer/workbench/${action === "verify" ? "verify" : "inspect"}`, {
        method: "POST", credentials: "same-origin", signal: controller.signal,
        headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      if (request.current !== controller) return;
      if (!response.ok) {
        setNotice(response.status === 403 ? "Bu işlem için mevcut yerel izin gerekli."
          : response.status === 503 ? "Yalıtılmış doğrulama ortamı hazır değil."
          : "İnceleme tamamlanamadı. Kaynağı ve değiştirilecek parçanın tek yerde geçtiğini kontrol et.");
        return;
      }
      const result = await response.json();
      if (request.current !== controller) return;
      if (action === "verify") setProbe(result as Probe);
      else {
        setReport(result as Report);
        if (action === "inspect") setBaseline(result as Report);
      }
    } catch {
      if (request.current === controller) setNotice("Yerel çalışma alanından doğrulanmış sonuç alınamadı.");
    } finally {
      clearTimeout(timeout);
      if (request.current === controller) {
        request.current = null;
        setBusy(false);
      }
    }
  }

  return <section aria-label="Python geliştirme çalışma alanı" className="space-y-3 rounded border border-cyan-900 p-4">
    <h3 className="font-semibold text-cyan-100">Python geliştirme çalışma alanı</h3>
    <p className="text-sm text-slate-400">Kaynağı incele, düzeltmeyi önizle ve belge taslağı al. Dosya, depo veya PR değiştirilmez.</p>
    <label className="block text-sm">Modül adı
      <input className="ml-2 bg-slate-900 p-1" value={module} maxLength={100}
        onChange={event => { setModule(event.target.value); invalidate(true); }} />
    </label>
    <label className="block text-sm">Python kaynak metni
      <textarea className="block w-full bg-slate-900 p-2 font-mono" rows={6} value={source} maxLength={40000}
        onChange={event => { setSource(event.target.value); invalidate(true); }} />
    </label>
    <details>
      <summary>Bağımlılık grafiği için ek kaynaklar</summary>
      <label className="block text-sm">Ek modüller (JSON nesnesi)
        <textarea className="block w-full bg-slate-900 p-2 font-mono" rows={3} value={others} maxLength={100000}
          onChange={event => { setOthers(event.target.value); invalidate(true); }} />
      </label>
    </details>
    <button className="astral-pill" type="button" disabled={busy || !module || !source}
      onClick={() => void submit("inspect")}>Kaynağı incele</button>
    {baseline && <fieldset className="space-y-2" disabled={busy}>
      <legend>İncelenen metinde düzeltme önizlemesi</legend>
      <label className="block text-sm">Değişecek tek parça
        <textarea className="block w-full bg-slate-900 p-2 font-mono" rows={2} value={oldText} maxLength={4096}
          onChange={event => { setOldText(event.target.value); invalidate(false); }} />
      </label>
      <label className="block text-sm">Yerine gelecek metin
        <textarea className="block w-full bg-slate-900 p-2 font-mono" rows={2} value={newText} maxLength={4096}
          onChange={event => { setNewText(event.target.value); invalidate(false); }} />
      </label>
      <button className="astral-pill" type="button" disabled={!oldText || oldText === newText}
        onClick={() => void submit("change")}>Düzeltmeyi önizle</button>
    </fieldset>}
    {report && <div className="space-y-2">
      <p role="status">{report.findings.length} statik gözlem · {report.graph.local_edges.length} yerel bağımlılık · {report.graph.cycles.length} döngü</p>
      {report.findings.length > 0 && <ul className="ml-4 list-disc">
        {report.findings.map((row, i) => <li key={i}>Satır {row.line}: {labels.get(row.category) ?? "İnceleme gerekli"}</li>)}
      </ul>}
      <details><summary>Bağımlılık ayrıntıları</summary>
        <pre className="whitespace-pre-wrap break-words">{report.graph.local_edges.map(([from, to]) => `${from} → ${to}`).join("\n") || "Verilen kaynaklarda yerel bağlantı yok."}</pre>
        {report.graph.missing_local_modules.length > 0 && <p>{report.graph.missing_local_modules.length} bağlantı verilen kaynaklarla çözümlenemedi.</p>}
      </details>
      <details><summary>Belge taslağı</summary><pre className="whitespace-pre-wrap break-words">{report.documentation}</pre></details>
      {report.preview && <details open><summary>Düzeltilmiş metin (uygulanmadı)</summary>
        <pre className="whitespace-pre-wrap break-words">{report.preview.source}</pre></details>}
      <button className="astral-pill" type="button" disabled={busy}
        onClick={() => void submit("verify")}>Yalıtılmış sözdizimi kontrolü</button>
    </div>}
    {probe && <p role="status">{probe.syntax ? "Sözdizimi kontrolü geçti; kod ve testler çalıştırılmadı."
      : `Sözdizimi hatası${probe.line ? `: satır ${probe.line}` : ""}. Kod çalıştırılmadı.`}</p>}
    {notice && <p role="alert" className="text-amber-300">{notice}</p>}
  </section>;
}
