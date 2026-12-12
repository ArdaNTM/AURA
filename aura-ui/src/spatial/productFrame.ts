export function allowProductFrame(
  location: Pick<Location, "protocol" | "hostname">,
  topLevel: boolean,
  secure: boolean,
  apiBase: string,
): boolean {
  return topLevel && secure && apiBase === "" && location.protocol === "http:" && location.hostname === "127.0.0.1";
}

export function parseProductFrameDescription(analysis: unknown): string {
  if (typeof analysis !== "string" || analysis.length > 2000) throw new Error("Nesne açıklaması alınamadı.");
  try {
    const parsed: unknown = JSON.parse(analysis);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)
      || Object.keys(parsed).length !== 1 || !("description" in parsed)
      || typeof parsed.description !== "string") throw new Error();
    const description = parsed.description.replace(/\s+/gu, " ").trim();
    if (!description || description.length > 420) throw new Error();
    return description;
  } catch {
    throw new Error("Model beklenen nesne açıklamasını döndürmedi.");
  }
}
