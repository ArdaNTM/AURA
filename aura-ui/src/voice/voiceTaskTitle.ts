const serviceKey = /(?:aura-web-|aura-chat-)[A-Za-z0-9_-]{32,}/;
const nonPrintable = /[\p{C}\p{Zl}\p{Zp}]|[^\S ]/u;
const encoder = new TextEncoder();

/** Mirror the bounded title medium, not instructions, dates or action intents. */
export function validVoiceTaskTitle(title: string, key = "") {
  return !!title && title === title.trim() && title.length <= 160 &&
    encoder.encode(title).byteLength <= 640 && !nonPrintable.test(title)
    && !serviceKey.test(title) && !(key && title.includes(key));
}

/** The user's literal selection is authoritative. Never guess or truncate it. */
export function selectedVoiceTaskTitle(text: string, start: number, end: number, key = "") {
  if (text.length > 4000 || !Number.isInteger(start) || !Number.isInteger(end)
      || start < 0 || end < start || end > text.length) return null;
  const title = (start === end ? text : text.slice(start, end)).trim();
  return validVoiceTaskTitle(title, key) ? title : null;
}

/** Task plans never infer boundaries from punctuation or an ASR result. */
export function selectedVoiceTaskPlan(text: string, start: number, end: number, key = "") {
  if (text.length > 4000 || !Number.isInteger(start) || !Number.isInteger(end)
      || start < 0 || end <= start || end > text.length) return null;
  const plan = text.slice(start, end).replace(/\r\n/g, "\n").trim();
  if (!plan || plan.length > 1940 || serviceKey.test(plan) || (key && plan.includes(key))
      || plan.split("\n").some(line => nonPrintable.test(line))) return null;
  return plan;
}

export function voicePlanTitles(text: string, key = "") {
  if (text.length > 1940 || serviceKey.test(text) || (key && text.includes(key))) return null;
  const titles = text.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
  if (titles.length < 2 || titles.length > 12 || new Set(titles).size !== titles.length
      || titles.some(line => !validVoiceTaskTitle(line, key))) return null;
  return titles;
}
