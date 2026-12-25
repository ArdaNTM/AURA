/** Speech text is presentation-only; untrusted research/tool evidence is untouched. */
export function normalizeSpeechText(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/!?\[([^\]]+)\]\(\s*(?:https?:\/\/|www\.)[^)]*\)/gi, "$1")
    .replace(/(?:https?:\/\/|www\.)[^\s<>{}\[\]"']+/gi, " ")
    .replace(/^\s{0,3}#{1,6}\s+/gm, "")
    .replace(/^\s*(?:[-*+]|\d+[.)])\s+/gm, "")
    .replace(/^\s*>\s*/gm, "")
    .replace(/\*\*([^*]+)\*\*|__([^_]+)__/g, (_match, a: string, b: string) => a || b)
    .replace(/(?<!\w)\*([^*\n]+)\*(?!\w)|(?<!\w)_([^_\n]+)_(?!\w)/g, (_match, a: string, b: string) => a || b)
    .replace(/`([^`]+)`/g, "$1")
    .replace(/<[^>]*>/g, " ")
    .replace(/\[\^?\d+\]|\[kaynak\s*\d+\]/gi, " ")
    .replace(/[*#`~_]+/g, " ")
    .replace(/\s+([,.;:!?])/g, "$1")
    .replace(/\s+/g, " ")
    .trim();
}

/** Split only on sentence/whitespace boundaries; never silently drop the tail. */
export function speechChunks(raw: string, max = 700): string[] {
  const text = normalizeSpeechText(raw);
  const result: string[] = [];
  let rest = text;
  while (rest.length > max) {
    const sentence = Math.max(rest.lastIndexOf(". ", max), rest.lastIndexOf("! ", max), rest.lastIndexOf("? ", max));
    const boundary = sentence >= Math.floor(max / 3) ? sentence + 1 : rest.lastIndexOf(" ", max);
    const length = boundary > 0 ? boundary : max;
    const chunk = rest.slice(0, length).trim();
    if (chunk) result.push(chunk);
    rest = rest.slice(length).trimStart();
  }
  if (rest.trim()) result.push(rest.trim());
  return result;
}

/** Each chunk must finish before the next starts. A stop never queues later chunks. */
export async function playChunksInOrder(chunks: readonly string[], active: () => boolean,
  play: (text: string) => Promise<void>): Promise<void> {
  for (const chunk of chunks) {
    if (!active()) return;
    await play(chunk);
  }
}
