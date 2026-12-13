import { useEffect, useId, useRef, useState } from "react";
import {
  AuraApiError, getMemoryReflectionProposals,
  type MemoryReflectionKind, type MemoryReflectionProposal,
} from "../api/client";

const descriptions = {
  possible_memory_link: {
    title: "Olası bağlantı",
    detail: "Bu iki kayıtta benzer kavramlar geçiyor.",
  },
  possible_repeated_lesson: {
    title: "Tekrarlanan örüntü",
    detail: "Ortak kavramlar bir örüntüye işaret ediyor. Buna güvenmeden önce iki kaynağı da inceleyin.",
  },
  possible_memory_contradiction: {
    title: "Olası çelişki",
    detail: "Kayıtlar farklı durumlar bildirmiş olabilir. Önce bağlamı ve tarihleri karşılaştırın.",
  },
} satisfies Record<MemoryReflectionKind, { title: string; detail: string }>;

type Filter = "all" | MemoryReflectionKind;
type State =
  | { kind: "hidden" | "loading" | "disabled" }
  | { kind: "error"; message: string }
  | { kind: "ready"; items: MemoryReflectionProposal[] };

function safeText(value: unknown, limit: number): string {
  return typeof value === "string" ? value.trim().slice(0, limit) : "";
}

function sourceIds(item: MemoryReflectionProposal): string[] {
  const values = item.kind === "possible_memory_link"
    ? [item.source_memory_id, item.target_memory_id]
    : (Array.isArray(item.evidence_memory_ids) ? item.evidence_memory_ids.slice(0, 2) : []);
  return Array.from(new Set(values.map(id => safeText(id, 128)).filter(Boolean)));
}

function validProposal(item: MemoryReflectionProposal): boolean {
  return item !== null
    && typeof item === "object"
    && typeof item.kind === "string"
    && Object.hasOwn(descriptions, item.kind)
    && /^[a-f0-9]{64}$/.test(safeText(item.proposal_id, 65))
    && item.review_required === true
    && item.execution_performed === false
    && sourceIds(item).length === 2;
}

export default function MemoryReflectionPanel() {
  const [state, setState] = useState<State>({ kind: "hidden" });
  const [filter, setFilter] = useState<Filter>("all");
  const [dismissed, setDismissed] = useState<string[]>([]);
  const feedbackRef = useRef<HTMLParagraphElement>(null);
  const contentId = useId();
  const activeRequest = useRef<AbortController | null>(null);

  useEffect(() => () => {
    activeRequest.current?.abort();
    activeRequest.current = null;
  }, []);

  function hide() {
    activeRequest.current?.abort();
    activeRequest.current = null;
    setFilter("all");
    setDismissed([]);
    setState({ kind: "hidden" });
  }

  async function load() {
    activeRequest.current?.abort();
    const controller = new AbortController();
    activeRequest.current = controller;
    setFilter("all");
    setState({ kind: "loading" });
    try {
      const result = await getMemoryReflectionProposals(controller.signal);
      if (activeRequest.current !== controller || controller.signal.aborted) return;
      if (result.mode === "disabled") {
        setDismissed([]);
        setState({ kind: "disabled" });
      } else if (result.mode === "reviewable_suggestions_only" && Array.isArray(result.items)) {
        const accepted = result.items.slice(0, 50).filter(validProposal);
        const unique = Array.from(new Map(accepted.map(item => [item.proposal_id, item])).values());
        const present = new Set(unique.map(item => item.proposal_id));
        setDismissed(previous => previous.filter(id => present.has(id)));
        setState({ kind: "ready", items: unique });
      } else {
        setState({ kind: "error", message: "Beklenmeyen öneri biçimi; kayıtlar gösterilmedi." });
      }
    } catch (error: unknown) {
      if (activeRequest.current !== controller || controller.signal.aborted) return;
      const forbidden = error instanceof AuraApiError && (error.status === 401 || error.status === 403);
      setState({ kind: "error", message: forbidden
        ? "Oturumun bu hafıza kapsamına erişimi yok."
        : "Hafıza önerileri alınamadı. Yerel AURA bağlantısını kontrol edin." });
    } finally {
      if (activeRequest.current === controller) activeRequest.current = null;
    }
  }

  const items = state.kind === "ready" ? state.items : [];
  const remaining = items.filter(item => !dismissed.includes(item.proposal_id));
  const visible = filter === "all" ? remaining : remaining.filter(item => item.kind === filter);
  const hiddenCount = items.length - remaining.length;
  const lastDismissed = dismissed.at(-1);

  function setAside(id: string) {
    setDismissed(previous => previous.includes(id) ? previous : [...previous, id]);
    feedbackRef.current?.focus();
  }

  function undoSetAside() {
    setDismissed(previous => previous.slice(0, -1));
    feedbackRef.current?.focus();
  }

  return (
    <section aria-label="Hafıza önerileri" aria-busy={state.kind === "loading"}
      className="space-y-3 rounded border border-cyan-900 p-3">
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="font-semibold text-cyan-200">Hafıza önerileri</h3>
          <p className="mt-1 text-slate-400">
            İnceleme bekleyen öneriler. Bunlar onaylı hafıza kayıtları değildir; buradan kaydedilmez veya paylaşılmaz. Kenara alma yalnızca bu incelemede geçerlidir ve gizleyince sıfırlanır.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" aria-controls={contentId} aria-expanded={state.kind !== "hidden"}
            className="rounded border border-cyan-800 px-3 py-2 text-cyan-200"
            onClick={state.kind === "hidden" ? () => void load() : hide}>
            {state.kind === "hidden" ? "Hafıza önerilerini göster"
              : state.kind === "loading" ? "Yüklemeyi iptal et" : "Önerileri gizle"}
          </button>
          {(state.kind === "ready" || state.kind === "disabled" || state.kind === "error") &&
            <button type="button" aria-controls={contentId}
              className="rounded border border-cyan-800 px-3 py-2 text-cyan-200" onClick={() => void load()}>
              Önerileri yenile
            </button>}
        </div>
      </header>
      <div id={contentId} hidden={state.kind === "hidden"} className="space-y-3">
        {state.kind === "loading" && <p role="status">Öneriler alınıyor…</p>}
        {state.kind === "disabled" && <p role="status">Boşta hafıza incelemesi bu kurulumda kapalı.</p>}
        {state.kind === "error" && <p role="alert" className="text-amber-300">{state.message}</p>}
        {state.kind === "ready" && items.length === 0 && <p role="status">Henüz incelemeye hazır öneri yok.</p>}
        {state.kind === "ready" && items.length > 0 && <>
          <label className="flex flex-wrap items-center gap-2 text-slate-200">
            Öneri türü
            <select value={filter} onChange={(event) => {
              const value = event.currentTarget.value;
              if (value === "all" || Object.hasOwn(descriptions, value)) setFilter(value as Filter);
            }} className="rounded border border-cyan-800 bg-slate-950 px-2 py-1">
              <option value="all">Tümü ({remaining.length})</option>
              {Object.entries(descriptions).map(([kind, description]) => (
                <option key={kind} value={kind}>
                  {description.title} ({remaining.filter(item => item.kind === kind).length})
                </option>
              ))}
            </select>
          </label>
          <p ref={feedbackRef} tabIndex={-1} role="status" className="text-slate-400">
            {visible.length ? `${visible.length} / ${remaining.length} öneri gösteriliyor.`
              : hiddenCount === items.length ? "Bu incelemedeki tüm öneriler kenara alındı." : "Bu türde öneri yok."}
            {hiddenCount > 0 && ` Kenara alınan: ${hiddenCount}.`}
          </p>
          {lastDismissed && <button type="button" className="rounded border border-cyan-800 px-3 py-2 text-cyan-200"
            onClick={undoSetAside}>Son kenara almayı geri al</button>}
          <ul className="space-y-2">
            {visible.map(item => {
              const description = descriptions[item.kind];
              const concepts = Array.isArray(item.shared_concepts)
                ? item.shared_concepts.slice(0, 8).map(text => safeText(text, 64)).filter(Boolean)
                : [];
              const score = item.confidence;
              return (
                <li key={item.proposal_id} className="rounded border border-cyan-950 p-3">
                  <h4 className="font-medium text-cyan-100">{description.title}</h4>
                  <p className="mt-1 text-slate-300">{description.detail}</p>
                  {typeof score === "number" && Number.isFinite(score) && score >= 0 && score <= 1 && (
                    <p className="mt-1 text-slate-400">
                      Benzerlik puanı: {Math.round(score * 100)} / 100 · Doğruluk ölçümü değil
                    </p>
                  )}
                  {concepts.length > 0 && (
                    <p className="mt-1 break-words text-slate-400">Ortak kavramlar: {concepts.join(", ")}</p>
                  )}
                  <details className="mt-2">
                    <summary className="cursor-pointer text-cyan-300">Kaynak kayıt kimlikleri</summary>
                    <ul className="mt-1">
                      {sourceIds(item).map(id => (
                        <li key={id}><code className="break-all text-slate-300">{id}</code></li>
                      ))}
                    </ul>
                  </details>
                  <button type="button" className="mt-2 rounded border border-cyan-800 px-3 py-2 text-cyan-200"
                    onClick={() => setAside(item.proposal_id)}>Bu incelemede kenara al</button>
                </li>
              );
            })}
          </ul>
        </>}
      </div>
    </section>
  );
}
