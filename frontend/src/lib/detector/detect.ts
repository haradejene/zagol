/**
 * On-device detection: normalize -> language ID -> rules -> Stage 1 -> fusion, ported from
 * `Backend/app/ai/{detect,fusion,danger}.py` (rules + Stage 1 only; Stage 2 is the consented
 * server deep check). Pure and in memory: nothing here stores or sends the text.
 */
import { NORMALIZATION_VERSION, normalize } from "./normalize";
import {
  applyRules,
  CATEGORIES,
  identify,
  round,
  SEVERITIES,
  type Lexicon,
  type ReasonCode,
  type RuleResult,
  type SeverityLabel,
} from "./rules";
import type { Stage1Model, Stage1Result } from "./stage1";

const W_RULES = 0.35;
const W_STAGE1 = 0.3;
const ABSTAIN_BELOW = 0.35;
const HIGH_PROB = 0.8;
const SEVERE_CATS = new Set(["sextortion", "threat", "doxxing_threat"]);

export interface SpanOut {
  /** Code-point offsets in the original text (parity with the backend). */
  start: number;
  end: number;
  /** UTF-16 offsets for highlighting in JS strings. */
  startUtf16: number;
  endUtf16: number;
  reasonCode: ReasonCode | null;
  signal: string | null;
}

export type DangerLevel = "none" | "concern" | "urgent";

export interface DeviceDetectResult {
  categories: Record<string, number>;
  severity: SeverityLabel;
  confidence: number;
  reasonCodes: ReasonCode[];
  spans: SpanOut[];
  language: string;
  script: string;
  isQuoteOrReport: boolean;
  needsCare: boolean;
  abstain: boolean;
  sourcesUsed: Array<"rules" | "stage1">;
  modelVersions: Record<string, string>;
  danger: { selfHarm: boolean; imminentViolence: boolean } | null;
  dangerLevel: DangerLevel;
  dangerReasons: string[];
  /** Unreviewed lexicon or a draft model: the UI says results are provisional. */
  provisional: boolean;
}

function stage1Severity(s1: Stage1Result): number {
  let sev = 0;
  for (const cat of s1.flagged) {
    const p = s1.probabilities[cat];
    const level = SEVERE_CATS.has(cat) && p >= HIGH_PROB ? 3 : p >= 0.5 ? 2 : 1;
    sev = Math.max(sev, level);
  }
  return sev;
}
const downgrade = (s: number) => (s > 1 ? s - 1 : s);

/** AI_SPEC section 14 (rule part): any self-harm cue is urgent; prefer false alarms. */
export function assessDanger(codes: ReadonlySet<string>): { level: DangerLevel; reasons: string[] } {
  const urgent: string[] = [];
  const concern: string[] = [];
  const specifics = codes.has("KNOWS_LOCATION") || codes.has("KNOWS_ROUTINE") || codes.has("WEAPON_MENTION");
  if (codes.has("SELF_HARM_SIGNAL")) urgent.push("self_harm_cue");
  if (codes.has("VIOLENCE_THREAT")) {
    if (specifics) urgent.push("violence_with_specifics");
    else if (codes.has("TIME_PRESSURE")) urgent.push("violence_with_deadline");
    else concern.push("violence_threat");
  }
  if ((codes.has("KNOWS_LOCATION") || codes.has("KNOWS_ROUTINE")) && !urgent.length) {
    concern.push("knows_location_or_routine");
  }
  if (codes.has("WEAPON_MENTION") && !urgent.length) concern.push("weapon_mention");
  if (urgent.length) return { level: "urgent", reasons: urgent };
  if (concern.length) return { level: "concern", reasons: concern };
  return { level: "none", reasons: [] };
}

function cpToUtf16(text: string): number[] {
  const out: number[] = [];
  let u = 0;
  for (const ch of text) {
    out.push(u);
    u += ch.length;
  }
  out.push(u);
  return out;
}

export function fuse(
  text: string,
  rules: RuleResult,
  s1: Stage1Result | null,
  lid: { lang: string; script: string },
  versions: Record<string, string>,
): Omit<DeviceDetectResult, "provisional"> {
  const wTotal = W_RULES + (s1 ? W_STAGE1 : 0);
  const cats: Record<string, number> = {};
  for (const cat of CATEGORIES) {
    let total = W_RULES * (rules.categories[cat] ?? 0);
    if (s1) total += W_STAGE1 * (s1.probabilities[cat] ?? 0);
    cats[cat] = total / wTotal;
  }
  const rSev = rules.severity;
  let s1Sev = s1 ? stage1Severity(s1) : 0;
  if (rules.isQuote) s1Sev = downgrade(s1Sev);
  const severity = Math.max(rSev, s1Sev);

  let top: string = CATEGORIES[0];
  for (const c of CATEGORIES) if (cats[c] > cats[top]) top = c;
  const scores = [rules.categories[top] ?? 0];
  if (s1) scores.push(s1.probabilities[top] ?? 0);
  const agree = 1 - (Math.max(...scores) - Math.min(...scores));
  const harmful = severity > 0 || cats[top] >= 0.5;
  const evidence = harmful ? Math.max(...scores) : 1 - Math.max(...scores);
  let confidence = evidence * (0.5 + 0.5 * agree);
  if (severity === 4 && scores.length > 1) confidence = Math.min(confidence, ...scores);
  confidence = round(Math.min(Math.max(confidence, 0), 1));

  const codes = new Set<string>(rules.reasonCodes);
  const selfHarm = codes.has("SELF_HARM_SIGNAL");
  const danger = selfHarm
    ? {
        selfHarm: true,
        imminentViolence:
          severity === 4 &&
          ["VIOLENCE_THREAT", "WEAPON_MENTION", "KNOWS_LOCATION"].some((c) => rules.strongCodes.has(c as ReasonCode)),
      }
    : null;
  const { level, reasons } = assessDanger(codes);
  const map = cpToUtf16(text);
  return {
    categories: Object.fromEntries(
      Object.entries(cats)
        .filter(([, v]) => v >= 0.01)
        .map(([k, v]) => [k, round(v)]),
    ),
    severity: SEVERITIES[severity],
    confidence,
    reasonCodes: rules.reasonCodes,
    spans: rules.spans.map((s) => ({
      start: s.start,
      end: s.end,
      startUtf16: map[s.start],
      endUtf16: map[s.end],
      reasonCode: s.reasonCode,
      signal: s.signal,
    })),
    language: lid.lang,
    script: lid.script,
    isQuoteOrReport: rules.isQuote,
    needsCare: severity === 4,
    abstain: confidence < ABSTAIN_BELOW && rules.strongCodes.size === 0 && severity !== 4,
    sourcesUsed: s1 ? ["rules", "stage1"] : ["rules"],
    modelVersions: versions,
    danger,
    dangerLevel: level,
    dangerReasons: reasons,
  };
}

/** Runs the whole pipeline. `model` null = rules only (sourcesUsed says so). */
export function detectOnDevice(text: string, lex: Lexicon, model: Stage1Model | null): DeviceDetectResult {
  const nt = normalize(text);
  const lid = identify(nt, lex);
  const rules = applyRules(nt, lid, lex);
  const versions: Record<string, string> = { normalization: NORMALIZATION_VERSION, lexicon: lex.version };
  let s1: Stage1Result | null = null;
  if (model) {
    s1 = model.predict(nt.norm, new Set(rules.reasonCodes));
    versions.stage1 = model.version;
  }
  return { ...fuse(text, rules, s1, lid, versions), provisional: lex.unreviewed || Boolean(model?.draft) };
}
