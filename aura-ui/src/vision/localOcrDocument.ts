export const MAX_OCR_DOCUMENT_SECTIONS = 24;
export const MAX_OCR_SECTION_TEXT = 8000;
const MAX_DOCUMENT_BYTES = 192_000;
const UNSAFE_PRESENTATION = /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/u;

export type LocalOcrDocumentSection = Readonly<{ id: number; page: number; text: string }>;

export function reviewOcrSection(text: string): string {
  const clean = text.replace(/\r\n?/g, "\n").trim();
  if (!clean || clean.length > MAX_OCR_SECTION_TEXT || UNSAFE_PRESENTATION.test(clean)) {
    throw new Error("Bölüm boş, fazla uzun veya görünmeyen yön/kontrol işaretleri içeriyor. Daha küçük bir alan seç veya metni düzelt.");
  }
  return clean;
}

export function prepareOcrDocument(sections: readonly LocalOcrDocumentSection[]): string {
  if (!sections.length || sections.length > MAX_OCR_DOCUMENT_SECTIONS) {
    throw new Error("Belgeye 1–24 bölüm ekle.");
  }
  const ids = new Set<number>();
  const paragraphs = sections.map(section => {
    if (!Number.isSafeInteger(section.id) || section.id < 1 || ids.has(section.id)
        || !Number.isSafeInteger(section.page) || section.page < 1 || section.page > 24) {
      throw new Error("Belge bölümleri geçersiz.");
    }
    ids.add(section.id);
    // Deliberately export only the edited text; even page metadata stays local.
    return reviewOcrSection(section.text);
  });
  const result = paragraphs.join("\n\n") + "\n";
  if (new TextEncoder().encode(result).byteLength > MAX_DOCUMENT_BYTES) {
    throw new Error("Belge en fazla 192.000 bayt olabilir. Bazı bölümleri kısalt.");
  }
  return result;
}
