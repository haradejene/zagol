import type {
  BackendLang,
  DeepDetectResultModel,
  DetectResultModel,
  PileOnIn,
  PileOnOut,
  RedactPreviewOut,
  ScreenshotDetectOut,
  ThreatAnalysisResult,
} from "@/types";
import type { DeviceDetectResult } from "@/lib/detector";
import { apiRequest } from "./client";
import { asSeverity } from "./narrow";

export interface ThreatCheckPayload {
  text: string;
}

export interface DeepCheckPayload {
  text: string;
  consent: boolean;
  names_to_hide?: string[];
  lang?: BackendLang;
}

/** Locale keys (`det.reason.*`); the result card translates them. Server text passes through as is. */
const REASON_LABELS: Record<string, string> = Object.fromEntries(
  [
    "PAYMENT_DEMAND",
    "PHOTO_EXPOSURE_THREAT",
    "TIME_PRESSURE",
    "VIOLENCE_THREAT",
    "WEAPON_MENTION",
    "SEXUAL_COERCION",
    "KNOWS_LOCATION",
    "KNOWS_ROUTINE",
    "DOXXING_REVEAL",
    "STALKING_SIGNAL",
    "REPEATED_CONTACT",
    "INSULT_GENDERED",
    "SEXUAL_HARASSMENT",
    "IMPERSONATION_CLAIM",
    "SELF_HARM_SIGNAL",
    "BENIGN_QUOTE",
    "BENIGN_BANTER",
  ].map((code) => [code, `det.reason.${code}`]),
);

function formatTopCategory(categories: Record<string, number>): string {
  const entries = Object.entries(categories).sort((a, b) => b[1] - a[1]);
  if (entries.length === 0 || entries[0][1] <= 0) {
    return "det.cat.safety_check";
  }
  return `det.cat.${entries[0][0]}`;
}

function defaultActionsForSeverity(severity: string): string[] {
  if (severity === "critical" || severity === "high") {
    return [
      "det.action.noPay",
      "det.action.preserve",
      "det.action.hashPhotos",
      "det.action.contacts",
    ];
  }
  if (severity === "medium") {
    return [
      "det.action.saveScreenshots",
      "det.action.tighten",
    ];
  }
  return ["det.action.noEscalation"];
}

export function mapDetectResultToUi(
  res: DetectResultModel | DeepDetectResultModel,
): ThreatAnalysisResult {
  const isDeep = "explanation" in res;
  const indicators = isDeep
    ? res.explanation.reasons
    : res.reason_codes.map((code) => REASON_LABELS[code] ?? code.replace(/_/g, " "));

  const recommendedActions = isDeep
    ? [res.explanation.guidance, ...(res.explanation.core_safety ? [res.explanation.core_safety] : [])]
    : defaultActionsForSeverity(res.severity);

  const urgentWarning = isDeep
    ? (res.explanation.danger_protocol ??
      res.explanation.code_red ??
      res.explanation.needs_care_notice ??
      undefined)
    : res.needs_care
      ? "det.criticalWarning"
      : undefined;

  return {
    severity: asSeverity(res.severity),
    score: Math.round(res.confidence * 100),
    category: formatTopCategory(res.categories),
    indicators:
      indicators.length > 0
        ? indicators
        : ["det.analyzedServer"],
    recommendedActions,
    urgentWarning,
    reasonCodes: res.reason_codes,
    language: res.language,
    script: res.script,
    needsCare: res.needs_care,
    abstain: res.abstain,
    degraded: isDeep ? res.degraded : false,
    sourcesUsed: res.sources_used,
    explanation: isDeep ? res.explanation : undefined,
  };
}

/** On-device quick check (F3): same card as the server result, sources stated plainly. */
export function mapDeviceResultToUi(res: DeviceDetectResult): ThreatAnalysisResult {
  const indicators = res.reasonCodes
    .filter((code) => code !== "BENIGN_BANTER" || res.reasonCodes.length === 1)
    .map((code) => REASON_LABELS[code] ?? code.replace(/_/g, " "));
  return {
    severity: asSeverity(res.severity),
    score: Math.round(res.confidence * 100),
    category: formatTopCategory(res.categories),
    indicators: indicators.length > 0 ? indicators : ["det.noSigns"],
    recommendedActions: defaultActionsForSeverity(res.severity),
    urgentWarning: res.needsCare
      ? "det.criticalWarning"
      : undefined,
    reasonCodes: res.reasonCodes,
    language: res.language,
    script: res.script,
    needsCare: res.needsCare,
    abstain: res.abstain,
    degraded: false,
    sourcesUsed: res.sourcesUsed,
  };
}

export async function analyzeThreat(
  payload: ThreatCheckPayload,
): Promise<ThreatAnalysisResult> {
  const res = await apiRequest<DetectResultModel>("/detect", {
    method: "POST",
    body: JSON.stringify({ text: payload.text }),
  });
  return mapDetectResultToUi(res);
}

export async function redactPreview(payload: {
  text: string;
  names_to_hide?: string[];
}): Promise<RedactPreviewOut> {
  return apiRequest<RedactPreviewOut>("/detect/redact-preview", {
    method: "POST",
    body: JSON.stringify({
      text: payload.text,
      names_to_hide: payload.names_to_hide ?? [],
    }),
  });
}

export async function analyzeDeepThreat(
  payload: DeepCheckPayload,
): Promise<ThreatAnalysisResult> {
  const res = await apiRequest<DeepDetectResultModel>("/detect/deep", {
    method: "POST",
    body: JSON.stringify({
      text: payload.text,
      consent: payload.consent,
      names_to_hide: payload.names_to_hide ?? [],
      ...(payload.lang ? { lang: payload.lang } : {}),
    }),
  });
  return mapDetectResultToUi(res);
}

export async function analyzeScreenshotOcr(options: {
  file: File | Blob;
  consentSendImage: boolean;
  runAnalysis?: boolean;
  confirmedText?: string;
  lang?: BackendLang;
}): Promise<ScreenshotDetectOut> {
  const form = new FormData();
  form.append("file", options.file);
  form.append("consent_send_image", options.consentSendImage ? "true" : "false");
  form.append("run_analysis", options.runAnalysis === false ? "false" : "true");
  if (options.confirmedText !== undefined) {
    form.append("confirmed_text", options.confirmedText);
  }
  if (options.lang) {
    form.append("lang", options.lang);
  }
  return apiRequest<ScreenshotDetectOut>("/detect/screenshot", {
    method: "POST",
    body: form,
  });
}

export async function fetchStage1Manifest(): Promise<{
  manifest: string;
  signature: string;
  key_id: string;
}> {
  return apiRequest("/models/stage1/manifest");
}

/** Groups and ranks up to 500 comments so she does not have to read them. */
export async function detectPileOn(payload: PileOnIn): Promise<PileOnOut> {
  return apiRequest<PileOnOut>("/detect/pileon", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
