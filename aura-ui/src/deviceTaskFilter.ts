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
