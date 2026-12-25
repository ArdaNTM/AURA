import { useState } from "react";
import { getVoiceReadiness, type VoiceReadiness } from "./api/client";
import LocalTtsBenchmark from "./components/LocalTtsBenchmark";
import type { useFullDuplexAura } from "./voice/useFullDuplexAura";

type FullDuplexController = ReturnType<typeof useFullDuplexAura>;

export default function FullDuplexPanel({ voice, goal, replayActive = false }: { voice: FullDuplexController; goal: string; replayActive?: boolean }) {
  const [visionConsent, setVisionConsent] = useState(false);
  const [readiness, setReadiness] = useState<VoiceReadiness | null>(null);
  const [readinessBusy, setReadinessBusy] = useState(false);
  const [readinessError, setReadinessError] = useState(false);
  const [wakeConsent, setWakeConsent] = useState(false);
  async function checkReadiness() {
    setReadinessBusy(true);
    setReadinessError(false);
    setWakeConsent(false);
    try { setReadiness(await getVoiceReadiness()); }
    catch { setReadiness(null); setReadinessError(true); }
    finally { setReadinessBusy(false); }
  }


  async function readScreen() {
    if (!visionConsent) return;
    const approved = window.confirm(
      "AURA mevcut masaüstü ekranının görüntüsünü yerel görsel sağlayıcıya gönderecek. Ekranda hassas bilgi bulunabilir. Devam edilsin mi?",
    );
    if (!approved) return;
    setVisionConsent(false);
    await voice.describeScreen();
  }

  return (
    <section className="mx-auto mt-6 w-full max-w-5xl rounded border border-cyan-950/80 bg-slate-950/70 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="text-[9px] font-bold tracking-[.25em] text-cyan-500">FULL-DUPLEX / ALGILAMA</div>
          <div className="mt-1 text-xs text-cyan-100">
            {voice.active ? (voice.speaking ? "AURA KONUŞUYOR — ARAYA GİREBİLİRSİN" : "MİKROFON DİNLİYOR") : "OTURUM KAPALI"}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className={`text-[8px] tracking-wider ${voice.eventConnected ? "text-emerald-300" : "text-amber-300"}`}>
            SSE {voice.eventConnected ? "BAĞLI" : "BAĞLANIYOR"}
          </span>
          {voice.active ? (
            <>
              <button type="button" onClick={() => void voice.interrupt()} className="border border-amber-700 px-3 py-2 text-[9px] tracking-wider text-amber-200 hover:border-amber-300">
                SESİ KES
              </button>
              <button type="button" onClick={() => { setWakeConsent(false); void voice.stop(); }} className="border border-red-900 px-3 py-2 text-[9px] tracking-wider text-red-300 hover:border-red-500">
                OTURUMU KAPAT
              </button>
            </>
          ) : (
            <button type="button" disabled={!voice.eventConnected || replayActive || (readiness?.sherpa_onnx.enabled && !wakeConsent)}
              onClick={() => { const approved = wakeConsent; setWakeConsent(false); void voice.start(approved); }} className="border border-cyan-700 px-3 py-2 text-[9px] font-bold tracking-wider text-cyan-200 hover:border-cyan-300 disabled:opacity-30">
              MİKROFON + SESİ BAŞLAT
            </button>
          )}
        </div>
      </div>

      <div role="status" aria-live="polite" className="mt-3 border-l border-cyan-800 pl-3 text-[10px] leading-5 text-slate-400">
        {voice.message}
      </div>
      <section className="mt-3 rounded border border-cyan-950 p-3" aria-label="Yerel ses hazırlığı">
        <button type="button" className="astral-pill" disabled={readinessBusy}
          onClick={() => void checkReadiness()}>{readinessBusy ? "Kontrol ediliyor…" : "Yerel ses hazırlığını kontrol et"}</button>
        {readinessError && <p role="status">Core ses durumu alınamadı. Mikrofon açılmadı.</p>}
        {readiness && <div className="mt-2 text-xs text-slate-300">
          <p>Türkçe Piper: {readiness.tts_readiness.turkish_config_validated && readiness.tts_readiness.registered
            ? "Yerel yapılandırma doğrulandı; gerçek ses çıkışı ayrıca denenmeli."
            : "Bu kurulumda doğrulanmış Türkçe Piper görünmüyor."}</p>
          {readiness.tts_readiness.provider === "piper" && readiness.tts_readiness.turkish_config_validated
            && readiness.tts_readiness.registered && <LocalTtsBenchmark disabled={voice.active || replayActive} />}
          <p>Uyandırma: {!readiness.sherpa_onnx.enabled ? "Kapalı" : readiness.sherpa_onnx.available ? "Yerel modeller hazır; mikrofon ayrı onay ister." : "Yerel modeller veya lisans onayı eksik."}</p>
          {readiness.sherpa_onnx.available && !voice.active && <label className="mt-2 flex gap-2">
            <input type="checkbox" checked={wakeConsent} onChange={event => setWakeConsent(event.currentTarget.checked)} />
            Bu oturumda yerel uyandırma kelimesi için mikrofonu kullanmayı onaylıyorum.
          </label>}
        </div>}
        {!voice.active && <button type="button" className="astral-pill mt-2"
          disabled={!voice.eventConnected || replayActive}
          onClick={() => { setWakeConsent(false); void voice.start(true, true); }}>
          Hey AURA için mikrofonu aç (45 saniye)
        </button>}
        {voice.active && voice.wakeDetected && <p role="status">Uyandırma kelimesi algılandı. Komut gönderilmedi.</p>}
      </section>
      {voice.transcript && (
        <div className="mt-3 rounded border border-cyan-950 p-3">
          <div className="text-[8px] tracking-[.2em] text-slate-500">SON STT TRANSKRİPSİYONU</div>
          <p className="mt-1 whitespace-pre-wrap text-xs text-cyan-100">{voice.transcript}</p>
          <p className="mt-2 text-[8px] text-slate-500">Metin önce incelemeye gelir. Komut alanına ekleme ve gönderme ayrı adımlardır.</p>
        </div>
      )}

      <div className="mt-4 rounded border border-cyan-900/70 bg-black/20 p-3">
        <div className="text-[9px] font-bold tracking-[.2em] text-cyan-500">GOVERNED AUTONOMOUS RUN</div>
        <p className="mt-1 text-[10px] leading-5 text-slate-400">Bu düğme komutu yalnızca açık kullanıcı tıklamasıyla backend Governor'a gönderir. Çalıştırma devre dışıysa veya izin listesi yoksa backend isteği reddeder; UI hiçbir aracı doğrudan çağırmaz.</p>
        <button
          type="button"
          disabled={!goal.trim() || voice.busy || voice.autonomyState === "running" || voice.autonomyState === "starting"}
          onClick={() => {
            const approved = window.confirm("Bu direktifi AURA'nın yönetilen otonom döngüsünde çalıştırmak istiyor musunuz? Yürütme yalnızca Kernel Permission Engine ve MCP Gateway yetkileri dahilinde yapılır.");
            if (approved) void voice.runGovernedGoal(goal);
          }}
          className="mt-2 border border-amber-800 px-3 py-2 text-[9px] font-bold tracking-wider text-amber-200 disabled:opacity-30"
        >
          {voice.autonomyState === "running" || voice.autonomyState === "starting" ? "GOVERNOR ÇALIŞIYOR…" : "GOVERNOR İLE ÇALIŞTIR"}
        </button>
        {voice.goalStages.length > 0 && (
          <ol aria-label="Görev aşamaları" className="mt-2 space-y-1">
            {voice.goalStages.map((stage, index) => {
              const labels: Record<string, string> = {
                pending: "Önkoşulu bekliyor", ready: "Hazır", running: "Çalışıyor", paused: "Duraklatıldı",
                succeeded: "Tamamlandı", failed: "Başarısız", cancelled: "İptal edildi",
                timed_out: "Süresi doldu", blocked: "Engellendi",
              };
              const specialistLabels = new Map([
                ["coder", "Yazılım"], ["researcher", "Araştırma"],
                ["analyst", "Veri analizi"], ["generalist", "Genel"],
              ]);
              const role = stage.planned_specialist_role && specialistLabels.get(stage.planned_specialist_role);
              const canControl = voice.autonomyState === "running" &&
                ["pending", "ready", "paused"].includes(stage.state);
              return (
                <li key={stage.task_id} className="flex items-center justify-between gap-2 text-xs text-cyan-100">
                  <span>{index + 1}. aşama: {labels[stage.state] ?? "Durum belirsiz"}{role && ` · Planlanan uzmanlık: ${role}`}</span>
                  {canControl && <button type="button" disabled={voice.stageBusy}
                    aria-label={`${index + 1}. aşamayı ${stage.state === "paused" ? "sürdür" : "duraklat"}`}
                    onClick={() => void voice.setGoalStageHold(stage, stage.state !== "paused")}
                    className="border border-cyan-800 px-2 py-1 disabled:opacity-30">
                    {stage.state === "paused" ? "Sürdür" : "Duraklat"}
                  </button>}
                </li>
              );
            })}
          </ol>
        )}
        {voice.stageNotice && <p role="status" className="mt-2 text-xs text-cyan-100">{voice.stageNotice}</p>}
        {voice.autonomyResult && <p className="mt-2 whitespace-pre-wrap break-words text-[10px] leading-5 text-cyan-100">{voice.autonomyResult}</p>}
      </div>

      <div className="mt-4 grid gap-4 md:grid-cols-2">
        <div className="rounded border border-cyan-950/70 p-3">
          <div className="text-[9px] font-bold tracking-[.2em] text-cyan-600">KONTROLLÜ EKRAN ALGILAMA</div>
          <label className="mt-2 flex items-start gap-2 text-[10px] leading-5 text-slate-400">
            <input type="checkbox" checked={visionConsent} onChange={(event) => setVisionConsent(event.target.checked)} className="mt-1 accent-cyan-500" />
            Bu istekte masaüstü ekran görüntüsünün yerel görsel sağlayıcı tarafından analiz edilmesine izin veriyorum.
          </label>
          <button type="button" disabled={!visionConsent} onClick={() => void readScreen()} className="mt-2 border border-cyan-800 px-3 py-2 text-[9px] tracking-wider text-cyan-200 disabled:opacity-30">
            EKRANI OKU
          </button>
          {voice.vision && (
            <div className="mt-3 max-h-40 overflow-auto rounded bg-black/30 p-2">
              <div className="text-[8px] tracking-wider text-slate-500">GÖRSEL SAĞLAYICI ÇIKTISI · GÜVENİLMEYEN BAĞLAM</div>
              <p className="mt-1 whitespace-pre-wrap text-[10px] leading-5 text-cyan-100">{voice.vision.description}</p>
              <button type="button" disabled={!voice.active} onClick={() => void voice.speakNotice(voice.vision!.description.slice(0, 1500))} className="mt-2 text-[9px] text-cyan-500 hover:text-cyan-200 disabled:opacity-30">
                SONUCU SESLENDİR
              </button>
            </div>
          )}
        </div>
      </div>

      <div className="mt-4">
        <div className="text-[9px] font-bold tracking-[.2em] text-cyan-600">PROAKTİF BİLDİRİMLER</div>
        {voice.notices.length === 0 ? (
          <p className="mt-2 text-[10px] text-slate-600">Henüz yeni bildirim yok. Backend sessiz saat ve bütçe kurallarını uygular.</p>
        ) : (
          <ul className="mt-2 space-y-2">
            {voice.notices.map((notice) => (
              <li key={notice.id} className="flex flex-wrap items-start justify-between gap-3 rounded border border-cyan-950/70 bg-black/20 p-3">
                <div className="min-w-0 flex-1">
                  <p className="whitespace-pre-wrap text-xs text-cyan-100">{notice.message}</p>
                  <time className="mt-1 block text-[8px] text-slate-600" dateTime={notice.timestamp}>{new Date(notice.timestamp).toLocaleString()}</time>
                </div>
                <button type="button" disabled={!voice.active} onClick={() => void voice.speakNotice(notice.message)} className="text-[9px] tracking-wider text-cyan-500 hover:text-cyan-200 disabled:opacity-30">
                  SESLENDİR
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
