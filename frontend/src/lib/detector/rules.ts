/**
 * Lexicon, language ID and rule engine, ported from `Backend/app/ai/{lexicon,langid,rules}.py`.
 * The lexicon is the approved (prod) set exported by `Backend/scripts/export_client_vectors.py`
 * and synced into `public/content/lexicon.json`.
 */
import { pyRegex } from "./pyRegex";
import {
  isAlpha,
  isEthiopic,
  latinPhoneticKey,
  normalize,
  setVariantRules,
  toOriginal,
  type NormalizedText,
  type VariantRule,
} from "./normalize";

export const REASON_SEVERITY = {
  PAYMENT_DEMAND: 2,
  PHOTO_EXPOSURE_THREAT: 3,
  TIME_PRESSURE: 1,
  VIOLENCE_THREAT: 3,
  WEAPON_MENTION: 2,
  SEXUAL_COERCION: 3,
  KNOWS_LOCATION: 3,
  KNOWS_ROUTINE: 3,
  DOXXING_REVEAL: 3,
  STALKING_SIGNAL: 2,
  REPEATED_CONTACT: 1,
  INSULT_GENDERED: 1,
  SEXUAL_HARASSMENT: 2,
  IMPERSONATION_CLAIM: 2,
  SELF_HARM_SIGNAL: 4,
  BENIGN_QUOTE: 0,
  BENIGN_BANTER: 0,
} as const;
export type ReasonCode = keyof typeof REASON_SEVERITY;
export const SEVERITIES = ["none", "low", "medium", "high", "critical"] as const;
export type SeverityLabel = (typeof SEVERITIES)[number];
export const CATEGORIES = [
  "sextortion",
  "threat",
  "harassment",
  "doxxing_threat",
  "stalking",
  "impersonation",
] as const;

// ---------------- Lexicon ----------------

export interface LexiconEntryJson {
  id: string;
  language: string;
  kind: "regex" | "phrase" | "token";
  pattern: string;
  categories: string[];
  reason_code: ReasonCode | null;
  signal: string | null;
  weight: number;
}

export interface LexiconJson {
  lexicon_version: string;
  normalization_version: string;
  unreviewed: boolean;
  entries: LexiconEntryJson[];
  variants: VariantRule[];
  function_words: Record<string, string[]>;
}

interface Entry extends LexiconEntryJson {
  regex: RegExp | null;
  phrase: string[];
  keys: string[];
}

export interface Lexicon {
  version: string;
  unreviewed: boolean;
  entries: Entry[];
  functionWords: Record<string, Set<string>>;
}

export function compileLexicon(data: LexiconJson): Lexicon {
  // Variant rules first: phrase keys and token keys depend on them.
  setVariantRules(data.variants);
  const entries = data.entries.map((e): Entry => {
    if (e.kind === "regex") return { ...e, regex: pyRegex(e.pattern, "gu"), phrase: [], keys: [] };
    const phrase = normalize(e.pattern).tokens.map((t) => t.text);
    if (phrase.length === 0) throw new Error(`${e.id}: pattern has no tokens after normalization`);
    return { ...e, regex: null, phrase, keys: phrase.map(latinPhoneticKey) };
  });
  return {
    version: data.lexicon_version,
    unreviewed: data.unreviewed,
    entries,
    functionWords: Object.fromEntries(
      Object.entries(data.function_words).map(([lang, words]) => [lang, new Set(words)]),
    ),
  };
}

// ---------------- Language ID (no trained model: same as the backend detector) ----------------

const TIGRINYA_FIRST = 0x1250;
const TIGRINYA_LAST = 0x125d;
const SCRIPT_MAJORITY = 0.85;
const WIDEN_BELOW = 0.7;
const ETHIOPIC_LANGS = ["am", "ti"];
const LATIN_LANGS = ["en", "om", "am-Latn"];

export interface LangId {
  script: "ethiopic" | "latin" | "mixed" | "none";
  lang: string;
  mixed: boolean;
  confidence: number;
  candidates: Set<string>;
}

function detectScript(chars: string[]): [LangId["script"], number, number] {
  let eth = 0;
  let lat = 0;
  for (const c of chars) {
    if (isEthiopic(c) && isAlpha(c)) eth++;
    else if (c >= "a" && c <= "z") lat++;
  }
  const total = eth + lat;
  if (total === 0) return ["none", 0, 0];
  if (eth / total >= SCRIPT_MAJORITY) return ["ethiopic", eth, lat];
  if (lat / total >= SCRIPT_MAJORITY) return ["latin", eth, lat];
  return ["mixed", eth, lat];
}

function ethiopicLang(chars: string[]): [string, number] {
  const cue = chars.some((c) => {
    const cp = c.codePointAt(0) ?? 0;
    return cp >= TIGRINYA_FIRST && cp <= TIGRINYA_LAST;
  });
  return cue ? ["ti", 0.6] : ["am", 0.55];
}

function latinLang(nt: NormalizedText, lex: Lexicon): [string, number] {
  const words = nt.tokens.map((t) => t.text).filter((w) => Array.from(w).some((c) => c >= "a" && c <= "z"));
  if (words.length === 0) return ["unknown", 0];
  let best: string | null = null;
  let bestRate = -1;
  for (const lang of LATIN_LANGS) {
    const list = lex.functionWords[lang];
    if (!list || list.size === 0) continue;
    const rate = words.filter((w) => list.has(w)).length / words.length;
    if (rate > bestRate) {
      best = lang;
      bestRate = rate;
    }
  }
  if (best !== null && bestRate >= 0.15 && words.length >= 3) {
    return [best, Math.min(0.95, 0.55 + bestRate)];
  }
  return ["unknown", 0.3];
}

export function identify(nt: NormalizedText, lex: Lexicon): LangId {
  const [script, eth, lat] = detectScript(nt.chars);
  if (script === "none") {
    return { script, lang: "unknown", mixed: false, confidence: 0, candidates: new Set([...ETHIOPIC_LANGS, ...LATIN_LANGS]) };
  }
  if (script === "ethiopic") {
    const [lang, conf] = ethiopicLang(nt.chars);
    return { script, lang, mixed: false, confidence: conf, candidates: new Set(conf >= WIDEN_BELOW ? [lang] : ETHIOPIC_LANGS) };
  }
  if (script === "latin") {
    const [lang, conf] = latinLang(nt, lex);
    const narrow = conf >= WIDEN_BELOW && lang !== "unknown";
    return { script, lang, mixed: false, confidence: conf, candidates: new Set(narrow ? [lang] : LATIN_LANGS) };
  }
  const [eLang, eConf] = ethiopicLang(nt.chars);
  const [lLang, lConf] = latinLang(nt, lex);
  const [lang, conf] = eth >= lat ? [eLang, eConf] : [lLang, lConf];
  return { script, lang, mixed: true, confidence: Math.min(conf, 0.6), candidates: new Set([...ETHIOPIC_LANGS, ...LATIN_LANGS]) };
}

// ---------------- Rules ----------------

const STRONG = 0.5;
const QUOTE_FACTOR = 0.7;
const COMBO_FLOOR = 0.9;

export interface RuleSpan {
  start: number; // in the ORIGINAL text, code points
  end: number;
  reasonCode: ReasonCode | null;
  entryId: string;
  signal: string | null;
}

export interface RuleResult {
  categories: Record<string, number>;
  reasonCodes: ReasonCode[];
  spans: RuleSpan[];
  severity: number; // 0..4, see SEVERITIES
  isQuote: boolean;
  signals: string[];
  combos: string[];
  strongCodes: Set<ReasonCode>;
  lexiconVersion: string;
  unreviewed: boolean;
}

interface Hit {
  entry: Entry;
  start: number; // in norm, code points
  end: number;
}

/** Python round(x, n) for the non-negative scores used here. */
export const round = (x: number, n = 4) => {
  const f = 10 ** n;
  return Math.round(x * f) / f;
};

/** UTF-16 offset -> code-point offset table for one string. */
function cpIndex(s: string): Map<number, number> {
  const map = new Map<number, number>();
  let cp = 0;
  for (let i = 0; i < s.length; ) {
    map.set(i, cp);
    i += (s.codePointAt(i) ?? 0) > 0xffff ? 2 : 1;
    cp++;
  }
  map.set(s.length, cp);
  return map;
}

function match(entry: Entry, nt: NormalizedText, idx: Map<number, number>): Hit[] {
  if (entry.regex) {
    const hits: Hit[] = [];
    entry.regex.lastIndex = 0;
    for (const m of nt.norm.matchAll(entry.regex)) {
      const s = idx.get(m.index ?? 0) ?? 0;
      const e = idx.get((m.index ?? 0) + m[0].length) ?? 0;
      if (e > s) hits.push({ entry, start: s, end: e });
    }
    return hits;
  }
  const n = entry.phrase.length;
  const toks = nt.tokens;
  const hits: Hit[] = [];
  for (let i = 0; i + n <= toks.length; i++) {
    const window = toks.slice(i, i + n);
    if (window.every((t, k) => t.text === entry.phrase[k] || t.key === entry.keys[k])) {
      hits.push({ entry, start: window[0].start, end: window[n - 1].end });
    }
  }
  return hits;
}

function combine(weights: Map<ReasonCode, number>, catScores: Record<string, number>) {
  const strong = new Set([...weights].filter(([, w]) => w >= STRONG).map(([c]) => c));
  let cats: Record<string, number> = { ...catScores };
  let severity = Math.max(0, ...[...strong].map((c) => REASON_SEVERITY[c]));
  const combos: string[] = [];
  if (strong.has("PAYMENT_DEMAND") && strong.has("PHOTO_EXPOSURE_THREAT")) {
    cats.sextortion = Math.max(cats.sextortion ?? 0, COMBO_FLOOR);
    severity = Math.max(severity, 3);
    combos.push("payment+exposure");
    if (strong.has("TIME_PRESSURE")) {
      severity = 4;
      combos.push("payment+exposure+deadline");
    }
  }
  if (
    strong.has("VIOLENCE_THREAT") &&
    (strong.has("KNOWS_LOCATION") || strong.has("KNOWS_ROUTINE") || strong.has("WEAPON_MENTION"))
  ) {
    cats.threat = Math.max(cats.threat ?? 0, COMBO_FLOOR);
    severity = 4;
    combos.push("violence+specifics");
  }
  const isQuote = strong.has("BENIGN_QUOTE");
  const hasHarm = [...weights.keys()].some((c) => c !== "BENIGN_QUOTE" && c !== "BENIGN_BANTER");
  if (isQuote && hasHarm) {
    cats = Object.fromEntries(Object.entries(cats).map(([k, v]) => [k, v * QUOTE_FACTOR]));
    severity = Math.max(Math.max(severity - 1, 0), 1);
    combos.push("quote-lowered");
  }
  return { cats, severity, isQuote, combos, strong };
}

export function applyRules(nt: NormalizedText, lid: LangId, lex: Lexicon): RuleResult {
  const idx = cpIndex(nt.norm);
  let hits: Hit[] = [];
  for (const e of lex.entries) {
    if (e.language === "*" || lid.candidates.has(e.language)) hits.push(...match(e, nt, idx));
  }
  const phones = hits.filter((h) => h.entry.signal === "phone_et").map((h) => [h.start, h.end]);
  hits = hits.filter(
    (h) =>
      !(h.entry.signal === "amount" && h.entry.reason_code === null && phones.some(([s, e]) => h.start < e && s < h.end)),
  );
  hits.sort((a, b) => a.start - b.start || b.end - a.end || (a.entry.id < b.entry.id ? -1 : a.entry.id > b.entry.id ? 1 : 0));

  const weights = new Map<ReasonCode, number>();
  const misses: Record<string, number> = {};
  const spans: RuleSpan[] = [];
  const seen = new Set<string>();
  const order: ReasonCode[] = [];
  const signals: string[] = [];
  for (const h of hits) {
    const e = h.entry;
    if (e.reason_code !== null) {
      if (!weights.has(e.reason_code)) order.push(e.reason_code);
      weights.set(e.reason_code, Math.max(weights.get(e.reason_code) ?? 0, e.weight));
      for (const cat of e.categories) misses[cat] = (misses[cat] ?? 1) * (1 - e.weight);
    }
    if (e.signal !== null && !signals.includes(e.signal)) signals.push(e.signal);
    const [s, t] = toOriginal(nt, h.start, h.end);
    const key = `${s}:${t}:${e.id}`;
    if (!seen.has(key)) {
      seen.add(key);
      spans.push({ start: s, end: t, reasonCode: e.reason_code, entryId: e.id, signal: e.signal });
    }
  }
  const catScores = Object.fromEntries(Object.entries(misses).map(([c, m]) => [c, round(1 - m)]));
  const { cats, severity, isQuote, combos, strong } = combine(weights, catScores);
  return {
    categories: Object.fromEntries(
      Object.entries(cats)
        .filter(([, v]) => v > 0)
        .map(([k, v]) => [k, round(v)]),
    ),
    reasonCodes: order,
    spans,
    severity,
    isQuote,
    signals,
    combos,
    strongCodes: strong,
    lexiconVersion: lex.version,
    unreviewed: lex.unreviewed,
  };
}
