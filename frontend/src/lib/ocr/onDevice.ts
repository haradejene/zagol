/**
 * Screenshot text reading on the device (F3, FR-DET-10). The image never leaves the browser.
 *
 * - Engine and language data are self-hosted under /models/ocr/ (scripts/sync-ocr.mjs); the
 *   tesseract.js code itself is loaded lazily, only when she reads a screenshot.
 * - Same languages as the server OCR: Amharic, Tigrinya, English (LSTM engine).
 * - The image is decoded and redrawn on a canvas, so EXIF and other metadata never reach the
 *   engine. Nothing is cached in IndexedDB (`cacheMethod: "none"`); the service worker caches
 *   only the engine files. The canvas is cleared and the worker terminated after each read.
 * - Progress callbacks carry a stage and a number only, never text.
 */

export const OCR_BASE = "/models/ocr";
export const OCR_LANGS = ["amh", "tir", "eng"] as const;
const MIN_DIM = 16;
const MAX_DIM = 4096; // larger images are scaled down (the server refuses them)
const ACCEPTED = new Set(["image/png", "image/jpeg", "image/webp"]);

export type OcrStage = "loading" | "reading";
export type OcrProblem = "unsupported_type" | "too_small" | "unreadable_image" | "engine_failed";

export class OcrError extends Error {
  constructor(readonly problem: OcrProblem) {
    super(problem);
    this.name = "OcrError";
  }
}

async function toCanvas(file: Blob): Promise<HTMLCanvasElement> {
  if (!ACCEPTED.has(file.type)) throw new OcrError("unsupported_type");
  let bitmap: ImageBitmap;
  try {
    bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
  } catch {
    throw new OcrError("unreadable_image");
  }
  try {
    if (bitmap.width < MIN_DIM || bitmap.height < MIN_DIM) throw new OcrError("too_small");
    const scale = Math.min(1, MAX_DIM / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new OcrError("unreadable_image");
    ctx.fillStyle = "#fff"; // transparent screenshots read better on white
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return canvas;
  } finally {
    bitmap.close();
  }
}

function wipe(canvas: HTMLCanvasElement) {
  canvas.getContext("2d")?.clearRect(0, 0, canvas.width, canvas.height);
  canvas.width = 0;
  canvas.height = 0;
}

/** Reads the text in a screenshot on this device. Returns plain text (may be empty). */
export async function readScreenshotOnDevice(
  file: Blob,
  onProgress?: (stage: OcrStage, progress: number) => void,
): Promise<string> {
  const canvas = await toCanvas(file);
  let worker: Awaited<ReturnType<typeof import("tesseract.js").createWorker>> | null = null;
  try {
    onProgress?.("loading", 0);
    const { createWorker, OEM } = await import("tesseract.js");
    worker = await createWorker([...OCR_LANGS], OEM.LSTM_ONLY, {
      workerPath: `${OCR_BASE}/worker.min.js`,
      corePath: `${OCR_BASE}/core`,
      langPath: `${OCR_BASE}/lang`,
      gzip: true,
      cacheMethod: "none",
      workerBlobURL: false,
      logger: (m) => {
        const stage: OcrStage = m.status === "recognizing text" ? "reading" : "loading";
        onProgress?.(stage, typeof m.progress === "number" ? m.progress : 0);
      },
      errorHandler: () => {},
    });
    const { data } = await worker.recognize(canvas);
    return data.text.replace(/[ \t]+\n/g, "\n").trim();
  } catch (err) {
    if (err instanceof OcrError) throw err;
    throw new OcrError("engine_failed");
  } finally {
    wipe(canvas);
    if (worker) await worker.terminate().catch(() => undefined);
  }
}
