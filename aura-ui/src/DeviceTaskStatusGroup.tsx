import { useState } from "react";

type Task = { id: string; title: string; completed: boolean };
export type TaskStatusPayload = { reviews: Pick<Task, "id" | "title">[]; completed: boolean };

export function DeviceTaskStatusGroup({ tasks, disabled, submit }: {
  tasks: Task[]; disabled: boolean; submit: (review: TaskStatusPayload) => void;
}) {
  const [mode, setMode] = useState<boolean | null>(null);
  const [selection, setSelection] = useState<string[]>([]);
  const [review, setReview] = useState<TaskStatusPayload | null>(null);
  const eligible = mode === null ? [] : tasks.filter(row => row.completed !== mode);

  function choose(next: boolean | null) {
    setMode(next);
    setSelection([]);
    setReview(null);
  }

  return <section aria-label="Görev durumunu topluca değiştir" className="space-y-2">
    {mode === null ? <div className="flex flex-wrap gap-2">
      {tasks.filter(row => !row.completed).length >= 2 && <button type="button" className="astral-pill"
        disabled={disabled} onClick={() => choose(true)}>Birden çok görevi tamamla</button>}
      {tasks.filter(row => row.completed).length >= 2 && <button type="button" className="astral-pill"
        disabled={disabled} onClick={() => choose(false)}>Birden çok görevi yeniden aç</button>}
    </div> : <div className="space-y-2 rounded-lg border border-cyan-900/70 p-3">
      {review === null ? <>
        <fieldset disabled={disabled} className="grid gap-1">
          <legend>{mode ? "Tamamlanacak görevleri seç (2–12)" : "Yeniden açılacak görevleri seç (2–12)"}</legend>
          {eligible.map(task => <label key={task.id} className="flex gap-2 break-all">
            <input type="checkbox" checked={selection.includes(task.id)}
              disabled={selection.length >= 12 && !selection.includes(task.id)}
              onChange={event => {
                const checked = event.currentTarget.checked;
                setSelection(current => checked ? (current.length < 12 ? [...current, task.id] : current)
                  : current.filter(id => id !== task.id));
              }} />{task.title}
          </label>)}
        </fieldset>
        <button type="button" className="astral-pill" disabled={disabled || selection.length < 2}
          onClick={() => {
            const reviews = eligible.filter(row => selection.includes(row.id)).map(({ id, title }) => ({ id, title }));
            if (reviews.length === selection.length && reviews.length >= 2) setReview({ reviews, completed: mode });
          }}>Durum değişikliğini incele</button>
      </> : <div role="group" aria-label="İncelenen görev durumları" className="space-y-2">
        <p>Bu görevlerin durumları aynı hesabın bütün cihazlarında birlikte değişir. Görevler çalıştırılmaz.</p>
        <ul className="list-disc break-all pl-5">{review.reviews.map(row => <li key={row.id}>{row.title}</li>)}</ul>
        <button type="button" className="astral-pill" disabled={disabled}
          onClick={() => submit(review)}>{review.completed ? "Seçilen görevleri tamamla" : "Seçilen görevleri yeniden aç"}</button>{" "}
        <button type="button" className="astral-pill" disabled={disabled} onClick={() => setReview(null)}>Seçimi değiştir</button>
      </div>}
      {" "}<button type="button" className="astral-pill" disabled={disabled} onClick={() => choose(null)}>Grup işleminden vazgeç</button>
    </div>}
  </section>;
}
