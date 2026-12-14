export type ArchiveTask = { title: string; completed: boolean };
export type ArchiveClip = { message: string; answer: string };
export type AccountSnapshot = { version: 1; tasks?: ArchiveTask[]; clips?: ArchiveClip[] };

const version = "aura.account-archive.v1";
const iterations = 600_000;
const maxPlain = 1_048_576;
export const MAX_ARCHIVE_BYTES = 1_400_000;
const encoder = new TextEncoder();
const decoder = new TextDecoder("utf-8", { fatal: true });
const header = encoder.encode(version);
const protectedText = /(?:aura-web-|aura-chat-)[A-Za-z0-9_-]{32,}/;

export function validArchivePassphrase(value: string) {
  return value.trim().length >= 16 && encoder.encode(value).byteLength <= 256 && !protectedText.test(value);
}

function base64(bytes: Uint8Array): string {
  let binary = "";
  for (let offset = 0; offset < bytes.length; offset += 8192) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + 8192));
  }
  return btoa(binary);
}

function bytes(value: unknown, min: number, max: number) {
  if (typeof value !== "string" || value.length > Math.ceil(max / 3) * 4) throw new Error();
  const raw = Uint8Array.from(atob(value), chr => chr.charCodeAt(0));
  if (raw.length < min || raw.length > max || base64(raw) !== value) throw new Error();
  return raw;
}

function object(value: unknown, allowed: readonly string[]): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)
      || Object.keys(value).some(key => !allowed.includes(key))) throw new Error();
  return value as Record<string, unknown>;
}

function contents(value: unknown, limit: number): string {
  if (typeof value !== "string" || !value.trim() || protectedText.test(value)
      || encoder.encode(value).byteLength > limit) throw new Error();
  return value;
}

function checked(value: unknown): AccountSnapshot {
  const input = object(value, ["version", "tasks", "clips"]);
  if (input.version !== 1 || (!Object.hasOwn(input, "tasks") && !Object.hasOwn(input, "clips"))) throw new Error();
  const result: AccountSnapshot = { version: 1 };
  if (Object.hasOwn(input, "tasks")) {
    if (!Array.isArray(input.tasks) || input.tasks.length > 64) throw new Error();
    result.tasks = input.tasks.map(item => {
      const row = object(item, ["title", "completed"]);
      if (typeof row.completed !== "boolean") throw new Error();
      return { title: contents(row.title, 640), completed: row.completed };
    });
  }
  if (Object.hasOwn(input, "clips")) {
    if (!Array.isArray(input.clips) || input.clips.length > 24) throw new Error();
    result.clips = input.clips.map(item => {
      const row = object(item, ["message", "answer"]);
      return { message: contents(row.message, 4000), answer: contents(row.answer, 12000) };
    });
  }
  return result;
}

async function derive(passphrase: string, salt: BufferSource, use: "encrypt" | "decrypt") {
  if (!validArchivePassphrase(passphrase) || !globalThis.crypto?.subtle) throw new Error();
  const bytes = encoder.encode(passphrase);
  try {
    const source = await crypto.subtle.importKey("raw", bytes, "PBKDF2", false, ["deriveKey"]);
    return await crypto.subtle.deriveKey({ name: "PBKDF2", hash: "SHA-256", salt, iterations },
      source, { name: "AES-GCM", length: 256 }, false, [use]);
  } finally { bytes.fill(0); }
}

export async function sealAccountArchive(snapshot: AccountSnapshot, passphrase: string): Promise<string> {
  const plaintext = encoder.encode(JSON.stringify(checked(snapshot)));
  try {
    if (plaintext.length > maxPlain) throw new Error();
    const salt = crypto.getRandomValues(new Uint8Array(16));
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const key = await derive(passphrase, salt, "encrypt");
    const payload = await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: header },
      key, plaintext);
    return JSON.stringify({ format: version, salt: base64(salt), iv: base64(iv),
      ciphertext: base64(new Uint8Array(payload)) }) + "\n";
  } finally { plaintext.fill(0); }
}

export async function openAccountArchive(raw: string, passphrase: string): Promise<AccountSnapshot> {
  if (raw.length > MAX_ARCHIVE_BYTES || encoder.encode(raw).byteLength > MAX_ARCHIVE_BYTES) throw new Error();
  const input = object(JSON.parse(raw), ["format", "salt", "iv", "ciphertext"]);
  if (input.format !== version) throw new Error();
  const salt = bytes(input.salt, 16, 16);
  const iv = bytes(input.iv, 12, 12);
  const ciphertext = bytes(input.ciphertext, 17, maxPlain + 16);
  const key = await derive(passphrase, salt, "decrypt");
  const plaintext = new Uint8Array(await crypto.subtle.decrypt(
    { name: "AES-GCM", iv, additionalData: header }, key, ciphertext,
  ));
  try { return checked(JSON.parse(decoder.decode(plaintext))); }
  finally { plaintext.fill(0); }
}
