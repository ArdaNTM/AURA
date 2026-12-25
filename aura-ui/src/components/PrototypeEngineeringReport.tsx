import { useEffect, useRef, useState } from "react";
import { generatePrototypeReport, type ParametricPrototype, type PrototypeReportResult, type PrototypeSpringInputs } from "../api/client";

const fields = [
  ["mass_kg", "Kütle (kg)", 0.01, 50, "1"],
  ["stiffness_n_per_m", "Yay sabiti (N/m)", 0, 500, "4"],
  ["damping_n_s_per_m", "Sönüm (N·s/m)", 0, 75, "0.5"],
  ["displacement_mm", "İlk yer değiştirme (mm)", -100, 100, "20"],
] as const;
const display = (value: number) => value.toLocaleString("tr-TR", { maximumFractionDigits: 5 });

export default function PrototypeEngineeringReport({ current }: { current: ParametricPrototype }) {
  const [values, setValues] = useState<Record<string, string>>(Object.fromEntries(fields.map(([key, , , , initial]) => [key, initial])));
  const [report, setReport] = useState<PrototypeReportResult | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const jobRef = useRef<AbortController | null>(null);
  useEffect(() => () => { jobRef.current?.abort(); jobRef.current = null; }, []);

  async function run() {
    if (jobRef.current || document.visibilityState !== "visible") return;
    if (fields.some(([key, , min, max]) =>
      !values[key]?.trim() || !Number.isFinite(Number(values[key])) || Number(values[key]) < min || Number(values[key]) > max)) {
      setNotice("Simülasyon değerlerini belirtilen sınırlar içinde gir.");
      return;
    }
    const job = new AbortController();
    jobRef.current = job;
    setBusy(true);
    setReport(null);
    setNotice("");
    try {
      const inputs = Object.fromEntries(fields.map(([key]) => [key, Number(values[key])])) as unknown as PrototypeSpringInputs;
      const result = await generatePrototypeReport(current, inputs, AbortSignal.any([job.signal, AbortSignal.timeout(10_000)]));
      if (jobRef.current !== job) return;
      if (result.language_model_used !== false || result.physical_validation !== false
          || result.geometry.method !== "parametric_mesh" || result.simulation.origin !== "computed_numeric_no_model"
          || !Array.isArray(result.simulation.samples) || result.simulation.samples.length !== 11) throw new Error();
      setReport(result);
    } catch {
      if (jobRef.current === job) setNotice("Teknik rapor hesaplanamadı.");
    } finally {
      if (jobRef.current === job) { jobRef.current = null; setBusy(false); }
    }
  }

  return <details className="space-y-2" aria-label="Teknik model raporu">
    <summary>Teknik rapor ve sayısal simülasyon</summary>
    <p>Geometri raporuna bağımsız, bir boyutlu yay-kütle örneği ekler. Aşağıdaki fizik girdileri modelin renginden veya ölçüsünden çıkarılmaz.</p>
    {fields.map(([key, label, min, max]) => <label className="block" key={key}>{label}
      <input type="number" step="any" min={min} max={max} value={values[key]} disabled={busy}
        onChange={event => { setValues({ ...values, [key]: event.currentTarget.value }); setReport(null); }} />
    </label>)}
    <button type="button" disabled={busy} onClick={() => void run()}>{busy ? "Sayısal olarak hesaplanıyor…" : "Teknik raporu hesapla"}</button>
    {notice && <p role="status">{notice}</p>}
    {report && <div>
      <p>Geometri: {report.geometry.triangles} üçgen · analitik hacim {display(report.geometry.analytic_volume_mm3)} mm³
        · örgü hacmi {display(report.geometry.mesh_volume_mm3)} mm³.</p>
      <p>RK4 sayısal çözümü · {report.simulation.steps} adım. Dil modeli tahmini veya fiziksel ölçüm değildir.</p>
      <table className="w-full text-xs">
        <caption>Hesaplanan hareket örnekleri</caption>
        <thead><tr><th scope="col">s</th><th scope="col">x (mm)</th><th scope="col">v (m/s)</th><th scope="col">E (J)</th></tr></thead>
        <tbody>{report.simulation.samples.map(sample => <tr key={sample.time_seconds}>
          <td>{display(sample.time_seconds)}</td><td>{display(sample.displacement_m * 1000)}</td>
          <td>{display(sample.velocity_m_s)}</td><td>{display(sample.mechanical_energy_j)}</td>
        </tr>)}</tbody>
      </table>
      <small>Donanım, üretim güvenliği ve yakınsama doğrulanmadı.</small>
    </div>}
  </details>;
}
