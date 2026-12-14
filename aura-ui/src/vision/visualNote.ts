export type VisualNote = { message: string; answer: string };
export type VisualNoteSave = "saved" | "uncertain" | "rejected" | "unavailable";

const PRIVATE_TOKEN = /aura-web-[A-Za-z0-9_-]{43}|aura-(?:chat|core)-[A-Za-z0-9_-]{43}/;

export function makeVisualNote(title: string, review: string, key: string): VisualNote | null {
  title = title.trim();
  review = review.trim();
  if (!/^aura-web-[A-Za-z0-9_-]{43}$/.test(key) || !title || title.length > 140 || !review
      || /[\p{Cc}\p{Zl}\p{Zp}]/u.test(title) || /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(review)
      || PRIVATE_TOKEN.test(title) || PRIVATE_TOKEN.test(review) || review.length > 2000) return null;
  const note = { message: "Görsel notu: " + title, answer: review };
  return new TextEncoder().encode(JSON.stringify(note)).byteLength <= 8192 ? note : null;
}
