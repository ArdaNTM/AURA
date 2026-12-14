export const WHISPER_TERMS_HEADER = "X-AURA-Whisper-Terms";
const termPattern = /^[A-Za-z0-9ÇĞİÖŞÜÂÎÛçğıöşüâîû]+(?:[ -][A-Za-z0-9ÇĞİÖŞÜÂÎÛçğıöşüâîû]+)*$/;
const encoder = new TextEncoder();

export function whisperTermsWire(text: string): string | null {
  if (text.length > 78) return null;
  const terms = text.normalize("NFC").split(",").map(value => value.trim());
  if (terms.length > 3 || new Set(terms.map(term => term.toLowerCase())).size !== terms.length
      || terms.some(term => term.length > 24 || !termPattern.test(term))) return null;
  const bytes = encoder.encode(terms.join(","));
  if (bytes.length > 160) return null;
  return Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
}
