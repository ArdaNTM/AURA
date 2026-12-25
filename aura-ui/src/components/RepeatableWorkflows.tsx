import { useEffect, useRef, useState } from "react";

type Skill = "decimal" | "text-draft";
type Step = { key: string; label: string; skill: Skill; input_key: string; depends_on: string[] };
type Recipe = { recipe_id: string; title: string; steps: Step[] };
type StepDraft = Omit<Step, "depends_on"> & { deps: string };
type Run = {
  state: string;
  steps: { step_id: string; status: string; text?: string; result?: { value: string; unit?: string } }[];
};
const api = import.meta.env.VITE_API_BASE_URL ?? "";
const root = "/api/workflows/local/recipes";
const blankStep = (n: number): StepDraft => ({ key: `adim-${n}`, label: "", skill: "decimal", input_key: `girdi-${n}`, deps: "" });

export default function RepeatableWorkflows() {
  const count = useRef(2);
  const [title, setTitle] = useState("");
  const [steps, setSteps] = useState<StepDraft[]>([blankStep(1)]);
  const [recipes, setRecipes] = useState<Recipe[]>([]);
  const [selected, setSelected] = useState("");
  const [inputs, setInputs] = useState<Record<string, string>>({});
  const [run, setRun] = useState<Run | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const pending = useRef<AbortController | null>(null);

  useEffect(() => () => pending.current?.abort(), []);
  const recipe = recipes.find(item => item.recipe_id === selected);
  const fields = recipe ? [...new Set(recipe.steps.map(step => step.input_key))] : [];
  function select(id: string) {
    setSelected(id);
    setInputs({});
    setRun(null);
    setNotice("");
  }

  async function update(action: "list" | "create" | "run" | "delete") {
    if (busy) return;
    if ((action === "delete" || action === "run") && !recipe) return;
    if (action === "run" && !window.confirm("Bu tarifi yalnız yerel hesap ve gönderilmeyen taslaklarla çalıştır?")) return;
    if (action === "delete" && !window.confirm("Bu kayıtlı tarifi sil?")) return;
    const controller = new AbortController();
    pending.current = controller;
    setBusy(true);
    setNotice("");
    if (action === "run") setRun(null);
    try {
      const body = action === "create" ? {
        title, steps: steps.map(({ deps, ...rest }) => ({
          ...rest, depends_on: deps.split(",").map(value => value.trim()).filter(Boolean),
        })),
      } : action === "run" ? { confirmed: true, inputs: Object.fromEntries(fields.map(key => [key, inputs[key] ?? ""])) } : null;
      const path = action === "run" ? `${root}/${encodeURIComponent(selected)}/run`
        : action === "delete" ? `${root}/${encodeURIComponent(selected)}` : root;
      const response = await fetch(`${api}${path}`, {
        method: action === "list" ? "GET" : action === "delete" ? "DELETE" : "POST",
        credentials: "same-origin", signal: controller.signal,
        ...(body ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {}),
      });
      if (!response.ok) {
        setNotice(response.status === 503 ? "Yerel iş akışı deposu hazır değil."
          : response.status === 422 ? "Adım adlarını, önkoşulları ve girdileri kontrol et." : "İşlem tamamlanamadı.");
        return;
      }
      if (action === "delete") {
        setRecipes(previous => previous.filter(item => item.recipe_id !== selected));
        select("");
        return;
      }
      const result = await response.json();
      if (action === "list") {
        setRecipes(result.recipes as Recipe[]);
        setLoaded(true);
      } else if (action === "create") {
        setRecipes(previous => [result as Recipe, ...previous].slice(0, 50));
        setLoaded(true);
        select((result as Recipe).recipe_id);
      } else setRun(result as Run);
    } catch {
      if (!controller.signal.aborted) setNotice("Yerel iş akışına bağlanılamadı.");
    } finally {
      if (pending.current === controller) {
        pending.current = null;
        setBusy(false);
      }
    }
  }

  function edit(index: number, patch: Partial<StepDraft>) {
    setSteps(rows => rows.map((step, i) => i === index ? { ...step, ...patch } : step));
  }

  return <section aria-label="Tekrarlanabilir iş akışları" className="space-y-3 rounded border border-cyan-900 p-4">
    <h3 className="font-semibold text-cyan-100">Tekrarlanabilir iş akışları</h3>
    <p className="text-sm text-slate-400">Hesap ve gönderilmeyen taslak adımlarını kaydet. Çalıştırma girdileri kaydedilmez; araç izinleri değişmez.</p>
    <button className="astral-pill" type="button" disabled={busy} onClick={() => void update("list")}>Kayıtlı tarifleri getir</button>
    <details><summary>Yeni tarif</summary>
      <fieldset className="space-y-2" disabled={busy}>
        <label className="block text-sm">Tarif adı <input className="bg-slate-900 p-1" maxLength={100}
          value={title} onChange={event => setTitle(event.target.value)} /></label>
        {steps.map((step, index) => <fieldset className="space-y-1 border border-slate-800 p-2" key={index}>
          <legend>Adım {index + 1}</legend>
          <label className="block text-sm">Adım adı <input className="bg-slate-900 p-1" maxLength={120}
            value={step.label} onChange={event => edit(index, { label: event.target.value })} /></label>
          <label className="block text-sm">Adım kimliği <input className="bg-slate-900 p-1" maxLength={41}
            value={step.key} onChange={event => edit(index, { key: event.target.value })} /></label>
          <label className="block text-sm">Beceri <select className="bg-slate-900 p-1"
            value={step.skill} onChange={event => edit(index, { skill: event.target.value as Skill })}>
            <option value="decimal">Yerel hesap</option><option value="text-draft">Gönderilmeyen metin</option>
          </select></label>
          <label className="block text-sm">Girdi adı <input className="bg-slate-900 p-1" maxLength={41}
            value={step.input_key} onChange={event => edit(index, { input_key: event.target.value })} /></label>
          <label className="block text-sm">Önkoşul adım kimlikleri (virgülle)
            <input className="bg-slate-900 p-1" maxLength={335} value={step.deps}
              onChange={event => edit(index, { deps: event.target.value })} /></label>
          {steps.length > 1 && <button className="astral-pill" type="button"
            onClick={() => setSteps(rows => rows.filter((_, i) => i !== index))}>Adımı çıkar</button>}
        </fieldset>)}
        <button className="astral-pill" type="button" disabled={steps.length >= 8}
          onClick={() => setSteps(rows => [...rows, blankStep(count.current++)])}>Adım ekle</button>
        <button className="astral-pill ml-2" type="button" disabled={!title.trim() || steps.some(step => !step.label.trim())}
          onClick={() => void update("create")}>Tarifi kaydet</button>
      </fieldset>
    </details>
    {loaded && recipes.length === 0 && <p>Kayıtlı tarif yok.</p>}
    {recipes.length > 0 && <label className="block text-sm">Tarif
      <select className="ml-2 bg-slate-900 p-1" value={selected} disabled={busy}
        onChange={event => select(event.target.value)}>
        <option value="">Tarif seç</option>
        {recipes.map(item => <option key={item.recipe_id} value={item.recipe_id}>{item.title}</option>)}
      </select>
    </label>}
    {recipe && <fieldset className="space-y-2" disabled={busy}>
      <legend>{recipe.title}</legend>
      {fields.map(key => <label key={key} className="block text-sm">{key}
        <textarea className="block w-full bg-slate-900 p-2" rows={2} maxLength={2000} value={inputs[key] ?? ""}
          onChange={event => { setInputs({ ...inputs, [key]: event.target.value }); setRun(null); }} />
      </label>)}
      <button className="astral-pill" type="button" disabled={fields.some(key => !inputs[key]?.trim())}
        onClick={() => void update("run")}>Yerelde çalıştır</button>
      <button className="astral-pill ml-2" type="button" onClick={() => void update("delete")}>Tarifi sil</button>
    </fieldset>}
    {run && <div role="status" className="space-y-1">
      <p>{run.state === "succeeded" ? "Yerel tarif tamamlandı." : "Bazı adımlar tamamlanmadı."}</p>
      {run.steps.map(step => <p key={step.step_id} className="whitespace-pre-wrap break-words">
        {recipe?.steps.find(item => item.key === step.step_id)?.label ?? step.step_id}:{" "}
        {step.result ? [step.result.value, step.result.unit].filter(Boolean).join(" ")
          : step.text ?? (step.status === "blocked" ? "Önkoşul başarısız." : "Girdi işlenemedi.")}
      </p>)}
    </div>}
    {notice && <p role="alert" className="text-amber-300">{notice}</p>}
  </section>;
}
