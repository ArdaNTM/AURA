export function allowProductFrame(
  location: Pick<Location, "protocol" | "hostname">,
  topLevel: boolean,
  secure: boolean,
  apiBase: string,
): boolean {
  return topLevel && secure && apiBase === "" && location.protocol === "http:" && location.hostname === "127.0.0.1";
}

export type ProductFrameObservation =
  | { kind: "observed" | "uncertain" | "legacy"; description: string }
  | { kind: "no_product" };

export function parseProductFrameObservation(analysis: unknown): ProductFrameObservation {
  if (typeof analysis !== "string" || analysis.length > 2000) throw new Error("Nesne açıklaması alınamadı.");
  try {
    const parsed: unknown = JSON.parse(analysis);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error();
    const keys = Object.keys(parsed);
    if (keys.length === 1 && "status" in parsed && parsed.status === "no_product") return { kind: "no_product" };
    if (!("description" in parsed) || typeof parsed.description !== "string") throw new Error();
    const description = parsed.description.replace(/\s+/gu, " ").trim();
    if (!description || description.length > 420) throw new Error();
    if (keys.length === 1 && keys[0] === "description") {
      // Retain compatibility with installed Core versions that do not report an outcome.
      if (/^tanımlanabilir ürün yok[.!]?$/iu.test(description)) return { kind: "no_product" };
      return { kind: "legacy", description };
    }
    if (keys.length !== 2 || !("status" in parsed)
      || (parsed.status !== "observed" && parsed.status !== "uncertain")) throw new Error();
    return { kind: parsed.status, description };
  } catch {
    throw new Error("Model beklenen nesne açıklamasını döndürmedi.");
  }
}
