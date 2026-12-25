import { compareLocalSources } from "./localDocumentComparison.ts";
import { findLocalTableRows, previewLocalTable, supportsLocalTable } from "./localTablePreview.ts";
import { cleanLocalDisplay } from "./localTextPreview.ts";
import { readLocalDocument } from "./readLocalDocument.ts";

export type ChatDocumentFinding = { citation: string; excerpt: string };
export type ChatDocumentResult = {
  name: string;
  query: string;
  findings: ChatDocumentFinding[];
  limited: boolean;
};

export async function analyzeChatDocument(
  file: Pick<File, "name" | "size" | "arrayBuffer">, rawQuery: string, signal: AbortSignal,
): Promise<ChatDocumentResult> {
  const query = rawQuery.trim();
  if (!query || query.length > 100) throw new Error("Belgede aramak için en fazla 100 karakter yaz.");
  const document = await readLocalDocument(file, 1, signal);
  signal.throwIfAborted();
  const name = cleanLocalDisplay(file.name).slice(0, 100);
  if (supportsLocalTable(file.name)) {
    const table = previewLocalTable(file.name, document.bytes);
    const matches = findLocalTableRows(table, query).flatMap(row => row.cells.flatMap((cell, index) => {
      if (!cell.matched) return [];
      const line = row.startLine === row.endLine ? String(row.startLine) : `${row.startLine}–${row.endLine}`;
      return [{ citation: `Satır ${line} · sütun ${index + 1}`, excerpt: cell.text }];
    }));
    return { name, query, findings: matches.slice(0, 5), limited: table.rowLimitReached || matches.length > 5 };
  }
  if (!document.source) return { name, query, findings: [], limited: Boolean(document.pdfInfo?.shortened) };
  const [results] = compareLocalSources([document.source], query);
  return {
    name, query, findings: results.lines.map(line => ({
      citation: line.citation,
      excerpt: (line.startsMidLine ? "… " : "") + line.text + (line.shortened ? " …" : ""),
    })),
    limited: results.limited || results.lines.length === 5 || Boolean(
      document.pdfInfo && document.pdfInfo.read < document.pdfInfo.total
    ),
  };
}
