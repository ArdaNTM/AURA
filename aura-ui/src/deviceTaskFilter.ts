export type TaskView = "all" | "open" | "complete";

export function turkishAccountSearchText(value: string) {
  return value.normalize("NFC").toLocaleLowerCase("tr-TR").replace(/\s+/gu, " ").trim();
}

export function filterDeviceTasks<T extends { title: string; completed: boolean }>(
  tasks: readonly T[], query: string, view: TaskView,
): T[] {
  const terms = turkishAccountSearchText(query).split(" ").filter(Boolean);
  return tasks.filter(task => {
    if (view === "open" && task.completed || view === "complete" && !task.completed) return false;
    const title = turkishAccountSearchText(task.title);
    return terms.every(term => title.includes(term));
  });
}

export type TaskOrder = "original" | "title-asc" | "title-desc";

const titleSort = new Intl.Collator("tr-TR", { usage: "sort", sensitivity: "base", numeric: true });

export function orderDeviceTasks<T extends { title: string }>(tasks: readonly T[], order: TaskOrder): T[] {
  const copy = [...tasks];
  if (order === "original") return copy;
  const direction = order === "title-asc" ? 1 : -1;
  return copy.sort((a, b) => direction * titleSort.compare(a.title.normalize("NFC"), b.title.normalize("NFC")));
}
