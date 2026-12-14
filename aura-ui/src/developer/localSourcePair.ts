const SHA256 = /^[a-f0-9]{64}$/;
export const MAX_SOURCE_PAIR_BYTES = 512 * 1024;
const MAX_LINES = 3000;
const utf8 = new TextEncoder();
const wrong = "Kaynak çifti geçersiz veya seçilen SHA-256 ile eşleşmiyor.";

function keys(value: unknown, names: string[]): value is Record<string, unknown> {
  return typeof value === "object" && !!value && !Array.isArray(value) &&
    Object.keys(value).length === names.length && names.every(key => Object.hasOwn(value, key));
}

async function hash(data: Uint8Array<ArrayBuffer>): Promise<string> {
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", data)),
    byte => byte.toString(16).padStart(2, "0")).join("");
}

export function validSourcePairPin(pin: string): boolean {
  return SHA256.test(pin.trim().toLowerCase());
}

// Keep original bytes for verification and comparison. Expose invisible
// formatting and control characters only in the inert rendered text.
export function displaySourceText(text: string): string {
  return text.replace(/[\p{Cf}\p{Cc}\p{Zl}\p{Zp}]/gu, char =>
    char === "\t" ? char : "⟦U+" + char.codePointAt(0)!.toString(16).toUpperCase().padStart(4, "0") + "⟧");
}

async function snapshot(value: unknown): Promise<string[]> {
  if (!keys(value, ["text", "utf8_bytes", "sha256"]) || typeof value.text !== "string" ||
    typeof value.sha256 !== "string" || !SHA256.test(value.sha256)) throw new Error(wrong);
  const bytes = utf8.encode(value.text);
  // A noncanonical JSON surrogate must not silently hash replacement characters.
  if (new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes) !== value.text ||
    bytes.length !== value.utf8_bytes || await hash(bytes) !== value.sha256) throw new Error(wrong);
  // Keep the terminating newline as an exact final empty line if present.
  const lines = value.text.split("\n");
  if (lines.length > MAX_LINES) throw new Error("Kaynak çiftinde dosya başına en fazla 3.000 satır gösterilebilir.");
  return lines;
}

export async function inspectSourcePair(bytes: Uint8Array<ArrayBuffer>, pin: string) {
  if (!bytes.length || bytes.length > MAX_SOURCE_PAIR_BYTES || !validSourcePairPin(pin) ||
    await hash(bytes) !== pin.trim().toLowerCase()) throw new Error(wrong);
  let wire: unknown;
  try { wire = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes)); }
  catch { throw new Error(wrong); }
  if (!keys(wire, ["version", "status", "target", "base_commit", "draft_id", "staged_tree", "patch_sha256", "before", "after"]) ||
    wire.version !== 1 || wire.status !== "source_pair_review_only" ||
    typeof wire.target !== "string" || !wire.target || wire.target.length > 300 ||
    [wire.base_commit, wire.staged_tree].some(value => typeof value !== "string" || !/^[a-f0-9]{40,64}$/.test(value) || ![40,64].includes(value.length)) ||
    [wire.patch_sha256, wire.draft_id].some(value => typeof value !== "string" || !SHA256.test(value))) throw new Error(wrong);
  const [before, after] = await Promise.all([snapshot(wire.before), snapshot(wire.after)]);
  let prefix = 0, suffix = 0;
  while (prefix < Math.min(before.length, after.length) && before[prefix] === after[prefix]) prefix++;
  while (suffix < Math.min(before.length, after.length) - prefix &&
    before[before.length - 1 - suffix] === after[after.length - 1 - suffix]) suffix++;
  return { target: wire.target, base: String(wire.base_commit), tree: String(wire.staged_tree),
    draft: String(wire.draft_id), patch: String(wire.patch_sha256), before, after, prefix, suffix };
}
