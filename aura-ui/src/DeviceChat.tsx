import { filterDeviceTasks, orderDeviceTasks, type TaskOrder, turkishAccountSearchText as clipSearchText, type TaskView } from "./deviceTaskFilter";
import { useEffect, useRef, useState, type FormEvent, type PointerEvent } from "react";
import { DeviceTaskStatusGroup, type TaskStatusPayload } from "./DeviceTaskStatusGroup";
import { DeviceSavedClipEditor } from "./DeviceSavedClipEditor";
import { deviceReplyCanBeSpoken, useDeviceReplyAudio } from "./voice/useDeviceReplyAudio";
import { DeviceTranscriptRetry } from "./voice/DeviceTranscriptRetry";
import { useDeviceFileTranscription } from "./voice/useDeviceFileTranscription";
import { selectedVoiceTaskPlan, selectedVoiceTaskTitle, validVoiceTaskTitle, voicePlanTitles } from "./voice/voiceTaskTitle";
import DeviceVision from "./DeviceVision";
import type { VisualNoteSave } from "./vision/visualNote";
import DeviceDataExport from "./DeviceDataExport";

type VoiceContext = {message: string; answer: string};
type DirectVoiceTurn = { sending: boolean; input?: string; reviewed?: true };
type Turn = { interrupted?: boolean; voice?: boolean; message: string; answer: string; complete?: boolean; truncated?: boolean; usedClip?: boolean };
type Snippet = { id: string; message: string; answer: string };
const emptyDraft = { text: "", accountDerived: false };
const clipBound = (clips: Snippet[]) => {
  const values = clips.map(({ message, answer }) => ({ message, answer }));
  return clips.length <= 3 && new TextEncoder()
    .encode(JSON.stringify(values.length === 1 ? values[0] : values)).byteLength <= 8192;
};
function supportedHttpsHost() {
  if (location.protocol !== "https:") return false;
  if (location.hostname === "127.0.0.1") return true;
  const octets = location.hostname.split(".");
  if (octets.length !== 4 || octets.some(value => !/^(?:0|[1-9][0-9]{0,2})$/.test(value) || +value > 255)) {
    return false;
  }
  const [a, b] = octets.map(Number);
  const privateAddress = a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168);
  return privateAddress &&
    document.querySelector('meta[name="aura-device-origin"]')?.getAttribute("content") === location.origin;
}

const keyPattern = /^aura-web-[A-Za-z0-9_-]{43}$/;

type PersonalTask = { id: string; title: string; completed: boolean };

function PersonalTasks({ getKey, available, onInvalidKey, onAsk, allowAsk, voiceDraft, onVoiceDraft, voicePlan, onVoicePlan }: {
  getKey: () => string; available: boolean; onInvalidKey: () => void;
  onAsk: (title: string) => void; allowAsk: boolean;
  voiceDraft: string | null; onVoiceDraft: (title: string | null) => void;
  voicePlan: string | null; onVoicePlan: (text: string | null) => void;
}) {
  const [tasks, setTasks] = useState<PersonalTask[] | null>(null);
  const [taskSnapshot, setTaskSnapshot] = useState(0);
  const [taskQuery, setTaskQuery] = useState("");
  const [taskView, setTaskView] = useState<TaskView>("all");
  const [taskOrder, setTaskOrder] = useState<TaskOrder>("original");
  const visibleTasks = tasks === null ? [] : orderDeviceTasks(filterDeviceTasks(tasks, taskQuery, taskView), taskOrder);

  const [title, setTitle] = useState("");
  const [listText, setListText] = useState("");
  const [voicePlanUncertain, setVoicePlanUncertain] = useState(false);
  const [reviewedVoicePlan, setReviewedVoicePlan] = useState<string[] | null>(null);
  const [reviewedList, setReviewedList] = useState<string[] | null>(null);
  const [edit, setEdit] = useState<{ id: string; previousTitle: string; title: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const active = useRef<AbortController | null>(null);
  const voiceInput = useRef<HTMLInputElement>(null);
  const voiceDraftReady = voiceDraft !== null;
  const voicePlanInput = useRef<HTMLTextAreaElement>(null);
  const voicePlanReady = voicePlan !== null;
  useEffect(() => {
    if (voicePlanReady) voicePlanInput.current?.focus();
    else setReviewedVoicePlan(null);
  }, [voicePlanReady]);
  useEffect(() => {
    if (voiceDraftReady) voiceInput.current?.focus();
  }, [voiceDraftReady]);
  useEffect(() => () => { const request = active.current; active.current = null; request?.abort(); }, []);

  async function update(operation: "list" | "create" | "create-list" | "set-list-status" | "complete" | "reopen" | "rename" | "delete", payload: Record<string, string | string[] | boolean | TaskStatusPayload["reviews"]>, source: "text" | "voice-single" | "voice-plan" = "text") {
    if (!available || active.current) return;
    const key = getKey();
    if (!keyPattern.test(key)) { setNotice("Önce geçerli cihaz anahtarını gir."); return; }
    if (source === "voice-single" && (operation !== "create" ||
        typeof payload.title !== "string" || !validVoiceTaskTitle(payload.title, key))) return;
    if (source === "voice-plan" && (operation !== "create-list" || voicePlan === null || voicePlanUncertain ||
        payload.titles !== reviewedVoicePlan || !reviewedVoicePlan ||
        JSON.stringify(reviewedVoicePlan) !== JSON.stringify(voicePlanTitles(voicePlan, key)))) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setTaskSnapshot(previous => previous + 1);
    const timer = setTimeout(() => controller.abort(), 15000);
    try {
      const result = await fetch("/chat/tasks/" + operation, {
        method: "POST", cache: "no-store", credentials: "omit", redirect: "error", signal: controller.signal,
        headers: { "Content-Type": "application/json", "Authorization": "Bearer " + key },
        body: JSON.stringify(payload),
      });
      if (active.current !== controller || getKey() !== key) return;
      if (!result.ok) {
        if (source === "voice-plan" && result.status >= 500) {
          setVoicePlanUncertain(true);
          setReviewedVoicePlan(null);
          setNotice("Kayıt doğrulanamadı. Yeniden denemeden önce görev listesini yenile.");
          return;
        }
        if (result.status === 401) onInvalidKey();
        if (result.status === 401 || result.status === 404 || (result.status === 409 && (operation === "rename" || operation === "set-list-status"))) {
          setTasks(null);
          setEdit(null);
        }
        setNotice(result.status === 401 ? "Etkin bir hesap cihaz anahtarı gerekli."
          : result.status === 404 ? "Görev listesi bu geçitte açık değil veya görev artık yok."
          : result.status === 409 && operation === "rename" ? "Görev başlığı başka bir cihazda değişti. Listeyi yeniden aç."
          : result.status === 409 && operation === "set-list-status" ? "Görevlerden en az biri başka bir cihazda değişti. Hiçbir durum değiştirilmedi. Listeyi yeniden aç."
          : result.status === 409 && operation === "create-list" ? "Listeye hiçbir görev eklenmedi. Başlıklardan biri zaten var ya da listede yeterli yer yok."
          : result.status === 409 ? "Liste dolu. Yeni görev eklemek için önce bir görev sil."
          : result.status === 422 ? "Görev başlığı geçersiz. Başlığa gizli anahtar yazma."
          : "Görev işlemi yapılamadı. Listeyi yenile.");
        return;
      }
      const body = await result.json();
      if (active.current !== controller || getKey() !== key) return;
      if (!Array.isArray(body.tasks) || body.tasks.length > 64 || body.tasks.some((row: PersonalTask) =>
        !row || !/^[0-9a-f]{32}$/.test(row.id) || typeof row.title !== "string" ||
        row.title.length > 320 || typeof row.completed !== "boolean")) throw new Error();
      setTasks(body.tasks);
      if (operation === "list") setVoicePlanUncertain(false);
      if (operation === "create") {
        if (source === "voice-single") onVoiceDraft(null);
        else setTitle("");
      }
      if (operation === "create-list") {
        if (source === "voice-plan") { onVoicePlan(null); setReviewedVoicePlan(null); }
        else { setListText(""); setReviewedList(null); }
      }
      if (operation === "rename" || operation === "list") setEdit(null);
      setNotice({ list: "Görev listesi açıldı.", create: "Görev eklendi.", "create-list": "İncelenen görevlerin tamamı eklendi.", "set-list-status": "İncelenen görevlerin durumları birlikte güncellendi.", complete: "Görev tamamlandı.", reopen: "Görev yeniden açıldı.", rename: "Görev başlığı güncellendi.", delete: "Görev silindi." }[operation]);
    } catch {
      if (active.current === controller) {
        setTasks(null);
        setEdit(null);
        if (source === "voice-plan") setVoicePlanUncertain(true);
        if (operation === "create-list") {
          setReviewedList(null);
          setReviewedVoicePlan(null);
        }
        setNotice("Görev işlemi doğrulanamadı. Yeniden göndermeden önce görev listesini aç.");
      }
    } finally {
      clearTimeout(timer);
      if (active.current === controller) { active.current = null; setBusy(false); }
    }
  }

  return <section className="mt-5 space-y-3" aria-label="Kişisel görevler">
    <h2 className="text-lg font-semibold">Kişisel görevler</h2>
    <p className="text-sm text-cyan-200/80">Bu liste yalnızca sana hatırlatmak içindir. AURA görevleri çalıştırmaz veya bildirim göndermez. Açık bir görev için sohbet alanı boşken yardım taslağı hazırlayabilirsin.</p>
    <button type="button" disabled={!available || busy} className="astral-pill"
      onClick={() => void update("list", {})}>{tasks === null ? "Görev listesini aç" : "Görev listesini yenile"}</button>
    {voiceDraft !== null && <section className="space-y-2 rounded-lg border border-cyan-900/70 p-3"
      aria-label="Ses kaydından görev taslağı">
      <p className="text-sm text-cyan-200/80">Bu başlığı kontrol et. Yalnızca aşağıdaki düğmeye basarsan aynı hesabın
        görev listesine eklenir. Görevi çalıştırmaz veya sohbete göndermez.</p>
      <label className="grid gap-1">Ses kaydından görev başlığı
        <input ref={voiceInput} value={voiceDraft} maxLength={160} disabled={busy}
          onChange={event => onVoiceDraft(event.target.value)} className="rounded border border-cyan-900 bg-slate-950 p-2" />
      </label>
      <button type="button" className="astral-pill" disabled={!available || busy || !validVoiceTaskTitle(voiceDraft.trim(), getKey())}
        onClick={() => void update("create", { title: voiceDraft.trim() }, "voice-single")}>İncelenen görevi listeye ekle</button>{" "}
      <button type="button" className="astral-pill" disabled={busy}
        onClick={() => onVoiceDraft(null)}>Görev taslağından vazgeç</button>
    </section>}
    {voicePlan !== null && <section className="space-y-2 rounded-lg border border-cyan-900/70 p-3"
      aria-label="Ses kaydından görev planı">
      <p className="text-sm text-cyan-200/80">Seçtiğin metin yalnız bu sayfada. Düzenle ve her görevi ayrı
        satıra yaz. Liste ancak önizlemeyi ayrıca onaylarsan güncellenir.</p>
      <label className="grid gap-1">Ses kaydından plan başlıkları
        <textarea ref={voicePlanInput} value={voicePlan} rows={4} maxLength={1940} disabled={busy}
          onChange={event => { onVoicePlan(event.target.value); setReviewedVoicePlan(null); }}
          className="rounded border border-cyan-900 bg-slate-950 p-2" />
      </label>
      <button type="button" className="astral-pill" disabled={busy || !available || voicePlanUncertain}
        onClick={() => {
          const titles = voicePlanTitles(voicePlan, getKey());
          setReviewedVoicePlan(titles);
          setNotice(titles ? "" : "2–12 farklı başlığı, her biri ayrı satırda ve gizli anahtar olmadan yaz.");
        }}>Ses planını incele</button>{" "}
      <button type="button" className="astral-pill" disabled={busy}
        onClick={() => { onVoicePlan(null); setReviewedVoicePlan(null); }}>Ses planından vazgeç</button>
      {reviewedVoicePlan && <section aria-label="İncelenen ses planı">
        <p>Bu başlıklar tek işlemde aynı hesabın listesine eklenir. Sohbet veya görev çalıştırılmaz.</p>
        <ol className="list-decimal pl-5">{reviewedVoicePlan.map(line => <li key={line}>{line}</li>)}</ol>
        <button type="button" className="astral-pill" disabled={busy || !available}
          onClick={() => void update("create-list", { titles: reviewedVoicePlan }, "voice-plan")}>
          İncelenen ses planını listeye ekle</button>
      </section>}
    </section>}
    {tasks !== null && <>
      <form className="flex flex-wrap items-end gap-2" onSubmit={event => {
        event.preventDefault();
        if (title.trim()) void update("create", { title: title.trim() });
      }}>
        <label className="grid grow gap-1">Görev başlığı
          <input value={title} onChange={event => setTitle(event.target.value)} maxLength={160} required
            className="rounded border border-cyan-900 bg-slate-950 p-2" />
        </label>
        <button type="submit" className="astral-pill" disabled={busy || !title.trim()}>Görev ekle</button>
      </form>
      <details className="space-y-2">
        <summary className="cursor-pointer">Bir görev planını listeye ekle</summary>
        <label className="grid gap-1">Her satıra bir görev yaz (2–12 görev)
          <textarea value={listText} rows={4} maxLength={1940} disabled={busy}
            onChange={event => { setListText(event.target.value); setReviewedList(null); }}
            className="rounded border border-cyan-900 bg-slate-950 p-2" />
        </label>
        <button type="button" className="astral-pill" disabled={busy || !available || !listText.trim()}
          onClick={() => {
            const lines = listText.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
            if (lines.length < 2 || lines.length > 12 || new Set(lines).size !== lines.length
                || lines.some(line => !validVoiceTaskTitle(line, getKey()))) {
              setReviewedList(null);
              setNotice("2–12 farklı, geçerli başlık yaz. Başlıklara gizli anahtar ekleme.");
              return;
            }
            setNotice("");
            setReviewedList(lines);
          }}>Planı incele</button>
        {reviewedList !== null && <section aria-label="İncelenen görev planı">
          <p>Yalnızca onaylarsan bu görevlerin hepsi aynı hesabın listesine eklenir. Görevler çalıştırılmaz.</p>
          <ol className="list-decimal pl-5">{reviewedList.map(line => <li key={line}>{line}</li>)}</ol>
          <button type="button" className="astral-pill" disabled={busy || !available}
            onClick={() => void update("create-list", { titles: reviewedList })}>İncelenen planı listeye ekle</button>{" "}
          <button type="button" className="astral-pill" disabled={busy}
            onClick={() => setReviewedList(null)}>Plan onayından vazgeç</button>
        </section>}
      </details>
      {tasks.length > 0 && <div className="flex flex-wrap gap-2">
        <label className="grid grow gap-1">Görevlerde ara
          <input type="search" value={taskQuery} maxLength={160} disabled={busy}
            onChange={event => {
              setTaskQuery(event.target.value); setEdit(null); setTaskSnapshot(previous => previous + 1);
            }} className="rounded border border-cyan-900 bg-slate-950 p-2" />
        </label>
        <label className="grid gap-1">Görev durumu
          <select value={taskView} disabled={busy} onChange={event => {
            const view = event.target.value;
            if (view !== "all" && view !== "open" && view !== "complete") return;
            setTaskView(view); setEdit(null); setTaskSnapshot(previous => previous + 1);
          }} className="rounded border border-cyan-900 bg-slate-950 p-2">
            <option value="all">Tümü</option>
            <option value="open">Açık</option>
            <option value="complete">Tamamlandı</option>
          </select>
        </label>
        <label className="grid gap-1">Görev sırası
          <select value={taskOrder} disabled={busy} onChange={event => {
            const order = event.target.value;
            if (order !== "original" && order !== "title-asc" && order !== "title-desc") return;
            setTaskOrder(order); setEdit(null); setTaskSnapshot(previous => previous + 1);
          }} className="rounded border border-cyan-900 bg-slate-950 p-2">
            <option value="original">Mevcut sıra</option>
            <option value="title-asc">Başlık: A–Z</option>
            <option value="title-desc">Başlık: Z–A</option>
          </select>
        </label>
      </div>}
      {visibleTasks.length > 0 && <DeviceTaskStatusGroup key={taskSnapshot} tasks={visibleTasks} disabled={busy || !available}
        submit={review => void update("set-list-status", review)} />}
      <p role="status">{tasks.length === 0 ? "Henüz görev yok." : visibleTasks.length === 0
        ? "Filtreye uyan görev yok." : `${visibleTasks.length} / ${tasks.length} görev gösteriliyor.`}</p>
      <ul className="space-y-2">{visibleTasks.map(task => <li key={task.id}
        className="break-words rounded-lg border border-cyan-900/70 p-3">
        <p>{task.title} <span className="text-sm text-cyan-200/80">({task.completed ? "Tamamlandı" : "Açık"})</span></p>
        {edit?.id === task.id ? <form className="mt-2 flex flex-wrap items-end gap-2" onSubmit={event => {
          event.preventDefault();
          if (edit.title.trim() && edit.title.trim() !== edit.previousTitle) void update("rename", {
            id: edit.id, title: edit.title.trim(), previous_title: edit.previousTitle,
          });
        }}>
          <label className="grid grow gap-1">Yeni görev başlığı
            <input value={edit.title} onChange={event => setEdit({ ...edit, title: event.target.value })}
              maxLength={160} required autoFocus className="rounded border border-cyan-900 bg-slate-950 p-2" />
          </label>
          <button type="submit" className="astral-pill"
            disabled={busy || !edit.title.trim() || edit.title.trim() === edit.previousTitle}>Başlığı kaydet</button>
          <button type="button" className="astral-pill" disabled={busy} onClick={() => setEdit(null)}>Vazgeç</button>
        </form> : <div className="mt-2 flex flex-wrap gap-2">
          <button type="button" className="astral-pill" disabled={busy}
            onClick={() => setEdit({ id: task.id, previousTitle: task.title, title: task.title })}>Başlığı düzenle</button>
          <button type="button" className="astral-pill" disabled={busy}
            onClick={() => void update(task.completed ? "reopen" : "complete", { id: task.id })}>
            {task.completed ? "Görevi yeniden aç" : "Tamamlandı işaretle"}
          </button>
          {!task.completed && <button type="button" className="astral-pill" disabled={busy || !allowAsk}
            onClick={() => onAsk(task.title)}>AURA’dan yardım iste</button>}
          <button type="button" className="astral-pill" disabled={busy}
            onClick={() => void update("delete", { id: task.id })}>Görevi sil</button>
        </div>}
      </li>)}</ul>
    </>}
    <p aria-live="polite" className="text-sm text-cyan-200">{notice}</p>
  </section>;
}

type DeviceSession = { device: string; expires: number; current: boolean };

function DeviceSessions({ getKey, available, onLogout, beforeLogout, onInvalidKey }: {
  getKey: () => string; available: boolean; onLogout: () => void;
  beforeLogout: () => void; onInvalidKey: () => void;
}) {
  const [sessions, setSessions] = useState<DeviceSession[] | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmLogout, setConfirmLogout] = useState(false);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => { const request = active.current; active.current = null; request?.abort(); }, []);

  async function load() {
    if (!available || active.current) return;
    const key = getKey();
    if (!keyPattern.test(key)) { setNotice("Önce geçerli cihaz anahtarını gir."); return; }
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setConfirmLogout(false);
    setSessions(null);
    setNotice("");
    const timeout = setTimeout(() => controller.abort(), 15000);
    try {
      const result = await fetch("/chat/device-sessions/list", {
        method: "POST", cache: "no-store", credentials: "omit", redirect: "error", signal: controller.signal,
        headers: { "Content-Type": "application/json", "Authorization": "Bearer " + key },
        body: "{}",
      });
      if (active.current !== controller) return;
      if (!result.ok) {
        if (result.status === 401) onInvalidKey();
        setNotice(result.status === 401 ? "Etkin v1 cihaz anahtarı gerekli; anahtar eski veya iptal edilmiş olabilir."
          : result.status === 404 ? "Bu geçit cihaz oturumlarını göstermiyor." : "Cihaz oturumları okunamadı.");
        return;
      }
      const body = await result.json();
      if (active.current !== controller) return;
      if (!Array.isArray(body.devices) || body.devices.length < 1 || body.devices.length > 32
          || body.devices.some((item: DeviceSession) => !item || typeof item.device !== "string"
            || !/^[a-z0-9][a-z0-9_-]{0,47}$/.test(item.device) || !Number.isSafeInteger(item.expires)
            || item.expires < 1 || typeof item.current !== "boolean")
          || body.devices.filter((item: DeviceSession) => item.current).length !== 1) throw new Error();
      setSessions(body.devices);
      setNotice("Etkin cihaz oturumları alındı.");
    } catch {
      if (active.current === controller) setNotice("Cihaz oturumları doğrulanamadı. Yeniden getir.");
    } finally {
      clearTimeout(timeout);
      if (active.current === controller) { active.current = null; setBusy(false); }
    }
  }

  async function logout() {
    if (!available || active.current || !confirmLogout || !sessions?.some(item => item.current)) return;
    beforeLogout();
    const key = getKey();
    if (!keyPattern.test(key)) { setNotice("Önce geçerli cihaz anahtarını gir."); return; }
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setConfirmLogout(false);
    setNotice("");
    const timeout = setTimeout(() => controller.abort(), 15000);
    try {
      const result = await fetch("/chat/device-sessions/revoke-current", {
        method: "POST", cache: "no-store", credentials: "omit", redirect: "error", signal: controller.signal,
        headers: { "Content-Type": "application/json", "Authorization": "Bearer " + key },
        body: "{}",
      });
      if (active.current !== controller || getKey() !== key) return;
      if (result.status === 401) {
        onInvalidKey();
        setSessions(null);
        setNotice("Anahtar artık etkin değil. Bu sayfayı temizleyebilirsin.");
        return;
      }
      if (!result.ok || (await result.json()).ok !== true) throw new Error();
      if (active.current === controller && getKey() === key) onLogout();
    } catch {
      if (active.current === controller) setNotice("Oturumun iptali doğrulanamadı. Oturum listesini yeniden getir.");
    } finally {
      clearTimeout(timeout);
      if (active.current === controller) { active.current = null; setBusy(false); }
    }
  }

  return <details className="mt-5 space-y-3 rounded-lg border border-cyan-900/70 p-3">
    <summary className="cursor-pointer font-semibold">Cihaz oturumları</summary>
    <p className="text-sm text-cyan-200/80">Bu hesaptaki etkin cihazları gör veya yalnızca bu cihazın anahtarını iptal et.</p>
    <button type="button" disabled={!available || busy} className="astral-pill"
      onClick={() => void load()}>Cihaz oturumlarını getir</button>
    {sessions !== null && <ul aria-label="Etkin cihazlar" className="space-y-2">{sessions.map(session => {
      const until = new Date(session.expires * 1000);
      return <li key={session.device} className="break-words rounded border border-cyan-900/70 p-2">
        <p>{session.device}{session.current && <span className="text-sm text-cyan-200/80"> (Bu cihaz)</span>}</p>
        <p className="text-sm text-cyan-200/80">Bitiş: {Number.isFinite(until.getTime())
          ? <time dateTime={until.toISOString()}>{until.toLocaleString("tr-TR", { dateStyle: "medium", timeStyle: "short" })}</time>
          : "Saat gösterilemiyor"}</p>
      </li>;
    })}</ul>}
    {sessions?.some(item => item.current) && (confirmLogout
      ? <div className="space-y-2" role="group" aria-label="Oturumu kapatma onayı">
        <p>Bu anahtar yeniden kullanılamaz. Tekrar bağlanmak için yeni anahtar gerekir. Diğer cihazlar ve kayıtlı içerikler etkilenmez.</p>
        <div className="flex flex-wrap gap-2">
          <button type="button" className="astral-pill" disabled={busy} onClick={() => void logout()}>
            Anahtarımı iptal et
          </button>
          <button type="button" className="astral-pill" onClick={() => setConfirmLogout(false)}>Vazgeç</button>
        </div>
      </div>
      : <button type="button" className="astral-pill" disabled={!available || busy}
          onClick={() => setConfirmLogout(true)}>Bu cihazın oturumunu kapat</button>)}
    <p aria-live="polite" className="text-sm text-cyan-200">{notice}</p>
  </details>;
}

export default function DeviceChat() {
  const [{ text: message }, setDraft] = useState(emptyDraft);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [snippets, setSnippets] = useState<Snippet[] | null>(null);
  const [clipReviewRevision, setClipReviewRevision] = useState(0);
  const [clipQuery, setClipQuery] = useState("");
  const clipTerms = clipSearchText(clipQuery).split(" ").filter(Boolean);
  const visibleSnippets = !clipTerms.length ? snippets : snippets?.filter(item => {
    const message = clipSearchText(item.message);
    const answer = clipSearchText(item.answer);
    return clipTerms.every(term => message.includes(term) || answer.includes(term));
  });
  const [selectedClips, setSelectedClips] = useState<Snippet[]>([]);
  const [taskSession, setTaskSession] = useState(0);
  const [voiceTaskDraft, setVoiceTaskDraft] = useState<string | null>(null);
  const [voiceTaskPlan, setVoiceTaskPlan] = useState<string | null>(null);
  const [voiceTaskNotice, setVoiceTaskNotice] = useState("");
  const transcriptInput = useRef<HTMLTextAreaElement>(null);
  const [visionSession, setVisionSession] = useState(0);
  const [exportSession, setExportSession] = useState(0);
  const [saving, setSaving] = useState(false);
  const savedRequest = useRef<AbortController | null>(null);
  const credential = useRef<HTMLInputElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const pending = useRef<AbortController | null>(null);
  const [voiceContext, setVoiceContext] = useState<VoiceContext | null>(null);
  const [earlySpeech, setEarlySpeech] = useState(false);
  const [bargeIn, setBargeIn] = useState(false);
  const [directOptIn, setDirectOptIn] = useState(false);
  const directConsent = useRef(false);
  const [voiceTurnBusy, setVoiceTurnBusy] = useState(false);
  const voiceTurn = useRef<DirectVoiceTurn | null>(null);
  const [heldVoice, setHeldVoice] = useState(false);
  const heldPointer = useRef<{ id: number; key: string; turn: DirectVoiceTurn } | null>(null);
  const available = supportedHttpsHost();
  const voice = useDeviceReplyAudio();
  const transcription = useDeviceFileTranscription();
  useEffect(() => () => { pending.current?.abort(); savedRequest.current?.abort(); pending.current = null; savedRequest.current = null; }, []);

  const stopTranscription = transcription.stop;
  const stopReplyAudio = voice.stop;
  useEffect(() => {
    const hide = () => {
      directConsent.current = false;
      setDirectOptIn(false);
      setEarlySpeech(false);
      setBargeIn(false);
      setVoiceContext(null);
      if (!voiceTurn.current) return;
      heldPointer.current = null;
      setHeldVoice(false);
      voiceTurn.current = null;
      pending.current?.abort();
      pending.current = null;
      stopTranscription();
      stopReplyAudio();
      setVoiceTurnBusy(false);
      setBusy(false);
      setStatus("Sesli istek durduruldu. Yeniden gönderilmedi.");
    };
    const visibility = () => { if (document.hidden) hide(); };
    document.addEventListener("visibilitychange", visibility);
    window.addEventListener("pagehide", hide);
    return () => {
      document.removeEventListener("visibilitychange", visibility);
      window.removeEventListener("pagehide", hide);
      voiceTurn.current = null;
    };
  }, [stopReplyAudio, stopTranscription]);

  function finishVoiceTurn() {
    setVoiceContext(null);
    heldPointer.current = null;
    setHeldVoice(false);
    voiceTurn.current = null;
    setVoiceTurnBusy(false);
  }

  function forgetDirectConsent() {
    setEarlySpeech(false);
    setBargeIn(false);
    directConsent.current = false;
    setDirectOptIn(false);
    finishVoiceTurn();
  }

  function setMessage(text: string) {
    setDraft(previous => ({ text, accountDerived: Boolean(text.trim()) && previous.accountDerived }));
  }

  function clearRestoredDraft() {
    setDraft(previous => previous.accountDerived ? emptyDraft : previous);
  }

  function revokeVoiceAccess() {
    setVoiceTaskDraft(null);
    setVoiceTaskPlan(null);
    setVoiceTaskNotice("");
    forgetDirectConsent();
    clearRestoredDraft();
    setSelectedClips([]);
    setSnippets(null);
    setClipQuery("");
    setExportSession(previous => previous + 1);
    setVisionSession(previous => previous + 1);
    voice.forget();
    transcription.reset();
  }

  function stop(clear: boolean) {
    const beforeVoiceSubmission = voiceTurn.current?.sending === false;
    finishVoiceTurn();
    if (clear) {
      setEarlySpeech(false);
      setBargeIn(false);
      setVoiceTaskDraft(null);
      setVoiceTaskPlan(null);
      setVoiceTaskNotice("");
      directConsent.current = false;
      setDirectOptIn(false);
      clearRestoredDraft();
      setVisionSession(previous => previous + 1);
      voice.forget();
      transcription.reset();
    } else {
      voice.stop();
      transcription.stop();
    }
    pending.current?.abort();
    pending.current = null;
    setBusy(false);
    if (clear) {
      if (credential.current) credential.current.value = "";
      setMessage("");
      setTurns([]);
      resetSaved();
      setTaskSession(previous => previous + 1);
      setExportSession(previous => previous + 1);
      credential.current?.focus();
    }
    setStatus(clear ? "Bu sayfadaki sohbet ve anahtar temizlendi." : beforeVoiceSubmission
      ? "Sesli istek iptal edildi. Sohbete mesaj gönderilmedi."
      : "Yanıtı bekleme durduruldu. Mesaj yeniden gönderilmedi.");
  }

  function resetSaved() {
    savedRequest.current?.abort();
    savedRequest.current = null;
    setSaving(false);
    setSnippets(null);
    setClipQuery("");
    setSelectedClips([]);
  }

  function closeSavedReview() {
    // Do not suggest cancellation of an already authorized server request.
    if (pending.current || savedRequest.current || voiceTurn.current) return;
    resetSaved();
    clearRestoredDraft();
    setStatus("Kayıt görünümü ve seçili alıntılar temizlendi. Hesaptaki kayıtlar silinmedi.");
  }

  function changeCredential() {
    setVoiceTaskDraft(null);
    setVoiceTaskPlan(null);
    setVoiceTaskNotice("");
    forgetDirectConsent();
    clearRestoredDraft();
    setVisionSession(previous => previous + 1);
    voice.forget();
    if (available) void transcription.check(credential.current?.value ?? "");
    else transcription.reset();
    pending.current?.abort();
    pending.current = null;
    setBusy(false);
    setTurns([]);
    setStatus("");
    resetSaved();
    setTaskSession(previous => previous + 1);
    setExportSession(previous => previous + 1);
  }

  async function saved(action: "save" | "list" | "delete" | "replace", payload: Record<string, string>,
    reviewedVisionKey?: string): Promise<VisualNoteSave> {
    if (!available || busy || pending.current || savedRequest.current || voiceTurn.current) return "unavailable";
    const key = credential.current?.value ?? "";
    if (reviewedVisionKey !== undefined && key !== reviewedVisionKey) return "unavailable";
    if (!keyPattern.test(key)) {
      setStatus("Önce geçerli cihaz anahtarını gir.");
      return "unavailable";
    }
    const controller = new AbortController();
    savedRequest.current = controller;
    setSaving(true);
    const timer = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch("/chat/saved/" + action, {
        method: "POST", credentials: "omit", redirect: "error", cache: "no-store",
        headers: { "Content-Type": "application/json", "Authorization": "Bearer " + key },
        body: JSON.stringify(payload), signal: controller.signal,
      });
      if (savedRequest.current !== controller) return "uncertain";
      if (!response.ok) {
        if (response.status === 401) revokeVoiceAccess();
        setSnippets(null);
        setSelectedClips([]);
        const reason = response.status === 401 ? "Etkin bir hesap cihaz anahtarı gerekli."
          : response.status === 409 && action === "replace" ? "Kayıt değişmiş, silinmiş veya sınır dolmuş olabilir. Kayıtları yeniden aç."
          : response.status === 409 ? "Kayıt sınırına ulaştın; önce bir kaydı sil."
          : response.status === 422 ? "Bu içerik kaydedilemiyor; boyutu ve gizli anahtarları kontrol et."
          : response.status === 404 ? "Sohbet kayıtları bu geçitte açık değil veya kayıt artık yok."
          : "Sohbet kaydı işlemi tamamlanamadı.";
        setStatus(reason);
        return [401, 404, 409, 422].includes(response.status) ? "rejected" : "uncertain";
      }
      const result = await response.json();
      if (savedRequest.current !== controller) return "uncertain";
      if (action === "list") {
        if (!Array.isArray(result.snippets) || result.snippets.length > 24 ||
            result.snippets.some((item: Snippet) => !item || typeof item.id !== "string"
              || !/^[0-9a-f]{32}$/.test(item.id) || typeof item.message !== "string"
              || typeof item.answer !== "string")) throw new Error();
        setSnippets(result.snippets);
        // Refresh invalidates editors even when another device kept a record ID unchanged.
        setClipReviewRevision(previous => previous + 1);
        // A refresh may contain edits made on another device under the same ID.
        // Require a new explicit review before any saved content can be attached.
        setSelectedClips([]);
        clearRestoredDraft();
      } else {
        if (result.ok !== true) throw new Error();
        if (action === "replace") {
          setSnippets(null);
          setSelectedClips(previous => previous.filter(clip => clip.id !== payload.id));
          clearRestoredDraft();
        } else if (action === "save") setSnippets(null);
        else {
          setSnippets(previous => previous?.filter(item => item.id !== payload.id) ?? null);
          setSelectedClips(previous => previous.filter(clip => clip.id !== payload.id));
        }
      }
      setStatus(action === "save" ? (reviewedVisionKey ? "Görsel notu kaydedildi." : "Bu konuşma parçası kaydedildi.") : action === "delete"
        ? "Konuşma kaydı silindi." : action === "replace" ? "Konuşma kaydı düzeltildi. Yeni metni görmek için kayıtları aç." : "Hesabındaki kayıtlar açıldı. Önceki alıntı seçimleri temizlendi.");
      return "saved";
    } catch {
      if (savedRequest.current === controller) {
        setSnippets(null);
        setSelectedClips([]);
        setStatus("Sohbet kaydı işlemi doğrulanamadı. Kayıtları yeniden açıp kontrol et.");
      }
      return "uncertain";
    } finally {
      clearTimeout(timer);
      if (savedRequest.current === controller) { savedRequest.current = null; setSaving(false); }
    }
  }

  function resumeClip(item: Snippet) {
    if (!available || pending.current || savedRequest.current || voiceTurn.current) return;
    if (!keyPattern.test(credential.current?.value ?? "") ||
        !clipBound([item]) || !item.message.trim() || item.message.length > 4000) return;
    const selection = selectedClips.some(clip => clip.id === item.id) ? selectedClips : [...selectedClips, item];
    if (!clipBound(selection)) return;
    if (!message.trim()) {
      setDraft({ text: item.message, accountDerived: true });
      setStatus("Önceki mesajın taslağa eklendi. Düzenleyip gönderebilirsin; henüz hiçbir şey gönderilmedi.");
    } else {
      setStatus("Taslağın korundu. Kayıt, sonraki mesajına alıntı olarak eklendi.");
    }
    setSelectedClips(selection);
    composer.current?.focus();
  }

  function draftTaskHelp(title: string) {
    if (!available || pending.current || savedRequest.current || voiceTurn.current || message.trim() || selectedClips.length ||
        !keyPattern.test(credential.current?.value ?? "") || !title.trim() || title.length > 320) return;
    setDraft({ text: "Bu görev için uygulanabilir bir plan öner. Görevi benim adıma yürütme.\n\nGörev başlığı: " + title,
      accountDerived: true });
    setStatus("Görev başlığı mesaj taslağına eklendi. Henüz hiçbir şey gönderilmedi.");
    composer.current?.focus();
  }

  function send(event: FormEvent) {
    event.preventDefault();
    if (!available || pending.current || savedRequest.current || voiceTurn.current) return;
    void submitChat(message.trim(), credential.current?.value ?? "", selectedClips.map(clip => clip.id));
  }

  function dismissHeldVoice() {
    if (heldPointer.current) stop(false);
  }

  useEffect(() => {
    const interrupt = () => {
      if (!heldPointer.current) return;
      setVoiceContext(null);
      heldPointer.current = null;
      voiceTurn.current = null;
      stopTranscription();
      setHeldVoice(false);
      setVoiceTurnBusy(false);
      setStatus("Mikrofon durduruldu. Kayıt gönderilmedi.");
    };
    window.addEventListener("blur", interrupt);
    return () => window.removeEventListener("blur", interrupt);
  }, [stopTranscription]);

  function interruptibleVoice(value = message) {
    const current = voiceTurn.current;
    return bargeIn && current?.sending && current.input && pending.current
      && value === current.input && !savedRequest.current ? current : null;
  }

  function beginHeldVoice(event: PointerEvent<HTMLButtonElement>) {
    const interrupted = interruptibleVoice(composer.current?.value ?? "");
    if (!event.isPrimary || event.button !== 0 || !event.nativeEvent.isTrusted ||
        !transcription.microphoneAllowed || transcription.microphone.phase !== "idle" ||
        transcription.file || transcription.working || transcription.review !== null ||
        !directConsent.current || !available || document.hidden || heldPointer.current ||
        savedRequest.current || selectedClips.length ||
        (!interrupted && (voiceTurn.current || pending.current || composer.current?.value.trim()))) return;
    const key = credential.current?.value ?? "";
    if (!keyPattern.test(key)) return;
    try {
      event.currentTarget.setPointerCapture(event.pointerId);
    } catch { return; }
    if (interrupted) {
      // Only replace the private draft generated by this exact spoken turn.
      // Invalidate ownership before aborting: its delayed events/finally
      // cannot clear the new mic or stage the old output.
      const request = pending.current;
      pending.current = null;
      request?.abort();
      setBusy(false);
      setVoiceContext(null);
      setDraft(previous => previous.accountDerived && previous.text === interrupted.input ? emptyDraft : previous);
      setTurns(previous => previous.map((last, index) =>
        index === previous.length - 1 && last.message === interrupted.input && !last.complete
          ? { ...last, interrupted: true } : last));
      setStatus("Önceki yanıt kesildi. Yeni kayıt yalnız düğmenin üzerinde bırakırsan gönderilir.");
    }
    const turn: DirectVoiceTurn = { sending: false };
    heldPointer.current = { id: event.pointerId, key, turn };
    voiceTurn.current = turn;
    setHeldVoice(true);
    setVoiceTurnBusy(true);
    voice.stop();
    transcription.startMicrophone(key, false, true);
  }

  function endHeldVoice(event: PointerEvent<HTMLButtonElement>) {
    const active = heldPointer.current;
    if (!active || active.id !== event.pointerId || !event.nativeEvent.isTrusted) return;
    const region = event.currentTarget.getBoundingClientRect();
    const inside = event.clientX >= region.left && event.clientX < region.right &&
      event.clientY >= region.top && event.clientY < region.bottom;
    if (!inside || active.key !== credential.current?.value || transcription.microphone.phase !== "recording") {
      stop(false);
      return;
    }
    heldPointer.current = null;
    setHeldVoice(false);
    sendRecording(active.turn);
  }

  function sendRecording(reserved?: DirectVoiceTurn) {
    const key = credential.current?.value ?? "";
    if (!directConsent.current || !available || voiceTurn.current !== (reserved ?? null) || document.hidden ||
        pending.current || savedRequest.current || composer.current?.value.trim() || selectedClips.length || !keyPattern.test(key)) {
      if (reserved && voiceTurn.current === reserved) stop(false);
      return;
    }
    const turn: DirectVoiceTurn = reserved ?? { sending: false };
    voiceTurn.current = turn;
    setVoiceTurnBusy(true);
    const started = transcription.stopAndConvert(key, text => {
      if (voiceTurn.current !== turn || !directConsent.current || document.hidden ||
          credential.current?.value !== key || composer.current?.value.trim()
          || pending.current || savedRequest.current) return false;
      turn.sending = true;
      turn.input = text;
      // Preserve a manually retryable draft on chat failure, but never silently retry it.
      setDraft({ text, accountDerived: true });
      void submitChat(text, key, [], turn);
      return true;
    }, () => {
      if (voiceTurn.current === turn && !turn.sending) finishVoiceTurn();
    });
    if (!started) {
      if (reserved) stop(false);
      else finishVoiceTurn();
    }
  }

  function sendReviewedVoiceShort(isTrusted: boolean) {
    const key = credential.current?.value ?? "";
    const input = transcriptInput.current;
    const text = transcription.review?.trim() ?? "";
    if (!isTrusted || !available || !transcription.microphoneAllowed || !input || input.value !== transcription.review ||
        !text || text.length > 500 || !keyPattern.test(key) || text.includes(key) || document.hidden ||
        transcription.working || transcription.microphone.phase !== "idle" || voiceTurn.current ||
        pending.current || savedRequest.current || composer.current?.value.trim() || selectedClips.length) return;
    const turn: DirectVoiceTurn = { sending: true, input: text, reviewed: true };
    voiceTurn.current = turn;
    setVoiceTurnBusy(true);
    // Keep an editable private draft if the single explicit request fails.
    setDraft({ text, accountDerived: true });
    transcription.clearReview();
    void submitChat(text, key, [], turn);
  }

  async function submitChat(text: string, key: string, clipIds: string[], direct?: DirectVoiceTurn) {
    if (!keyPattern.test(key) || !text || text.includes(key)) {
      setStatus("Geçerli cihaz anahtarını ayrı alana, mesajını mesaj alanına gir.");
      return;
    }
    const autoGeneration = voice.beginReply();
    const controller = new AbortController();
    pending.current = controller;
    const usedClip = clipIds.length > 0;
    const speakEarly = Boolean(direct && !direct.reviewed && earlySpeech && autoGeneration !== null);
    let spokenParts = 0;
    let terminal = false;
    const request = direct ? { message: text, reply_style: "voice_short",
      ...(speakEarly ? { speak_early: true } : {}),
      ...(voiceContext && !direct.reviewed ? { voice_context: voiceContext } : {}) }
      : clipIds.length > 1 ? { message: text, saved_clip_ids: clipIds }
      : usedClip ? { message: text, saved_clip_id: clipIds[0] } : { message: text };
    setVoiceContext(null);
    setSelectedClips([]); // Apply only to this request, never retry silently.
    setBusy(true);
    setStatus("AURA yanıtı bekleniyor.");
    const timer = setTimeout(() => controller.abort(), 45000);
    let answer = "", buffer = "", bytes = 0;
    let reader: ReadableStreamDefaultReader<Uint8Array> | undefined;
    try {
      const response = await fetch("/chat/reply", {
        method: "POST", credentials: "omit", redirect: "error", cache: "no-store",
        headers: { "Content-Type": "application/json", "Authorization": "Bearer " + key, "Accept": "application/x-ndjson" },
        body: JSON.stringify(request), signal: controller.signal,
      });
      if (pending.current !== controller || controller.signal.aborted) return;
      if (response.status === 401) {
        revokeVoiceAccess();
        throw new Error("Cihaz anahtarı geçersiz veya iptal edilmiş.");
      }
      if (direct && response.status === 429)
        throw new Error("Önceki model isteği hâlâ kapanıyor. Yeni metin taslakta; hazır olduğunda Gönder’e bas.");
      if (usedClip && [404, 422, 503].includes(response.status))
        throw new Error("Seçilen kayıtla yanıt alınamadı. Kayıtları yeniden aç veya alıntısız gönder.");
      if (!response.ok || response.headers.get("content-type")?.split(";", 1)[0] !== "application/x-ndjson"
          || !response.body) throw new Error();
      if (pending.current !== controller) return;
      setTurns(previous => [...previous.slice(-19), { message: text, answer: "", usedClip }]);
      reader = response.body.getReader();
      const decoder = new TextDecoder("utf-8", { fatal: true });
      for (;;) {
        const { done, value } = await reader.read();
        if (pending.current !== controller) return;
        if (done) throw new Error();
        bytes += value.byteLength;
        if (bytes > 262144) throw new Error();
        buffer += decoder.decode(value, { stream: true });
        for (let newline; (newline = buffer.indexOf("\n")) >= 0;) {
          const part = JSON.parse(buffer.slice(0, newline));
          buffer = buffer.slice(newline + 1);
          if (!part || Object.keys(part).length !== 1) throw new Error();
          if (typeof part.delta === "string" && part.delta) {
            answer += part.delta;
            if (answer.length > 16000) throw new Error();
            const current = answer;
            setTurns(previous => [...previous.slice(0, -1), { message: text, answer: current, usedClip }]);
          } else if (typeof part.speech === "string" && speakEarly && autoGeneration !== null
                     && spokenParts < 2 && deviceReplyCanBeSpoken(part.speech) && answer.includes(part.speech)) {
            ++spokenParts;
            voice.speakSegment(key, part.speech, autoGeneration);
          } else if (part.done === true && answer.trim()) {
            terminal = true;
            setTurns(previous => [...previous.slice(0, -1), { message: text, answer, complete: true, usedClip, voice: !!direct }]);
            setDraft(previous => previous.text.trim() === text ? emptyDraft : previous);
            setStatus("");
            void voice.check(key, autoGeneration === null || spokenParts ? undefined : { answer, generation: autoGeneration });
            return;
          } else if (part.error === "response_truncated") {
            setTurns(previous => [...previous.slice(0, -1), { message: text, answer, truncated: true, usedClip }]);
            setStatus(direct ? "Kısa yanıt tamamlanmadı. Ses durduruldu." : "Yanıt modelin çıktı sınırında kesildi.");
            return;
          } else if (part.error === "authorization_revoked") {
            revokeVoiceAccess();
            throw new Error("Cihaz anahtarı akış sırasında iptal edildi.");
          } else throw new Error();
        }
      }
    } catch (error) {
      if (pending.current === controller) {
        const reason = error instanceof Error ? error.message : "";
        setStatus(reason.startsWith("Cihaz anahtarı") || reason.startsWith("Seçilen kayıtla") || reason.startsWith("Önceki model isteği") ? reason :
          answer ? (direct ? "Kısa yanıt tamamlanmadı. Ses durduruldu." : "Yanıt tamamlanmadı.")
          : "Yanıt alınamadı. Cihaz anahtarını ve yerel Core’u kontrol et.");
      }
    } finally {
      if (speakEarly && spokenParts && !terminal && pending.current === controller) voice.stop();
      clearTimeout(timer);
      if (reader) void reader.cancel().catch(() => {});
      if (pending.current === controller) { pending.current = null; setBusy(false); }
      if (direct && voiceTurn.current === direct) finishVoiceTurn();
    }
  }

  return <main className="h-dvh overflow-auto px-4 py-8">
    <section className="mx-auto max-w-2xl rounded-xl border border-cyan-900 bg-slate-950/85 p-5 shadow-xl sm:p-8">
      <img src="/app-icons/aura.svg" alt="" className="mb-4 h-10 w-10" />
      <h1 className="mb-2 text-2xl font-semibold">AURA cihaz sohbeti</h1>
      <p className="mb-5 text-sm text-cyan-200/80">Doğrulanmış yerel veya özel ağ HTTPS metin sohbeti. Araç, kamera, mikrofon veya Owner yetkisi verilmez.</p>
      {!available && <p role="alert">Bu sayfayı doğrulanmış HTTPS geçidinden aç.</p>}
      {available && <label className="mb-3 flex items-start gap-2 text-sm text-cyan-100">
        <input type="checkbox" className="mt-1" checked={voice.autoRead}
          onChange={event => {
            voice.setAutomatic(event.target.checked);
            if (!event.target.checked) setEarlySpeech(false);
          }} />
        <span>Yeni yanıtları sesli oku
          <span className="block text-cyan-200/80">Yalnız bu sayfada ve ses hizmeti açıksa, gönderdiğin yeni mesajların tamamlanan kısa yanıtları okunur.</span>
        </span>
      </label>}
      {voice.autoRead && <label className="flex items-start gap-2 text-sm text-cyan-100">
        <input type="checkbox" className="mt-1" checked={earlySpeech} disabled={voiceTurnBusy || busy}
          onChange={event => { voice.stop(); setEarlySpeech(event.target.checked); }} />
        Bas-konuşta tamamlanan ilk cümleyi erken oku
      </label>}
      {busy && voice.state === "ready" && <button type="button" className="astral-pill"
        onClick={voice.playReady}>Oluşan sesi başlat</button>}
      <ol role="log" aria-label="Sohbet" className="my-4 space-y-3">
        {turns.map((turn, i) => <li key={i} className="whitespace-pre-wrap break-words rounded-lg border border-cyan-900/70 p-3">
          <p>Sen: {turn.message}</p>{turn.answer && <p className="mt-2 text-cyan-200">AURA: {turn.answer}</p>}
          {turn.interrupted && <p className="text-sm text-cyan-200/80">Yanıt kesildi.</p>}
          {turn.truncated && <p className="mt-2 text-sm text-cyan-200/80">Eksik yanıt</p>}
          {turn.usedClip && <p className="mt-2 text-sm text-cyan-200/80">Bu yanıtta seçtiğin kayıtlar bağlam olarak kullanıldı.</p>}
          {turn.complete && <div className="mt-2 flex flex-wrap items-center gap-2">
            <button type="button" disabled={saving || busy} className="astral-pill"
              onClick={() => void saved("save", { message: turn.message, answer: turn.answer })}>Bu konuşma parçasını kaydet</button>
            {directOptIn && turn.voice && !busy && !voiceTurnBusy
              && [turn.message, turn.answer].every(value => new TextEncoder().encode(value).length <= 400)
              && <button type="button" className="astral-pill"
                onClick={() => setVoiceContext({message: turn.message, answer: turn.answer})}>Sesli takip için seç</button>}
            {i === turns.length - 1 && !busy && (voice.available || voice.state !== "idle") &&
              (deviceReplyCanBeSpoken(turn.answer) ? <>
                {voice.state === "idle" && <button type="button" className="astral-pill"
                  onClick={() => void voice.listen(credential.current?.value ?? "", turn.answer)}>Yanıtı dinle</button>}
                {voice.state === "ready" && <button type="button" className="astral-pill"
                  onClick={voice.playReady}>Sesi başlat</button>}
                {voice.state !== "idle" && <button type="button" className="astral-pill"
                  onClick={voice.stop}>Sesi durdur</button>}
              </> : <span className="text-sm text-cyan-200/80">Bu yanıt sesli okumak için fazla uzun.</span>)}
          </div>}
          {i === turns.length - 1 && voice.notice && <p aria-live="polite" className="mt-2 text-sm text-cyan-200">{voice.notice}</p>}
        </li>)}
      </ol>
      <form onSubmit={send} className="grid gap-3">
        <label className="grid gap-1">Bu cihazın sohbet anahtarı
          <input ref={credential} onChange={changeCredential} type="password" autoComplete="off" maxLength={60}
            required className="rounded border border-cyan-900 bg-slate-950 p-2" />
        </label>
        <label className="grid gap-1">Mesajın
          <textarea ref={composer} value={message} onChange={event => setMessage(event.target.value)} maxLength={4000}
            required readOnly={voiceTurnBusy} rows={3} className="rounded border border-cyan-900 bg-slate-950 p-2" />
        </label>
        {selectedClips.length > 0 && <section aria-label="Seçilen kayıtlı alıntılar" className="grid gap-2 rounded border border-cyan-900 p-3">
          <p>Bu {selectedClips.length} kayıt yalnızca bir sonraki mesajınla yerel modele gönderilecek.</p>
          <ol className="max-h-56 space-y-3 overflow-auto whitespace-pre-wrap break-words text-sm text-cyan-100">
            {selectedClips.map((clip, index) => <li key={clip.id}>
              <p>Sen: {clip.message}</p><p>AURA: {clip.answer}</p>
              <button type="button" className="astral-pill mt-2"
                onClick={() => setSelectedClips(previous => previous.filter(item => item.id !== clip.id))}>{index + 1}. alıntıyı kaldır</button>
            </li>)}
          </ol>
          <button type="button" className="astral-pill justify-self-start"
            onClick={() => setSelectedClips([])}>Alıntıları temizle</button>
        </section>}
        <div className="flex flex-wrap gap-2">
          <button type="submit" disabled={!available || busy || saving || voiceTurnBusy} className="astral-pill">Gönder</button>
          <button type="button" disabled={!busy} onClick={() => stop(false)} className="astral-pill">Yanıtı durdur</button>
          <button type="button" onClick={() => stop(true)} className="astral-pill">Anahtarı ve sohbeti temizle</button>
        </div>
      </form>
      {transcription.available && <details className="mt-5 space-y-3 rounded-lg border border-cyan-900/70 p-3"
        onToggle={event => {
          if (event.currentTarget.open) return;
          if (voiceTurn.current) stop(false);
          else transcription.closePanel();
        }}>
        <summary className="cursor-pointer font-semibold">WAV kaydını yazıya çevir</summary>
        <p className="text-sm text-cyan-200/80">
          15 saniyeye kadar mono, 16 kHz, 16 bit PCM WAV seç. Dosya yalnızca açık bir yazıya çevirme isteğiyle bu geçide gönderilir.
          Varsayılan olarak metni göndermeden önce incelersin.
        </p>
        {transcription.microphoneAllowed && <label className="flex items-start gap-2 text-sm text-cyan-100">
          <input type="checkbox" className="mt-1" checked={directOptIn} onChange={event => {
            const enabled = event.target.checked;
            if (!enabled) {
              setEarlySpeech(false);
              setBargeIn(false);
              setVoiceContext(null);
              if (voiceTurn.current) stop(false);
            }
            directConsent.current = enabled;
            setDirectOptIn(enabled);
          }} />
          <span>Tek adımda sesli sohbet
            <span className="block text-cyan-200/80">Yalnız bu sayfada. “Kaydı sohbete gönder” kaydı yazıya çevirip
              inceleme olmadan yerel modele gönderir. “Basılı tut ve konuş” düğmesinde ise basılı tutarken kayıt
              alınır ve düğmenin üzerinde bıraktığında gönderilir. Kaydı iptal etmek için düğme dışında bırak
              veya Esc'ye bas. Yanıtı duymak için “Yeni yanıtları sesli oku”yu ayrıca aç.</span>
          </span>
        </label>}
        {directOptIn && <label className="flex items-start gap-2 text-sm text-cyan-100">
          <input type="checkbox" className="mt-1" checked={bargeIn} disabled={voiceTurnBusy || busy}
            onChange={event => setBargeIn(event.target.checked)} />
          Yeni bas-konuşta önceki sesli yanıtı kes
        </label>}
        {directOptIn && voiceContext && <section aria-label="Sesli takip alıntısı" className="rounded border border-cyan-900 p-2 text-sm">
          <p>Bu alıntı yalnızca kaydı sohbete gönderdiğinde bir kez kullanılır.</p>
          <p className="break-all">Sen: {voiceContext.message}</p>
          <p className="break-all">AURA: {voiceContext.answer}</p>
          <button type="button" className="astral-pill" disabled={voiceTurnBusy}
            onClick={() => setVoiceContext(null)}>Takip alıntısını kaldır</button>
        </section>}
        {transcription.review === null ? <>
          {transcription.microphoneAllowed && !transcription.working && <>
            <p className="text-sm text-cyan-200/80">
              En fazla 15 saniye kaydet. “Bir kez dinle” sesi cihazda bırakır.
              “Dinle ve incelemeye hazırla” ise duraklayınca yalnız bu kaydı yerel Whisper'a
              gönderir. Metin düzenlenebilir taslakta kalır; sohbet otomatik gönderilmez.
            </p>
            <div className="flex flex-wrap gap-2">
              {directOptIn && (heldVoice || (transcription.microphone.phase === "idle" && !transcription.file)) &&
                <button type="button" className="astral-pill select-none touch-none"
                  disabled={!heldVoice && (saving || selectedClips.length > 0 ||
                    (!interruptibleVoice() && (busy || voiceTurnBusy || !!message.trim())))}
                  onPointerDown={beginHeldVoice} onPointerUp={endHeldVoice}
                  onPointerCancel={event => { if (heldPointer.current?.id === event.pointerId) dismissHeldVoice(); }}
                  onLostPointerCapture={event => { if (heldPointer.current?.id === event.pointerId) dismissHeldVoice(); }}
                  onContextMenu={event => event.preventDefault()}
                  onBlur={dismissHeldVoice}
                  onKeyDown={event => { if (event.key === "Escape") dismissHeldVoice(); }}
                >Basılı tut ve konuş</button>}
              {!heldVoice && transcription.microphone.phase === "idle" && !transcription.file && <>
                <button type="button" className="astral-pill" disabled={busy || saving || voiceTurnBusy}
                  onClick={() => {
                    voice.stop();
                    transcription.startMicrophone(credential.current?.value ?? "");
                  }}>Mikrofonu başlat</button>
                <button type="button" className="astral-pill" disabled={busy || saving || voiceTurnBusy}
                  onClick={() => {
                    voice.stop();
                    transcription.startMicrophone(credential.current?.value ?? "", true);
                  }}>Bir kez dinle</button>
                <button type="button" className="astral-pill" disabled={busy || saving || voiceTurnBusy}
                  onClick={() => {
                    voice.stop();
                    transcription.listenForReview(credential.current?.value ?? "", () => credential.current?.value ?? "");
                  }}>Dinle ve incelemeye hazırla</button>
                <button type="button" className="astral-pill" disabled={busy || saving || voiceTurnBusy}
                  onClick={event => {
                    if (!event.nativeEvent.isTrusted) return;
                    voice.stop();
                    transcription.startPreview(credential.current?.value ?? "", () => credential.current?.value ?? "");
                  }}>Canlı metin önizlemesiyle kaydet</button>
                <span className="text-sm text-cyan-100">Bu seçenek ilk 2,5 saniyeyi kayıt sürerken eşleştiğin AURA sunucusundaki Whisper’a gönderir. Tam kayıt ve sohbet otomatik gönderilmez.</span>
                <button type="button" className="astral-pill" disabled={busy || saving || voiceTurnBusy}
                  onClick={event => {
                    if (!event.nativeEvent.isTrusted) return;
                    voice.stop();
                    transcription.startPreview(credential.current?.value ?? "", () => credential.current?.value ?? "", true);
                  }}>Parçalı canlı dökümle kaydet</button>
                <span className="text-sm text-cyan-100">Bu seçenek ilk 7,5 saniyeden en fazla üç ayrı ses parçasını kayıt sürerken AURA sunucusundaki Whisper’a gönderir. Sunucu yetişemezse parça atlanır; sohbet otomatik gönderilmez.</span>
              </>}
              {!heldVoice && transcription.microphone.phase === "recording" && <>
                {!transcription.previewMode && !transcription.microphone.oneShot && <button type="button" className="astral-pill"
                  onClick={() => transcription.stopAndConvert(credential.current?.value ?? "")}>Durdur ve yazıya çevir</button>}
                {directOptIn && !transcription.previewMode && !transcription.microphone.oneShot && <button type="button" className="astral-pill"
                  disabled={busy || saving || voiceTurnBusy || !!message.trim() || selectedClips.length > 0}
                  onClick={() => sendRecording()}>Kaydı sohbete gönder</button>}
                <button type="button" className="astral-pill"
                  onClick={transcription.microphone.stop}>{transcription.microphone.automaticReview
                    ? "Durdur ve incelemeye hazırla" : "Kaydı durdur"}</button>
              </>}
              {(transcription.microphone.phase !== "idle" || heldVoice) &&
                <button type="button" className="astral-pill"
                  onClick={heldVoice ? dismissHeldVoice : transcription.microphone.cancel}>Kaydı iptal et</button>}
              {transcription.file && transcription.microphone.notice &&
                <button type="button" className="astral-pill" onClick={transcription.stop}>Yerel kaydı sil</button>}
            </div>
            <p role="status" className="text-sm text-cyan-200">
              {transcription.microphone.phase === "starting" ? "Mikrofon izni bekleniyor."
                : heldVoice && transcription.microphone.phase === "recording"
                  ? "Mikrofon açık. Düğmenin üzerinde bıraktığında kayıt yerel sohbete gönderilecek."
                : transcription.microphone.phase === "recording" ? transcription.microphone.oneShot
                  ? transcription.microphone.automaticReview
                    ? "Mikrofon açık. Duraklamadan sonra yalnız bu kayıt yazıya çevrilecek."
                    : "Mikrofon açık. Duraklayınca kapanacak; ses bu cihazda kalacak."
                  : transcription.previewMode
                    ? transcription.previewMode === "segments"
                      ? "Mikrofon açık. En fazla üç parça önizleme için çevrilir."
                      : "Mikrofon açık. Yalnızca ilk 2,5 saniye önizleme için çevrilir."
                    : "Mikrofon açık, ses bu cihazda kaydediliyor."
                : transcription.microphone.notice}
            </p>
            {transcription.previewMode && transcription.microphone.phase === "recording" &&
              transcription.livePreview !== null && <p role="status" className="text-sm text-cyan-100">
                {transcription.livePreview ? "Geçici önizleme: " + transcription.livePreview
                  : "Önizleme alınamadı. Tam kayıt cihazda kalır."}
              </p>}
          </>}
          <label className="grid gap-1">WAV dosyası
            <input key={transcription.revision} type="file" accept=".wav,audio/wav,audio/x-wav"
              disabled={heldVoice || transcription.working || transcription.microphone.phase !== "idle"}
              onChange={event => { transcription.microphone.cancel(); transcription.choose(event.target.files?.[0] ?? null); }} />
          </label>
          {transcription.working ? <button type="button" className="astral-pill"
            onClick={() => { if (voiceTurn.current) stop(false); else transcription.stop(); }}>Çevirmeyi durdur</button>
            : <button type="button" className="astral-pill" disabled={!transcription.file || transcription.microphone.phase !== "idle"}
              onClick={() => void transcription.convert(credential.current?.value ?? "")}>Yazıya çevir</button>}
          {transcription.glossaryAllowed && transcription.file && !transcription.working && <>
            <label className="grid gap-1">Bu kayıttaki özel terimler (isteğe bağlı)
              <input value={transcription.glossary} maxLength={78} autoComplete="off" spellCheck={false}
                placeholder="Örneğin: AURA, İğdır, MetaHuman"
                onChange={event => transcription.setGlossary(event.target.value)} />
            </label>
            <p className="text-sm text-cyan-200/80">Virgülle ayırarak en çok üç kısa ad veya terim gir.
              Terimler yalnız bu çevrimde yerel Whisper'a ipucu olur. Doğru tanımayı garanti etmez ve kaydedilmez.</p>
            <button type="button" className="astral-pill"
              disabled={!transcription.glossaryUsable || transcription.microphone.phase !== "idle"}
              onClick={() => void transcription.convert(credential.current?.value ?? "", true)}>
              Terimlerle yazıya çevir
            </button>
          </>}
        </> : <>
          <label className="grid gap-1">Yazıya çevrilen kayıt
            <textarea ref={transcriptInput} value={transcription.review} onChange={event => {
              setVoiceTaskNotice(""); transcription.setReview(event.target.value);
            }}
              maxLength={4000} rows={3} className="rounded border border-cyan-900 bg-slate-950 p-2" />
          </label>
          {transcription.reviewAudio && <DeviceTranscriptRetry recording={transcription.reviewAudio}
            alternative={transcription.alternative} working={transcription.working} retryCount={transcription.retryCount}
            onRetry={(start, end) => transcription.retrySelection(credential.current?.value ?? "", start, end)}
            onAccept={transcription.acceptAlternative} onDismiss={transcription.dismissAlternative}
            onDiscard={transcription.clearAudio} />}
          {message.length + transcription.review.trim().length + (message.length ? 1 : 0) > 4000 &&
            <p className="text-sm text-cyan-200">Birleşik taslak fazla uzun. Eklemeden önce metni kısalt.</p>}
          <div className="flex flex-wrap gap-2">
            <button type="button" className="astral-pill"
              disabled={busy || !transcription.review.trim() ||
                message.length + transcription.review.trim().length + (message.length ? 1 : 0) > 4000}
              onClick={() => {
                const addition = transcription.review?.trim();
                if (!addition) return;
                const draft = message ? message + "\n" + addition : addition;
                if (draft.length > 4000) return;
                setMessage(draft);
                transcription.clearReview();
                setStatus("Metin taslağa eklendi. Henüz gönderilmedi.");
              }}>{message ? "Mevcut taslağın sonuna ekle" : "Mesaj taslağına ekle"}</button>
            {transcription.microphoneAllowed && <button type="button" className="astral-pill"
              disabled={busy || saving || voiceTurnBusy || transcription.working || !!message.trim() ||
                selectedClips.length > 0 || !transcription.review.trim() || transcription.review.trim().length > 500}
              onClick={event => sendReviewedVoiceShort(event.nativeEvent.isTrusted)}>İncelenen metne kısa yanıt iste</button>}
            <button type="button" className="astral-pill"
              disabled={busy || transcription.working || voiceTaskDraft !== null || !transcription.review.trim()}
              onMouseDown={event => event.preventDefault()}
              onClick={() => {
                const input = transcriptInput.current;
                const currentKey = credential.current?.value ?? "";
                if (!input || input.value !== transcription.review || !keyPattern.test(currentKey)) return;
                const title = selectedVoiceTaskTitle(input.value, input.selectionStart, input.selectionEnd, currentKey);
                if (!title) {
                  setVoiceTaskNotice("Görev başlığı için en fazla 160 karakterlik tek bir satır seç ve gizli anahtarları çıkar.");
                  return;
                }
                setVoiceTaskDraft(title);
                setVoiceTaskNotice("");
              }}>Görev taslağı hazırla</button>
            <button type="button" className="astral-pill"
              disabled={busy || transcription.working || voiceTaskPlan !== null || !transcription.review.trim()}
              onMouseDown={event => event.preventDefault()}
              onClick={() => {
                const input = transcriptInput.current;
                const currentKey = credential.current?.value ?? "";
                if (!input || input.value !== transcription.review || !keyPattern.test(currentKey)) return;
                const plan = selectedVoiceTaskPlan(input.value, input.selectionStart, input.selectionEnd, currentKey);
                if (plan === null) {
                  setVoiceTaskNotice("Görev planı için metnin bir bölümünü seç. Gizli anahtarları çıkar.");
                  return;
                }
                setVoiceTaskPlan(plan);
                setVoiceTaskNotice("");
              }}>Seçimden görev planı hazırla</button>
            <button type="button" className="astral-pill" onClick={transcription.clearReview}>Dönüştürülen metni sil</button>
          </div>
          {voiceTaskNotice && <p role="status" className="text-sm text-cyan-200">{voiceTaskNotice}</p>}
        </>}
        <p aria-live="polite" className="text-sm text-cyan-200">{transcription.notice}</p>
      </details>}
      <section className="mt-5 space-y-3" aria-label="Kayıtlı konuşma parçaları">
        <p className="text-sm text-cyan-200/80">Sohbet otomatik kaydedilmez. Aynı hesabın cihazlarında kayıtları açabilir, düzeltebilir, silebilir veya sonraki mesaja en çok üç kısa kayıt ekleyebilirsin.</p>
        <button type="button" disabled={!available || busy || saving} className="astral-pill"
          onClick={() => void saved("list", {})}>Kayıtlı konuşma parçalarını aç</button>
        {(snippets !== null || selectedClips.length > 0) &&
          <button type="button" className="astral-pill" disabled={busy || saving || voiceTurnBusy}
            onClick={event => {
              if (event.nativeEvent.isTrusted) closeSavedReview();
            }}>Kayıt görünümünü kapat</button>}
        {snippets?.length === 0 && <p>Henüz kayıt yok.</p>}
        {snippets && snippets.length > 0 && <div>
          <label htmlFor="device-clip-query">Kayıtlarda ara</label>
          <input id="device-clip-query" type="search" maxLength={160} value={clipQuery}
            placeholder="Soru veya yanıtta ara" onChange={event => setClipQuery(event.target.value)}
            className="mt-1 w-full rounded-lg border border-cyan-900 bg-slate-950 p-3" />
          <p role="status" className="mt-1 text-sm text-cyan-200/80">
            {visibleSnippets?.length === 0 ? "Aramaya uyan kayıt yok." : clipTerms.length
              ? `${visibleSnippets?.length} / ${snippets.length} kayıt eşleşiyor.` : `${snippets.length} kayıt.`}
          </p>
        </div>}
        {visibleSnippets && <ul className="space-y-3">{visibleSnippets.map(item => <li key={item.id}
          className="whitespace-pre-wrap break-words rounded-lg border border-cyan-900/70 p-3">
          <p>Sen: {item.message}</p><p className="mt-2 text-cyan-200">AURA: {item.answer}</p>
          <div className="mt-2 flex flex-wrap gap-2">
            {clipBound([item]) && item.message.trim() && item.message.length <= 4000 &&
              <button type="button" className="astral-pill" disabled={busy || saving || voiceTurnBusy || (
                !selectedClips.some(clip => clip.id === item.id) && !clipBound([...selectedClips, item])
              )} onClick={() => resumeClip(item)}>Bu kayıttan devam et</button>}
            {clipBound([item]) ? <button type="button" disabled={busy || saving || voiceTurnBusy || (
              !selectedClips.some(clip => clip.id === item.id) && !clipBound([...selectedClips, item])
            )} className="astral-pill"
              aria-pressed={selectedClips.some(clip => clip.id === item.id)}
              onClick={() => {
                if (voiceTurn.current) return;
                setSelectedClips(previous => previous.some(clip => clip.id === item.id)
                  ? previous.filter(clip => clip.id !== item.id)
                  : clipBound([...previous, item]) ? [...previous, item] : previous);
              }}>
              {selectedClips.some(clip => clip.id === item.id) ? "Alıntıyı seçimden çıkar" : "Sonraki mesaja alıntı ekle"}
            </button> : <p className="text-sm text-cyan-200/80">Bu kayıt alıntı için fazla uzun.</p>}
            <button type="button" disabled={busy || saving} className="astral-pill"
              onClick={() => void saved("delete", { id: item.id })}>Bu kaydı sil</button>
            <DeviceSavedClipEditor key={clipReviewRevision} clip={item} disabled={busy || saving || voiceTurnBusy}
              submit={replacement => void saved("replace", replacement)} />
          </div>
        </li>)}</ul>}
      </section>
      <DeviceVision key={"vision-" + visionSession} available={available} getKey={() => credential.current?.value ?? ""}
        saveNote={(note, key) => saved("save", note, key)} noteSavingDisabled={busy || saving || voiceTurnBusy} />
      <PersonalTasks key={taskSession} available={available} getKey={() => credential.current?.value ?? ""}
        onInvalidKey={revokeVoiceAccess} onAsk={draftTaskHelp} voiceDraft={voiceTaskDraft} onVoiceDraft={setVoiceTaskDraft}
        voicePlan={voiceTaskPlan} onVoicePlan={setVoiceTaskPlan}
        allowAsk={!busy && !saving && !voiceTurnBusy && !message.trim() && selectedClips.length === 0} />
      <DeviceDataExport key={exportSession + "-export"} available={available}
        getKey={() => credential.current?.value ?? ""} onInvalidKey={() => {
          revokeVoiceAccess(); setStatus("Etkin bir hesap cihaz anahtarı gerekli.");
        }} />
      <DeviceSessions key={"sessions-" + taskSession} available={available} getKey={() => credential.current?.value ?? ""}
        beforeLogout={revokeVoiceAccess} onInvalidKey={revokeVoiceAccess}
        onLogout={() => { stop(true); setStatus("Bu cihazın oturumu sunucuda kapatıldı. Diğer cihazlar etkilenmedi."); }} />
      <p role="status" className="mt-3 text-sm text-cyan-200">{status}</p>
    </section>
  </main>;
}
