import type { ReactNode } from "react";
import type { DirectiveGoal, EditableMeetingDraft, GoalField, MeetingGoal } from "../api/client";
import MeetingDraftEditor from "./MeetingDraftEditor";

export type ChatTurn = {
  id: string;
  role: "user" | "assistant" | "tool";
  content: string;
  source?: string;
  approvalId?: string | null;
  reviewAvailable?: boolean;
  meetingDraft?: string;
  editableMeeting?: EditableMeetingDraft;
  directiveGoals?: (DirectiveGoal & { source: string })[];
  meetingGoals?: (MeetingGoal & { source: string })[];
};

const FIELD_LABELS: Record<GoalField, string> = {
  date: "Tarih", time: "Saat", location: "Konum", quantity: "Miktar", recipient: "Alıcı",
};

function MarkdownContent({ text }: { text: string }): ReactNode {
  const fence = String.fromCharCode(96).repeat(3);
  const parts = text.split(fence);
  return parts.map((part, index) => {
    if (index % 2 === 1) {
      const code = part.replace(/^[^\n]*\n/, "");
      return <pre key={index} className="my-2 overflow-x-auto rounded border border-cyan-900/70 bg-[#02060b] p-3 text-xs text-cyan-200"><code>{code}</code></pre>;
    }
    return <p key={index} className="whitespace-pre-wrap break-words">{part}</p>;
  });
}

export default function ChatTranscript({ turns }: { turns: ChatTurn[] }) {
  return (
    <section aria-label="Asistan sohbet geçmişi" className="mt-8 w-full max-w-3xl rounded-xl border border-cyan-950/80 bg-slate-950/70 p-4">
      <h2 className="mb-3 text-[10px] font-bold tracking-widest text-cyan-400">AURA · SOHBET</h2>
      <div role="log" aria-live="polite" className="max-h-[42vh] min-h-36 space-y-4 overflow-y-auto pr-2">
        {turns.length === 0 && <p className="py-8 text-center text-xs text-slate-500">Merhaba! Bir mesaj yazabilir veya sesli konuşabilirsin.</p>}
        {turns.map((turn) => (
          <article key={turn.id} className={turn.role === "user"
            ? "ml-6 rounded-lg border border-cyan-900 bg-cyan-950/20 p-4"
            : "mr-6 rounded-lg border border-slate-800 bg-slate-900/40 p-4"}>
            <div className="mb-2 text-[10px] font-bold tracking-widest text-cyan-400">{turn.role === "user" ? "SEN" : "AURA"}</div>
            <div className="text-left text-[13px] leading-6 text-slate-200">
              <MarkdownContent text={turn.content || "Yanıt hazırlanıyor…"} />
            </div>
            {turn.directiveGoals && (
              <ol aria-label="Düzenlenebilir istek adımları" className="mt-3 space-y-3">
                {turn.directiveGoals.map((goal, index) => (
                  <li key={goal.id}>
                    <label className="block text-xs text-slate-300">
                      {index + 1}. {{ calculation: "Hesaplama", draft: "Taslak",
                        clarification: "Netleştirme", external: "Dış işlem (çalıştırılmadı)",
                        review: "İncelenecek ifade" }[goal.kind]}
                      {goal.constraints.length > 0 && (
                        <span className="ml-2 text-amber-300">{goal.constraints.map(scope => ({
                          prohibited: "Yapılmasın",
                          conditional: "Koşullu",
                          priority: "Sıra belirtildi",
                          withdrawn: "Geri çekildi",
                        }[scope])).join(" · ")}</span>
                      )}
                      <textarea rows={2} defaultValue={goal.source}
                        className="mt-1 block w-full resize-y rounded border border-cyan-900 bg-slate-950 p-2 text-slate-100" />
                    </label>
                    {goal.calculation && (
                      <p className="text-xs text-cyan-300">
                        Core sonucu: {goal.calculation.value}{goal.calculation.unit ? ` ${goal.calculation.unit}` : ""} · AURA Decimal
                      </p>
                    )}
                    {goal.kind === "calculation" && !goal.calculation && !goal.constraints.some(scope =>
                      scope === "prohibited" || scope === "conditional" || scope === "withdrawn"
                    ) && <p className="text-xs text-amber-300">Core bu hesabı doğrulamadı.</p>}
                    {goal.linked_calculation && (
                      <p className="text-xs text-cyan-300">
                        Taslağa bağlı süre: {goal.linked_calculation.value} {goal.linked_calculation.unit ?? ""}
                      </p>
                    )}
                    {goal.duration_unresolved && <p className="text-xs text-amber-300">Taslağa bağlanacak süre belirsiz.</p>}
                    {goal.kind === "draft" && goal.missing.includes("date") && (
                      <p className="text-xs text-amber-300">Yalnız bu taslak tarih bekliyor.</p>
                    )}
                    {goal.values.map(field => (
                      <p key={field.field} className="text-xs text-slate-400">{FIELD_LABELS[field.field]}: {field.value}</p>
                    ))}
                    {goal.missing.length > 0 && (
                      <p className="text-xs text-amber-300">Eksik: {goal.missing.map(field => FIELD_LABELS[field]).join(", ")}</p>
                    )}
                  </li>
                ))}
              </ol>
            )}
            {Boolean(turn.meetingGoals?.length) && (
              <details className="mt-2 text-xs text-slate-400">
                <summary>İstekteki adımlar</summary>
                <ol className="ml-4 mt-2 list-decimal space-y-1">
                  {turn.meetingGoals?.map(goal => (
                    <li key={goal.id}>
                      {goal.source} · {{ complete: "Tamamlandı", waiting: "Tarih bekleniyor",
                        blocked: "Tarihe bağlı" }[goal.status]}
                    </li>
                  ))}
                </ol>
              </details>
            )}
            {turn.editableMeeting && <MeetingDraftEditor initial={turn.editableMeeting} />}
            {!turn.editableMeeting && turn.meetingDraft !== undefined && (
              <label className="mt-3 block text-xs text-slate-300">
                Gönderilmemiş davet taslağı
                <textarea rows={7} defaultValue={turn.meetingDraft}
                  className="mt-1 block w-full resize-y rounded border border-cyan-900 bg-slate-950 p-2 text-slate-100" />
              </label>
            )}
            {turn.source && <div className="mt-2 break-words text-[10px] text-slate-500">Kaynak / araç: {turn.source}</div>}
            {turn.reviewAvailable && (
              <a href="http://localhost:8766/" target="_blank" rel="noopener noreferrer"
                 className="mt-3 inline-block rounded border border-amber-800/70 px-3 py-2 text-xs text-amber-200">
                TRUSTED OWNER İNCELEMESİNİ AÇ
              </a>
            )}
            {turn.approvalId && (
              <div className="mt-3 rounded border border-amber-800/70 p-3 text-xs text-amber-200">
                <p>Bekleyen bağımsız Owner onayı: <code>{turn.approvalId}</code></p>
                <button type="button" className="mt-2 rounded border border-amber-700 px-3 py-2"
                  onClick={() => window.open("http://localhost:8766", "_blank", "noopener,noreferrer")}>
                  Owner incelemesini aç
                </button>
              </div>
            )}
          </article>
        ))}
      </div>
    </section>
  );
}
