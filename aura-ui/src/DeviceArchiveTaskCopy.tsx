import { useEffect, useRef, useState } from "react";
import type { ArchiveTask } from "./devices/accountArchive.ts";
import { archiveTaskTitles, MAX_ARCHIVE_TASK_COPY } from "./devices/archiveTaskSelection.ts";
import { validVoiceTaskTitle } from "./voice/voiceTaskTitle.ts";

const activeKey = /^aura-web-[A-Za-z0-9_-]{43}$/;
const limit = 64;

export default function DeviceArchiveTaskCopy({ tasks, available, getKey, onInvalidKey }: {
  tasks: ArchiveTask[];
  available: boolean;
  getKey: () => string;
  onInvalidKey: () => void;
}) {
  const [picked, setPicked] = useState<number[]>([]);
  const [review, setReview] = useState<string[] | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [uncertain, setUncertain] = useState(false);
  const confirmedKey = useRef("");
  const pending = useRef<AbortController | null>(null);

  useEffect(() => {
    const hide = () => {
      if (document.visibilityState === "visible") return;
      confirmedKey.current = "";
      setPicked([]);
      setReview(null);
      if (pending.current) {
        setUncertain(true);
        setNotice("Kayıt doğrulanamadı. Görev listesini yenile; işlem yeniden gönderilmedi.");
      }
    };
    document.addEventListener("visibilitychange", hide);
    return () => {
      document.removeEventListener("visibilitychange", hide);
      pending.current?.abort();
      pending.current = null;
      confirmedKey.current = "";
    };
  }, []);

  function prepare() {
    if (!available || busy || uncertain || document.visibilityState !== "visible") return;
    const key = getKey();
    const titles = activeKey.test(key) ? archiveTaskTitles(tasks, picked, key) : null;
    confirmedKey.current = titles ? key : "";
    setReview(titles);
    setNotice(titles ? "" : "Geçerli cihaz anahtarıyla 2–12 farklı açık görev seç.");
  }

  async function save() {
    if (!available || pending.current || uncertain || !review || document.visibilityState !== "visible") return;
    const key = getKey();
    if (!activeKey.test(key) || key !== confirmedKey.current ||
        JSON.stringify(review) !== JSON.stringify(archiveTaskTitles(tasks, picked, key))) {
      confirmedKey.current = "";
      setReview(null);
      return;
    }
    // Close the reviewed selection before the only network write. A timeout is
    // not proof of rollback; never replay. The existing route rejects duplicate
    // task titles under its write lock and adds the batch atomically.
    setReview(null);
    confirmedKey.current = "";
    const controller = new AbortController();
    pending.current = controller;
    setBusy(true);
    setNotice("");
    const timer = setTimeout(() => controller.abort(), 15000);
    const stillCurrent = () => pending.current === controller && getKey() === key;
    try {
      const response = await fetch("/chat/tasks/create-list", {
        method: "POST", cache: "no-store", credentials: "omit", redirect: "error", signal: controller.signal,
        headers: { "Content-Type": "application/json", "Authorization": "Bearer " + key },
        body: JSON.stringify({ titles: review }),
      });
      if (!stillCurrent() || document.visibilityState !== "visible") return;
      if (response.status === 401) {
        setNotice("Etkin cihaz anahtarı gerekli.");
        onInvalidKey();
        return;
      }
      if (response.status === 409) {
        setNotice("Hiçbir görev eklenmedi. Başlıklardan biri zaten listede olabilir veya liste dolu.");
        return;
      }
      if (response.status === 404 || response.status === 422) {
        setNotice("Görevler eklenmedi. Geçidi ve seçilen başlıkları kontrol et.");
        return;
      }
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (!stillCurrent() || document.visibilityState !== "visible") return;
      if (!Array.isArray(data?.tasks) || data.tasks.length > limit || review.some(
        title => !data.tasks.some((row: unknown) =>
          typeof row === "object" && row !== null && "title" in row && row.title === title
          && "completed" in row && row.completed === false),
      )) throw new Error();
      setPicked([]);
      setNotice(`${review.length} görev eklendi. Görmek için görev listesini yenile.`);
    } catch {
      if (stillCurrent()) {
        setUncertain(true);
        setNotice("Kayıt doğrulanamadı. Görev listesini yenile; işlem yeniden gönderilmedi.");
      }
    } finally {
      clearTimeout(timer);
      if (pending.current === controller) { pending.current = null; setBusy(false); }
    }
  }

  const eligible = tasks.filter(task => task.completed === false && validVoiceTaskTitle(task.title)).length;
  if (!available || eligible < 2) return null;
  return <section aria-label="Arşivden açık görevleri kopyala" className="space-y-2">
    <h3>Açık görevleri bu hesaba kopyala</h3>
    <p>Yalnız seçtiğin 2–12 açık görevin başlığı kopyalanır. Tamamlanmış görevler, konuşmalar,
      arşiv dosyası ve parola gönderilmez. Görevler çalıştırılmaz.</p>
    <ul>{tasks.map((task, index) => task.completed || !validVoiceTaskTitle(task.title) ? null : <li key={index}>
      <label>
        <input type="checkbox" checked={picked.includes(index)}
          disabled={busy || uncertain || (picked.length >= MAX_ARCHIVE_TASK_COPY && !picked.includes(index))}
          onChange={event => {
            const checked = event.currentTarget.checked;
            confirmedKey.current = "";
            setReview(null);
            setNotice("");
            setPicked(previous => checked ? [...previous, index] : previous.filter(item => item !== index));
          }} /> {task.title}
      </label>
    </li>)}</ul>
    <button className="astral-pill" type="button" disabled={busy || uncertain || picked.length < 2}
      onClick={prepare}>Kopyalanacak görevleri incele</button>
    {review && <section aria-label="Hesaba kopyalanacak görev başlıkları">
      <p>Yalnızca aşağıdaki başlıklar, girdiğin cihaz anahtarının hesabına tek işlemde eklenir.</p>
      <ol>{review.map(title => <li key={title}>{title}</li>)}</ol>
      <button className="astral-pill" type="button" disabled={busy} onClick={() => void save()}>
        Onayla ve açık görevleri kopyala
      </button>{" "}
      <button className="astral-pill" type="button"
        onClick={() => { confirmedKey.current = ""; setReview(null); }}>Görev kopyalamaktan vazgeç</button>
    </section>}
    <p role="status">{notice}</p>
  </section>;
}
