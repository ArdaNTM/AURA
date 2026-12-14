import type { ArchiveTask } from "./accountArchive.ts";
import { validVoiceTaskTitle } from "../voice/voiceTaskTitle.ts";

export const MAX_ARCHIVE_TASK_COPY = 12;

/** Reuse the existing atomic task-list medium. No completion, IDs or clips travel. */
export function archiveTaskTitles(tasks: ArchiveTask[], indices: number[], key: string): string[] | null {
  if (indices.length < 2 || indices.length > MAX_ARCHIVE_TASK_COPY ||
      new Set(indices).size !== indices.length) return null;
  const titles: string[] = [];
  for (const index of [...indices].sort((a, b) => a - b)) {
    if (!Number.isInteger(index) || index < 0 || index >= tasks.length) return null;
    const task = tasks[index];
    if (!task || task.completed !== false || !validVoiceTaskTitle(task.title, key)) return null;
    titles.push(task.title);
  }
  return new Set(titles).size === titles.length ? titles : null;
}
