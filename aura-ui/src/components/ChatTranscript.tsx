import type { ReactNode } from "react";
import type { ChatDocumentResult } from "../documents/chatDocumentAnalysis";
import type { ChatEvidence, DirectiveGoal, EditableMeetingDraft, EditableResearchReport, MeetingGoal, ResearchComparison, ResearchSource, UnsentCorrespondence } from "../api/client";
import MeetingDraftEditor from "./MeetingDraftEditor";
import ChatResearchExport from "./ChatResearchExport";
import ChatDocumentExport from "./ChatDocumentExport";
import ChatGoalCards, { ChatCalculationPanel } from "./ChatGoalCards";

export type ChatTurn = {
  id: string;
  role: "user" | "assistant" | "tool";
  content: string;
  source?: string;
  localDocument?: ChatDocumentResult;
  localOnly?: boolean;
  evidence?: ChatEvidence;
  researchSources?: ResearchSource[];
  researchComparison?: ResearchComparison;
  editableResearchReport?: EditableResearchReport;
  approvalId?: string | null;
  reviewAvailable?: boolean;
  meetingDraft?: string;
  correspondence?: UnsentCorrespondence;
  meetingMinutes?: string;
  activeGoalId?: string;
  editableMeeting?: EditableMeetingDraft;
  directiveGoals?: (DirectiveGoal & { source: string })[];
  meetingGoals?: (MeetingGoal & { source: string })[];
};

function safeReferenceUrl(value: string): string | undefined {
  try {
    const url = new URL(value);
    if (!["https:", "http:"].includes(url.protocol) || url.username || url.password) return;
    if (url.port || !url.hostname.includes(".") || /(?:^|\.)(?:localhost|local|internal)$/i.test(url.hostname)) return;
    return url.href;
  } catch {
    return;
  }
}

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

export default function ChatTranscript({ turns, focusComposer }: { turns: ChatTurn[]; focusComposer?: () => void }) {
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
            {turn.meetingMinutes && <ChatCalculationPanel value={turn.meetingMinutes} unit="dakika" />}
            {turn.directiveGoals && <ChatGoalCards goals={turn.directiveGoals}
              activeGoalId={turn.activeGoalId} focusComposer={focusComposer} />}
            {Boolean(turn.meetingGoals?.length) && (
              <details className="mt-2 text-xs text-slate-400">
                <summary>İstekteki adımlar</summary>
                <ol className="ml-4 mt-2 list-decimal space-y-1">
                  {turn.meetingGoals?.map(goal => (
                    <li key={goal.id}>
                      {goal.source} · {{ complete: "Tamamlandı", waiting: "Tarih bekleniyor",
                        blocked: "Tarihe bağlı", failed: "Taslak oluşturulamadı" }[goal.status]}
                    </li>
                  ))}
                </ol>
              </details>
            )}
            {turn.correspondence && (
              <fieldset className="mt-3 space-y-3 rounded border border-cyan-900 p-3 text-xs">
                <legend>{turn.correspondence.channel === "email" ? "Gönderilmemiş e-posta" : "Gönderilmemiş mesaj"}</legend>
                {turn.correspondence.subject !== null && <label className="block">
                  Konu
                  <input defaultValue={turn.correspondence.subject} maxLength={160}
                    className="mt-1 block w-full rounded border border-cyan-900 bg-slate-950 p-2" />
                </label>}
                <label className="block">
                  Taslak metni
                  <textarea rows={6} defaultValue={turn.correspondence.body} maxLength={2000}
                    className="mt-1 block w-full resize-y rounded border border-cyan-900 bg-slate-950 p-2" />
                </label>
              </fieldset>
            )}
            {turn.editableMeeting && <MeetingDraftEditor initial={turn.editableMeeting} />}
            {!turn.editableMeeting && turn.meetingDraft !== undefined && (
              <label className="mt-3 block text-xs text-slate-300">
                Gönderilmemiş davet taslağı
                <textarea rows={7} defaultValue={turn.meetingDraft}
                  className="mt-1 block w-full resize-y rounded border border-cyan-900 bg-slate-950 p-2 text-slate-100" />
              </label>
            )}
            {turn.localDocument && (
              <section aria-label="Yerel belge kaynakları" className="mt-2 text-xs">
                <p>{turn.localDocument.name} · Cihazda işlendi</p>
                {turn.localDocument.limited && <p>Sonuçlar okunan bölüm ve en fazla beş alıntıyla sınırlı.</p>}
                <ol className="mt-1 list-decimal space-y-2 pl-4">
                  {turn.localDocument.findings.map((item, index) => (
                    <li key={item.citation + index}><strong>{item.citation}</strong>
                      <blockquote className="whitespace-pre-wrap break-words">{item.excerpt}</blockquote>
                    </li>
                  ))}
                </ol>
                {turn.localDocument.findings.length > 0 && <ChatDocumentExport documentResult={turn.localDocument} />}
              </section>
            )}
            {turn.researchSources && turn.researchSources.length > 0
              ? <ChatResearchExport sources={turn.researchSources}
                  initialText={turn.editableResearchReport?.text ?? turn.content} />
              : turn.editableResearchReport && (
                <label className="mt-3 block text-xs text-slate-300">
                  Düzenlenebilir araştırma raporu
                  <textarea rows={12} defaultValue={turn.editableResearchReport.text}
                    className="mt-1 block w-full resize-y rounded border border-cyan-900 bg-slate-950 p-2 text-slate-100" />
                </label>
              )}
            {turn.researchSources && (
              <details open className="mt-3 rounded border border-cyan-900 p-2 text-xs">
                <summary>Web araştırması kaynakları</summary>
                <p>Arama motoru alıntıları. Sayfalar ayrıca doğrulanmadı.</p>
                <ol className="mt-2 list-decimal space-y-2 pl-4">
                  {turn.researchSources.map(source => {
                    const url = safeReferenceUrl(source.url);
                    return <li key={source.source_ref}>
                      {url ? <a href={url} target="_blank" rel="noopener noreferrer"
                        className="text-cyan-300">{source.title || source.host}</a> : <strong>{source.title || source.host}</strong>}
                      <small className="ml-1">{source.host} · {source.published_on
                        ? `Bildirilen yayın tarihi: ${source.published_on}` : "Yayın tarihi bilinmiyor"}</small>
                      {source.excerpt && <p>{source.excerpt}</p>}
                    </li>;
                  })}
                </ol>
              </details>
            )}
            {turn.researchComparison && turn.researchComparison.source_count > 1 && (
              <details className="mt-2 rounded border border-amber-900 p-2 text-xs">
                <summary>Kaynak karşılaştırması</summary>
                {turn.researchComparison.differences.length === 0
                  ? <p>Alıntılar karşılaştırılabilir bir fark göstermiyor. Bu, kaynakların uzlaştığını kanıtlamaz.</p>
                  : <><p>Aynı kapsam için farklı değerler bildirildi. Hangisinin doğru olduğu doğrulanmadı.</p>
                    <ul>{turn.researchComparison.differences.map((difference, index) => (
                      <li key={index}><strong>{difference.subject} · {difference.metric} · {difference.scope}</strong>
                        <ul>{difference.reports.map(report => (
                          <li key={report.source_ref + report.value}>{report.host}: {report.value} {difference.unit}
                            {report.published_on && ` · ${report.published_on}`}</li>
                        ))}</ul>
                      </li>
                    ))}</ul></>}
              </details>
            )}
            {turn.evidence && (
              <details className="mt-2 text-xs text-slate-400">
                <summary>Yanıtın dayanakları</summary>
                <p>Kullanıcı mesajı: kendi beyanın.</p>
                {turn.evidence.research && <p>Araştırma: doğrulanmamış kaynak içeriği.</p>}
                {turn.evidence.task && <p>Görev kaydı: {{
                  pending: "bekliyor", running: "çalışıyor", succeeded: "tamamlandı",
                  failed: "başarısız", cancelled: "iptal edildi", unknown: "doğrulanamadı",
                }[turn.evidence.task]}. Dış teslimat doğrulanmadı.</p>}
                <p>{turn.evidence.reply === "model_inference" ? "Yanıt: model çıkarımı." : "Yanıt: Core’un görev kaydı kontrolü."}</p>
              </details>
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
