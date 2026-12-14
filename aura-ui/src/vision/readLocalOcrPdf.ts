import { AnnotationMode, getDocument, PDFWorker, type PDFDocumentProxy } from "pdfjs-dist/legacy/build/pdf.mjs";
import pdfWorkerAsset from "pdfjs-dist/legacy/build/pdf.worker.min.mjs?url";
import { localPdfOptions, MAX_LOCAL_PDF_BYTES, validatePdfBytes } from "../documents/localPdfText";
import { MAX_LOCAL_OCR_IMAGE_PIXELS } from "./localOcrImage";
import { pdfOcrPageCount, pdfOcrRasterSize, pdfOcrScale } from "./localOcrPdfLimits";

const TIME_BUDGET_MS = 9000;

export function checkLocalOcrPdfFile(file: Pick<File, "size" | "type">) {
  if (!Number.isSafeInteger(file.size) || file.size < 8 || file.size > MAX_LOCAL_PDF_BYTES
      || (file.type !== "" && file.type !== "application/pdf")) {
    throw new Error("4 MB’a kadar geçerli ve standart bir PDF seç.");
  }
}

async function usePdf<T>(file: File, signal: AbortSignal, read: (doc: PDFDocumentProxy, operationSignal: AbortSignal) => Promise<T>): Promise<T> {
  checkLocalOcrPdfFile(file);
  signal.throwIfAborted();
  const buffer = await file.arrayBuffer();
  signal.throwIfAborted();
  validatePdfBytes(buffer);
  // A packaged, dedicated worker. There is no viewer, PDF URL loader or main-thread parser fallback.
  const nativeWorker = new Worker(pdfWorkerAsset, { type: "module", name: "aura-local-pdf-ocr" });
  const operation = new AbortController();
  let worker: PDFWorker | undefined;
  let task: ReturnType<typeof getDocument> | undefined;
  let stop: () => void = () => undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    const interrupted = new Promise<never>((_, reject) => {
      timer = setTimeout(() => {
        reject(new Error("PDF sayfası önizleme zaman sınırına ulaştı."));
        operation.abort();
      }, TIME_BUDGET_MS);
      stop = () => {
        reject(new DOMException("PDF önizleme iptal edildi.", "AbortError"));
        operation.abort();
      };
      signal.addEventListener("abort", stop, { once: true });
    });
    const parsed = (async () => {
      worker = PDFWorker.create({ port: nativeWorker });
      task = getDocument({
        data: new Uint8Array(buffer), worker, ...localPdfOptions,
        maxImageSize: MAX_LOCAL_OCR_IMAGE_PIXELS,
        canvasMaxAreaInBytes: MAX_LOCAL_OCR_IMAGE_PIXELS * 4,
      });
      const doc = await task.promise;
      operation.signal.throwIfAborted();
      return read(doc, operation.signal);
    })();
    return await Promise.race([parsed, interrupted]);
  } finally {
    signal.removeEventListener("abort", stop);
    clearTimeout(timer);
    operation.abort();
    // Don't wait for a stuck document to cooperate with cleanup.
    void task?.destroy().catch(() => undefined);
    worker?.destroy();
    nativeWorker.terminate();
  }
}

export function inspectLocalOcrPdf(file: File, signal: AbortSignal) {
  return usePdf(file, signal, async doc => pdfOcrPageCount(doc.numPages));
}

export function readLocalOcrPdfPage(file: File, number: number, signal: AbortSignal) {
  return usePdf(file, signal, async (doc, operationSignal) => {
    const count = pdfOcrPageCount(doc.numPages);
    if (!Number.isSafeInteger(number) || number < 1 || number > count) throw new Error("Geçerli bir PDF sayfası seç.");
    // Only the chosen page is opened; attachments, JS, links, forms and annotations aren't opened.
    const page = await doc.getPage(number);
    operationSignal.throwIfAborted();
    const base = page.getViewport({ scale: 1 });
    const viewport = page.getViewport({ scale: pdfOcrScale(base.width, base.height) });
    const size = pdfOcrRasterSize(viewport.width, viewport.height);
    const canvas = document.createElement("canvas");
    canvas.width = size.width;
    canvas.height = size.height;
    try {
      const canvasContext = canvas.getContext("2d", { alpha: false });
      if (!canvasContext) throw new Error("Yerel önizleme tuvali açılamadı.");
      const job = page.render({ canvas, viewport, annotationMode: AnnotationMode.DISABLE,
        background: "#ffffff" });
      const cancel = () => job.cancel();
      operationSignal.addEventListener("abort", cancel, { once: true });
      try {
        await job.promise;
        operationSignal.throwIfAborted();
        return canvasContext.getImageData(0, 0, size.width, size.height);
      } finally { operationSignal.removeEventListener("abort", cancel); }
    } finally { canvas.width = canvas.height = 0; }
  });
}
