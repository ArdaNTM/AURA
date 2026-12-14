import { prepareOcrDocument, type LocalOcrDocumentSection } from "./localOcrDocument.ts";

const LIMIT = 32;
const CONTEXT = 72;
const fold = (text: string) => text.toLocaleLowerCase("tr");

export function findLocalOcrText(sections: readonly LocalOcrDocumentSection[], input: string) {
  const query = input.trim();
  if (query.length < 2 || query.length > 100 || /[\p{C}\r\n]/u.test(query)) {
    throw new Error("Arama için 2–100 karakterlik tek bir ifade yaz.");
  }
  prepareOcrDocument(sections);
  const hits: { section: number; page: number; line: number; before: string; match: string; after: string }[] = [];
  let total = 0;
  const needle = fold(query);
  sections.forEach((section, index) => {
    section.text.split(/\r\n?|\n/).forEach((line, lineIndex) => {
      const chars = Array.from(line);
      const offsets: number[] = [];
      const haystack = chars.map((character, position) => {
        const part = fold(character);
        for (let i = 0; i < part.length; i++) offsets.push(position);
        return part;
      }).join("");
      for (let start = haystack.indexOf(needle); start >= 0; start = haystack.indexOf(needle, start + needle.length)) {
        total++;
        if (hits.length >= LIMIT) continue;
        const left = offsets[start], right = offsets[start + needle.length - 1] + 1;
        hits.push({
          section: index + 1, page: section.page, line: lineIndex + 1,
          before: (left > CONTEXT ? "…" : "") + chars.slice(Math.max(0, left - CONTEXT), left).join(""),
          match: chars.slice(left, right).join(""),
          after: chars.slice(right, right + CONTEXT).join("") + (chars.length > right + CONTEXT ? "…" : ""),
        });
      }
    });
  });
  return { hits, total };
}
