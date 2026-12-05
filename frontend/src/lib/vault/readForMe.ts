/**
 * "Read it for me" (FR-EVD-6) and case facts (AI_SPEC section 11), on the device.
 *
 * Ported from `Backend/app/ai/safety_router.py:compose_summary` and `app/ai/extract.py`. The
 * decrypted text stays in memory: it is checked with the on-device detector and only reason-code
 * sentences from the reviewed `summary` templates are shown, never the message itself (amounts
 * and deadlines are the only quoted parts, as on the server). Facts are suggestions she edits.
 */
import { checkOnDevice, type DeviceDetectResult } from "@/lib/detector";
import { REASON_SEVERITY } from "@/lib/detector/rules";
import { templateText, type TemplatePack } from "@/lib/content";

const SUMMARY_ORDER = Object.keys(REASON_SEVERITY); // same order as the backend ReasonCode enum

const PLATFORMS: Array<[string, RegExp]> = [
  ["telegram", /\btelegram\b|\bt\.me\/|\btg:\/\//i],
  ["facebook", /\bfacebook\b|\bfb\.com\b|\bmessenger\b|\bfacebook\.com\//i],
  ["instagram", /\binstagram\b|\binsta\b|\binstagram\.com\//i],
  ["tiktok", /\btiktok\b|\btiktok\.com\//i],
  ["whatsapp", /\bwhatsapp\b|\bwa\.me\//i],
  ["x", /\btwitter\b|\bx\.com\//i],
  ["youtube", /\byoutube\b|\byoutu\.be\//i],
  ["sms", /\bsms\b|\btext message\b/i],
];
const HANDLE_RE = new RegExp("(?<![\\w@])@[A-Za-z][A-Za-z0-9_]{2,31}\\b", "g");
const TME_RE = /\bt\.me\/[A-Za-z0-9_+/.-]+/gi;
const TIMESTAMP_RE =
  /\b(?:\d{4}-\d{2}-\d{2}(?:[ T]\d{1,2}:\d{2})?|\d{1,2}[/.]\d{1,2}[/.]\d{2,4}|\d{1,2}:\d{2}\s?(?:am|pm)?)\b/gi;

export interface CaseFacts {
  platform: string | null;
  senders: string[];
  amounts: string[];
  deadlines: string[];
  timestamps: string[];
}

export interface SafeSummary {
  sentences: string[];
  severity: string;
  reasonCodes: string[];
  facts: CaseFacts;
}

/** Distinct values, dropping any contained in a longer one ("24 hours" in "in 24 hours"). */
export function uniq(values: string[], limit = 10): string[] {
  const vals = [...new Set(values.map((v) => v.trim()).filter(Boolean))];
  return vals.filter((v) => !vals.some((o) => o !== v && o.toLowerCase().includes(v.toLowerCase()))).slice(0, limit);
}

export async function summarizeOnDevice(text: string, own: TemplatePack, en: TemplatePack): Promise<SafeSummary> {
  return summarize(text, await checkOnDevice(text), own, en);
}

/** Pure part: facts and template sentences from a detection result (unit-tested). */
export function summarize(text: string, r: DeviceDetectResult, own: TemplatePack, en: TemplatePack): SafeSummary {
  const slice = (s: { startUtf16: number; endUtf16: number }) => text.slice(s.startUtf16, s.endUtf16);
  const plainAmounts = r.spans.filter((s) => s.signal === "amount" && s.reasonCode === null).map(slice);
  const paidAmounts = r.spans.filter((s) => s.signal === "amount" && s.reasonCode !== null).map(slice);
  const facts: CaseFacts = {
    platform: PLATFORMS.find(([, re]) => re.test(text))?.[0] ?? null,
    senders: uniq([...(text.match(HANDLE_RE) ?? []), ...(text.match(TME_RE) ?? [])], 5),
    amounts: uniq(paidAmounts.length ? paidAmounts : plainAmounts),
    deadlines: uniq(r.spans.filter((s) => s.reasonCode === "TIME_PRESSURE").map(slice)),
    timestamps: uniq(text.match(TIMESTAMP_RE) ?? []),
  };

  const t = (key: string, params: Record<string, string> = {}) => {
    let out = templateText(own, en, "summary", key)?.text ?? "";
    for (const [k, v] of Object.entries(params)) out = out.replace(`$${k}`, v);
    return out;
  };
  const codes = SUMMARY_ORDER.filter((c) => r.reasonCodes.includes(c as never) && c !== "BENIGN_QUOTE");
  const sentences = [t("intro")];
  if (r.isQuoteOrReport) sentences.push(t("quote"));
  sentences.push(...codes.map((c) => t(`code.${c}`)));
  if (!codes.length) sentences.push(t("none"));
  if (facts.amounts.length) sentences.push(t("amounts", { amounts: facts.amounts.join(", ") }));
  if (facts.deadlines.length) sentences.push(t("deadlines", { deadlines: facts.deadlines.join(", ") }));
  return { sentences: sentences.filter(Boolean), severity: r.severity, reasonCodes: r.reasonCodes, facts };
}

/** Merge facts from several items (case facts). */
export function mergeFacts(all: CaseFacts[]): CaseFacts {
  const platforms = all.map((f) => f.platform).filter((p): p is string => Boolean(p));
  return {
    platform: platforms[0] ?? null,
    senders: uniq(all.flatMap((f) => f.senders), 10),
    amounts: uniq(all.flatMap((f) => f.amounts)),
    deadlines: uniq(all.flatMap((f) => f.deadlines)),
    timestamps: uniq(all.flatMap((f) => f.timestamps)),
  };
}

/** Plain-text block she can add to her notes and edit. */
export function factsAsNoteText(f: CaseFacts, labels: Record<keyof CaseFacts, string>): string {
  const lines: string[] = [];
  if (f.platform) lines.push(`${labels.platform}: ${f.platform}`);
  if (f.senders.length) lines.push(`${labels.senders}: ${f.senders.join(", ")}`);
  if (f.amounts.length) lines.push(`${labels.amounts}: ${f.amounts.join(", ")}`);
  if (f.deadlines.length) lines.push(`${labels.deadlines}: ${f.deadlines.join(", ")}`);
  if (f.timestamps.length) lines.push(`${labels.timestamps}: ${f.timestamps.join(", ")}`);
  return lines.join("\n");
}
