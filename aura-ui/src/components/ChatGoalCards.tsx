import type { DirectiveGoal, GoalField } from "../api/client";

const FIELD_LABELS: Record<GoalField, string> = {
  date: "Tarih", time: "Saat", location: "Konum", quantity: "Miktar", recipient: "Alıcı",
};

export function ChatCalculationPanel({ value, unit }: { value: string; unit: string | null }) {
  return (
    <section aria-label="Doğrulanmış hesap" className="flex items-center justify-between gap-2 rounded border border-cyan-900 bg-cyan-950/25 p-2 text-xs">
      <span>AURA Decimal</span>
      <output className="font-semibold text-cyan-200">{value}{unit ? ` ${unit}` : ""}</output>
    </section>
  );
}

export default function ChatGoalCards({ goals, activeGoalId, focusComposer }: {
  goals: (DirectiveGoal & { source: string })[];
  activeGoalId?: string;
  focusComposer?: () => void;
}) {
  return (
              <ol aria-label="Düzenlenebilir istek adımları" className="mt-3 grid gap-2">
                {goals.map((goal, index) => (
                  <li key={goal.id} className="space-y-2 rounded-lg border border-cyan-900/70 bg-slate-950/60 p-3">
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
                    {goal.calculation && <>
                      <ChatCalculationPanel value={goal.calculation.value} unit={goal.calculation.unit} />
                      {goal.calculation.details.length > 0 && <ul className="space-y-1 text-xs text-slate-400">
                        {goal.calculation.details.map(detail => <li key={detail}>{detail}</li>)}
                      </ul>}
                    </>}
                    {goal.kind === "calculation" && !goal.calculation && !goal.constraints.some(scope =>
                      scope === "prohibited" || scope === "conditional" || scope === "withdrawn"
                    ) && <p className="text-xs text-amber-300">Hesap tamamlanmadı: Core bu sonucu doğrulamadı.</p>}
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
                    {activeGoalId === goal.id && (
                      <button type="button" className="text-xs text-cyan-300" onClick={focusComposer}>
                        Eksik bilgiyi sohbette yanıtla
                      </button>
                    )}
                    {goal.missing.length > 0 && (
                      <p className="text-xs text-amber-300">Eksik: {goal.missing.map(field => FIELD_LABELS[field]).join(", ")}</p>
                    )}
                  </li>
                ))}
              </ol>
            );
}
