/** A per-turn, single-consumer queue; abort drops, rather than speaks, pending text. */
export class IncrementalSpeechQueue implements AsyncIterable<string> {
  private raw = "";
  private items: string[] = [];
  private wake: (() => void) | null = null;
  private closed = false;
  private emitted = false;

  private readonly split: (raw: string) => string[];

  constructor(split: (raw: string) => string[]) {
    this.split = split;
  }

  private add(fragment: string) {
    const parts = this.split(fragment);
    if (!parts.length) return;
    this.emitted = true;
    this.items.push(...parts);
    this.wake?.();
  }

  push(delta: string) {
    if (this.closed) return;
    this.raw += delta;
    // Do not speak partial Markdown/code/link spans. The complete input
    // will go through the same speech sanitizer as non-streamed replies.
    while (true) {
      const match = this.nextSentence();
      if (!match) {
        // A long plain leading clause can be read on a natural pause even
        // while the first sentence is still being generated. Require actual
        // following words (not a decimal/list separator or partial URL),
        // and allow at most one such cut per reply. Later portions retain
        // the normal sentence / terminal-tail behavior.
        const clause = !this.emitted
          ? /^[\p{L}\p{M}\p{N} '’–-]{56,}[,;]\s+(?=\p{L}{2})/u.exec(this.raw)
          : null;
        if (!clause || clause[0].trim().split(/\s+/u).length < 8) return;
        this.add(clause[0]);
        this.raw = this.raw.slice(clause[0].length);
        continue;
      }
      const end = match.index + match[0].length;
      // Do not speak formatting or link spans prematurely; only omit the
      // decoration consumed *after* a confirmed sentence.
      const candidate = this.raw.slice(0, match.index + match[1].length);
      if (unsafeSpeechMarkup.test(candidate)) return;
      this.add(candidate);
      this.raw = this.raw.slice(end);
    }
  }

  private nextSentence(): RegExpExecArray | null {
    const boundary = /([.!?]+[”’"')\]]*)\s+(?:(?:[\p{Extended_Pictographic}\p{Emoji_Modifier}\uFE0F\u200D]\s*){1,16}(?=[\p{Lu}])|(?=[\p{Lu}\p{N}“‘"«]))/gu;
    for (let match = boundary.exec(this.raw); match; match = boundary.exec(this.raw)) {
      const through = match.index + match[1].length;
      if (!ambiguousPeriod.test(this.raw.slice(Math.max(through - 20, 0), through))) return match;
      // The period belongs to the title, initials, or ellipsis. Keep that
      // text, but keep looking for a real boundary in the same fragment.
    }
    return null;
  }

  finish({ truncated = false }: { truncated?: boolean } = {}) {
    if (this.closed) return;
    if (!truncated) {
      this.add(this.raw);
    } else {
      this.add(stableTruncatedPrefix(this.raw));
    }
    this.raw = "";
    this.closed = true;
    this.wake?.();
  }

  cancel() {
    this.raw = "";
    this.items = [];
    this.closed = true;
    this.wake?.();
  }

  async *[Symbol.asyncIterator]() {
    while (true) {
      const next = this.items.shift();
      if (next !== undefined) yield next;
      else if (this.closed) return;
      else {
        await new Promise<void>(resolve => { this.wake = resolve; });
        this.wake = null;
      }
    }
  }
}

const unsafeSpeechMarkup = /[`[\]<>*~_]|\b(?:https?:\/\/|www\.)/i;
const ambiguousPeriod = /(?:\.{2,}|(?:^|\s)(?:dr|prof|doç|av|sn|bkz|vb|vs|örn|no|[A-ZÇĞİÖŞÜ](?:\.[A-ZÇĞİÖŞÜ])*)\.)[”’"')\]]*$/iu;

/** A valid length terminal may speak complete plain sentences, not a cut tail. */
function stableTruncatedPrefix(text: string): string {
  let end = 0;
  // Do not run presentation cleanup over any incomplete Markdown/URL tail.
  const mark = unsafeSpeechMarkup.exec(text);
  // Only terminal punctuation or a cleared boundary before a new word counts.
  // Optional emoji decoration after a finished sentence need not delay it.
  const boundary = /[.!?]+[”’"')]*/gu;
  const afterDecorations = /^\s+(?:[\p{Extended_Pictographic}\p{Emoji_Modifier}\uFE0F\u200D]\s*)*/u;
  const nextSentence = /^[\p{Lu}\p{N}“‘"«`\[]/u;
  for (const match of text.matchAll(boundary)) {
    const through = (match.index ?? 0) + match[0].length;
    if (mark && through > mark.index) break;
    const after = text.slice(through);
    const decoration = afterDecorations.exec(after);
    const next = decoration ? after.slice(decoration[0].length) : after;
    if (after && (!decoration || (next && !nextSentence.test(next)))) continue;
    const tail = text.slice(Math.max(through - 20, 0), through);
    if (ambiguousPeriod.test(tail)) continue;
    if (/\d\.[”’"')]*$/u.test(tail) && /^\d/u.test(next)) continue;
    end = through;
  }
  const candidate = text.slice(0, end);
  return /\p{L}/u.test(candidate) ? candidate : "";
}
