"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import type { RedactPreviewOut, ThreatAnalysisResult } from "@/types";
import { AlertTriangle, FolderLock, ShieldCheck, Sparkles } from "lucide-react";
import {
  ApiError,
  analyzeDeepThreat,
  analyzeScreenshotOcr,
  mapDetectResultToUi,
  mapDeviceResultToUi,
  redactPreview,
} from "@/lib/api";
import { checkOnDevice, getStage1Model, type DeviceDetectResult } from "@/lib/detector";
import { stashEvidenceDraft } from "@/lib/detector/evidenceDraft";
import { OcrError, readScreenshotOnDevice, type OcrStage } from "@/lib/ocr/onDevice";
import { Badge, Button, Card } from "@/components/ui";
import { ResultCard } from "@/components/detector";
import { HelplineStrip } from "@/components/safety/HelplineStrip";
import { useLocale } from "@/hooks/useLocale";
import { loadTemplates, templateText, type TemplatePack } from "@/lib/content";

const MAX_CHARS = 5000;
type ModelState = "loading" | "ready" | "basic";

function Highlighted({ text, spans }: { text: string; spans: DeviceDetectResult["spans"] }) {
  const marks = spans
    .filter((s) => s.reasonCode && s.reasonCode !== "BENIGN_BANTER")
    .sort((a, b) => a.startUtf16 - b.startUtf16);
  const parts: React.ReactNode[] = [];
  let at = 0;
  for (const s of marks) {
    if (s.startUtf16 < at) continue;
    parts.push(text.slice(at, s.startUtf16));
    parts.push(
      <mark key={`${s.startUtf16}-${s.endUtf16}`} className="rounded bg-pink-soft px-0.5 text-ink-strong">
        {text.slice(s.startUtf16, s.endUtf16)}
      </mark>,
    );
    at = s.endUtf16;
  }
  parts.push(text.slice(at));
  return <p className="whitespace-pre-wrap break-words text-sm text-ink">{parts}</p>;
}

export default function DetectorPage() {
  const router = useRouter();
  const [content, setContent] = useState("");
  const [checkedText, setCheckedText] = useState("");
  const [namesToHide, setNamesToHide] = useState("");
  const [deepConsent, setDeepConsent] = useState(false);
  const [redaction, setRedaction] = useState<RedactPreviewOut | null>(null);

  const [screenshotFile, setScreenshotFile] = useState<File | null>(null);
  const [ocrConsent, setOcrConsent] = useState(false);
  const [extractedText, setExtractedText] = useState<string | null>(null);
  const [ocrProgress, setOcrProgress] = useState<{ stage: OcrStage; pct: number } | null>(null);

  const [modelState, setModelState] = useState<ModelState>("loading");
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [device, setDevice] = useState<DeviceDetectResult | null>(null);
  const [result, setResult] = useState<ThreatAnalysisResult | null>(null);

  // Crisis wording comes from the reviewed templates (backend content pack), never inline.
  const { locale, t } = useLocale();
  const [packs, setPacks] = useState<{ own: TemplatePack; en: TemplatePack } | null>(null);
  useEffect(() => {
    Promise.all([loadTemplates(locale), loadTemplates("en")])
      .then(([own, en]) => setPacks({ own, en }))
      .catch(() => setPacks(null));
  }, [locale]);
  const say = (key: string, fallback: string) =>
    (packs && templateText(packs.own, packs.en, "danger", key)?.text) || fallback;

  // Fetch and verify the model early so the first check is instant (and works offline later).
  useEffect(() => {
    let active = true;
    getStage1Model().then((m) => active && setModelState(m ? "ready" : "basic"));
    return () => {
      active = false;
    };
  }, []);

  function editText(value: string) {
    setContent(value);
    setRedaction(null);
    setDeepConsent(false);
  }

  async function handleQuickCheck(e: React.FormEvent) {
    e.preventDefault();
    await runQuickCheck(content);
  }

  async function runQuickCheck(input: string) {
    const text = input.slice(0, MAX_CHARS);
    if (!text.trim()) return;
    setLoading(true);
    setNotice(null);
    try {
      const r = await checkOnDevice(text);
      setModelState(r.sourcesUsed.includes("stage1") ? "ready" : "basic");
      setDevice(r);
      setCheckedText(text);
      setResult(mapDeviceResultToUi(r));
    } catch {
      setNotice(t("det.checkFailed"));
    } finally {
      setLoading(false);
    }
  }

  function handleSaveAsEvidence() {
    if (!device || !result) return;
    stashEvidenceDraft(checkedText, device.categories, result.severity);
    router.push("/dashboard/evidence");
  }

  const names = () =>
    namesToHide
      .split(",")
      .map((n) => n.trim())
      .filter(Boolean);

  async function handleRedactPreview() {
    if (!content.trim()) return;
    setLoading(true);
    setNotice(null);
    try {
      setRedaction(await redactPreview({ text: content.slice(0, MAX_CHARS), names_to_hide: names() }));
    } catch (err) {
      setNotice(err instanceof ApiError ? err.message : t("det.deepOffline"));
    } finally {
      setLoading(false);
    }
  }

  async function handleDeepAnalyze() {
    if (!content.trim() || !deepConsent || !redaction) return;
    setLoading(true);
    setNotice(null);
    try {
      setDevice(null);
      setResult(
        await analyzeDeepThreat({ text: content.slice(0, MAX_CHARS), consent: true, names_to_hide: names() }),
      );
    } catch (err) {
      setNotice(err instanceof Error ? err.message : t("det.deepFailed"));
    } finally {
      setLoading(false);
    }
  }

  const OCR_PROBLEMS: Record<string, string> = {
    unsupported_type: t("det.ocr.unsupported"),
    too_small: t("det.ocr.tooSmall"),
    unreadable_image: t("det.ocr.unreadable"),
    engine_failed: t("det.ocr.engineFailed"),
  };

  // Reads the screenshot on this device: the image never leaves the browser.
  async function handleReadOnDevice() {
    if (!screenshotFile) return;
    setLoading(true);
    setNotice(null);
    setOcrProgress({ stage: "loading", pct: 0 });
    try {
      const text = await readScreenshotOnDevice(screenshotFile, (stage, p) =>
        setOcrProgress({ stage, pct: Math.round(p * 100) }),
      );
      setExtractedText(text);
      if (!text) setNotice(t("det.ocr.noText"));
    } catch (err) {
      setNotice(OCR_PROBLEMS[err instanceof OcrError ? err.problem : "engine_failed"]);
    } finally {
      setOcrProgress(null);
      setLoading(false);
    }
  }

  async function handleCheckExtracted() {
    if (!extractedText?.trim()) return;
    editText(extractedText);
    await runQuickCheck(extractedText);
  }

  async function handleExtractScreenshot() {
    if (!screenshotFile || !ocrConsent) return;
    setLoading(true);
    setNotice(null);
    try {
      const ocr = await analyzeScreenshotOcr({ file: screenshotFile, consentSendImage: true, runAnalysis: false });
      setExtractedText(ocr.extracted_text);
      if (ocr.extracted_text.trim()) editText(ocr.extracted_text);
      else setNotice(t("det.ocr.noText"));
    } catch (err) {
      setNotice(err instanceof ApiError ? err.message : t("det.ocr.failed"));
    } finally {
      setLoading(false);
    }
  }

  async function handleConfirmOcrAnalyze() {
    if (!screenshotFile || !ocrConsent || !extractedText?.trim()) return;
    setLoading(true);
    setNotice(null);
    try {
      const ocr = await analyzeScreenshotOcr({
        file: screenshotFile,
        consentSendImage: true,
        runAnalysis: true,
        confirmedText: extractedText,
      });
      if (ocr.analysis) {
        setDevice(null);
        setResult(mapDetectResultToUi(ocr.analysis));
      }
    } catch (err) {
      setNotice(err instanceof ApiError ? err.message : t("det.ocr.failed"));
    } finally {
      setLoading(false);
    }
  }

  const danger = device?.dangerLevel ?? (result?.needsCare ? "urgent" : "none");

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <Badge tone="emerald">
          <ShieldCheck size={12} /> {t("det.badge")}
        </Badge>
        <h1 className="mt-2 text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
          {t("det.title")}
        </h1>
        <p className="mt-2 max-w-2xl text-[15px] text-ink-muted sm:text-base">{t("det.subtitle")}</p>
      </div>

      {notice && (
        <div role="status" className="rounded-xl border border-line bg-white px-4 py-3 text-sm text-ink-strong">
          {notice}
        </div>
      )}

      <Card className="space-y-4">
        <form onSubmit={handleQuickCheck} className="space-y-4">
          <label className="block space-y-1.5">
            <span className="block text-sm font-semibold text-ink-strong">{t("det.message")}</span>
            <textarea
              rows={5}
              maxLength={MAX_CHARS}
              value={content}
              onChange={(e) => editText(e.target.value)}
              placeholder={t("det.placeholder")}
              className="w-full rounded-xl border border-line-strong bg-white p-3.5 text-base text-ink-strong placeholder:text-ink-faint focus:border-emerald focus:outline-none focus:ring-2 focus:ring-emerald/20"
            />
          </label>

          <div className="flex flex-wrap items-center gap-3">
            <Button type="submit" variant="primary" disabled={loading || !content.trim()}>
              <Sparkles size={16} aria-hidden="true" />
              {loading ? t("det.checking") : t("det.quickCheck")}
            </Button>
            <span className="text-xs text-ink-muted" data-testid="model-state">
              {modelState === "loading"
                ? t("det.preparing")
                : modelState === "ready"
                  ? t("det.worksOffline")
                  : t("det.basicCheck")}
            </span>
          </div>
        </form>
      </Card>

      {danger === "urgent" && (
        <section
          role="alert"
          className="space-y-3 rounded-2xl border border-danger/25 bg-danger-soft p-4 sm:p-5"
        >
          <div className="flex items-start gap-2.5">
            <AlertTriangle size={20} className="mt-0.5 shrink-0 text-danger" aria-hidden="true" />
            <div>
              <h2 className="text-base font-bold text-danger">{say("protocol_title", "Your safety comes first.")}</h2>
              <p className="mt-1 text-sm text-ink-strong">
                {device?.dangerReasons.includes("self_harm_cue")
                  ? say("self_harm_support", "You deserve support right now. You are not alone.")
                  : say("trusted_person", "If you can, contact a trusted person now.")}
              </p>
            </div>
          </div>
          <HelplineStrip tone="urgent" />
        </section>
      )}
      {danger === "concern" && (
        <div role="status" className="flex items-start gap-2.5 rounded-2xl border border-pink/20 bg-pink-soft p-4 text-sm text-ink-strong">
          <AlertTriangle size={18} className="mt-0.5 shrink-0 text-pink" aria-hidden="true" />
          <span>{say("concern_notice", "This message has warning signs. Keep your evidence and tell someone you trust.")}</span>
        </div>
      )}

      {result && (
        <div className="space-y-3">
          <ResultCard result={result} />
          {device && (
            <Card className="space-y-3">
              {device.spans.some((s) => s.reasonCode && s.reasonCode !== "BENIGN_BANTER") && (
                <Highlighted text={checkedText} spans={device.spans} />
              )}
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="text-xs text-ink-muted">
                  {device.sourcesUsed.includes("stage1") ? t("det.checkedHere") : t("det.basicHere")}
                  {device.provisional ? ` ${t("det.provisional")}` : ""}
                </p>
                <Button type="button" variant="secondary" size="sm" onClick={handleSaveAsEvidence}>
                  <FolderLock size={16} aria-hidden="true" />
                  {t("det.saveEvidence")}
                </Button>
              </div>
            </Card>
          )}
        </div>
      )}

      <Card title={t("det.deepTitle")} className="space-y-3">
        <p className="text-xs text-ink-muted">{t("det.deepHint")}</p>
        <label className="block space-y-1">
          <span className="block text-xs font-semibold text-ink-strong">{t("det.namesLabel")}</span>
          <input
            type="text"
            value={namesToHide}
            onChange={(e) => {
              setNamesToHide(e.target.value);
              setRedaction(null);
              setDeepConsent(false);
            }}
            placeholder={t("det.namesPlaceholder")}
            className="h-11 w-full rounded-xl border border-line-strong bg-white px-3 text-sm text-ink-strong"
          />
        </label>
        <Button type="button" variant="secondary" size="sm" disabled={loading || !content.trim()} onClick={handleRedactPreview}>
          {t("det.preview")}
        </Button>

        {redaction && (
          <>
            <div className="rounded-xl border border-emerald/25 bg-emerald-soft/40 p-3 text-xs text-ink-strong">
              <p className="font-semibold">{t("det.previewIntro")}</p>
              <p className="mt-1 whitespace-pre-wrap font-mono text-[11px]">{redaction.redacted_text}</p>
            </div>
            <label className="flex items-start gap-2 text-sm text-ink-muted">
              <input
                type="checkbox"
                checked={deepConsent}
                onChange={(e) => setDeepConsent(e.target.checked)}
                className="mt-1 accent-emerald"
              />
              <span>{t("det.deepConsent")}</span>
            </label>
            <Button
              type="button"
              variant="accent"
              size="sm"
              disabled={loading || !deepConsent}
              onClick={handleDeepAnalyze}
            >
              {t("det.runDeep")}
            </Button>
          </>
        )}
      </Card>

      <Card title={t("det.shotTitle")} className="space-y-3">
        <p className="text-xs text-ink-muted">{t("det.shotHint")}</p>
        <input
          type="file"
          accept="image/png,image/jpeg,image/webp"
          aria-label={t("det.screenshot")}
          onChange={(e) => {
            setScreenshotFile(e.target.files?.[0] ?? null);
            setExtractedText(null);
          }}
          className="block w-full rounded-xl border border-line-strong bg-cream-subtle p-2 text-xs text-ink file:mr-2.5 file:rounded-lg file:border-0 file:bg-emerald file:px-3 file:py-1.5 file:text-xs file:font-bold file:text-white"
        />
        <div className="flex flex-wrap items-center gap-3">
          <Button type="button" variant="primary" size="sm" disabled={loading || !screenshotFile} onClick={handleReadOnDevice}>
            {t("det.readText")}
          </Button>
          {ocrProgress && (
            <span role="status" className="text-xs text-ink-muted">
              {ocrProgress.stage === "loading" ? t("det.readerPreparing") : t("det.reading", { pct: ocrProgress.pct })}
            </span>
          )}
        </div>

        {extractedText !== null && (
          <>
            <textarea
              rows={4}
              aria-label={t("det.textRead")}
              value={extractedText}
              onChange={(e) => setExtractedText(e.target.value)}
              className="w-full rounded-xl border border-line-strong bg-white p-3 text-base text-ink-strong"
            />
            <Button type="button" variant="secondary" size="sm" disabled={loading || !extractedText.trim()} onClick={handleCheckExtracted}>
              {t("det.checkThis")}
            </Button>
          </>
        )}

        <details className="rounded-xl border border-line bg-cream-subtle/60 px-3 py-2">
          <summary className="cursor-pointer text-sm font-medium text-ink-strong">{t("det.serverInstead")}</summary>
          <div className="mt-3 space-y-3">
            <label className="flex items-start gap-2 text-sm text-ink-muted">
              <input
                type="checkbox"
                checked={ocrConsent}
                onChange={(e) => setOcrConsent(e.target.checked)}
                className="mt-1 accent-emerald"
              />
              <span>{t("det.ocrConsent")}</span>
            </label>
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                variant="secondary"
                size="sm"
                disabled={loading || !screenshotFile || !ocrConsent}
                onClick={handleExtractScreenshot}
              >
                {t("det.readServer")}
              </Button>
              {extractedText !== null && ocrConsent && (
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  disabled={loading || !extractedText.trim()}
                  onClick={handleConfirmOcrAnalyze}
                >
                  {t("det.checkServer")}
                </Button>
              )}
            </div>
          </div>
        </details>
      </Card>
    </div>
  );
}
