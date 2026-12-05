/**
 * Text normalization, ported from `Backend/app/ai/normalize.py` (AI_SPEC section 2).
 * Parity: `tests/unit/detector.test.ts` checks it against the backend vectors (K3).
 *
 * Every index here counts Unicode CODE POINTS, like Python strings, not UTF-16 units.
 * Each character of `norm` keeps the half-open range of `original` it came from.
 */
import { pyRegex } from "./pyRegex";

export const NORMALIZATION_VERSION = "1";

const INVISIBLE = new Set(
  [
    0x200b, 0x200c, 0x200d, 0x2060, 0xfeff, 0x00ad, 0x200e, 0x200f, 0x061c, 0x202a, 0x202b, 0x202c,
    0x202d, 0x202e, 0x2066, 0x2067, 0x2068, 0x2069,
  ].map((cp) => String.fromCodePoint(cp)),
);
const GEEZ_PUNCT: Record<string, string> = { "፡": " ", "።": "." };
const HOMOPHONE_FAMILIES: Array<[number, number]> = [
  [0x1210, 0x1200],
  [0x1280, 0x1200],
  [0x1220, 0x1230],
  [0x12d0, 0x12a0],
  [0x1340, 0x1338],
];
const FOLD: Record<string, string> = {};
for (const [base, target] of HOMOPHONE_FAMILIES) {
  for (let k = 0; k < 7; k++) FOLD[String.fromCodePoint(base + k)] = String.fromCodePoint(target + k);
}
const APOSTROPHES: Record<string, string> = {
  "’": "'",
  "‘": "'",
  "`": "'",
  "´": "'",
  "ʼ": "'",
};
const LEET: Record<string, string> = { "0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t" };
const COMBINING_RANGES: Array<[number, number]> = [
  [0x0300, 0x036f],
  [0x1ab0, 0x1aff],
  [0x1dc0, 0x1dff],
  [0x20d0, 0x20ff],
  [0xfe20, 0xfe2f],
];
// Python str.isspace(): bidi WS/B/S or category Zs.
const PY_SPACE = new Set(
  [
    0x09, 0x0a, 0x0b, 0x0c, 0x0d, 0x1c, 0x1d, 0x1e, 0x1f, 0x20, 0x85, 0xa0, 0x1680, 0x2000, 0x2001,
    0x2002, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007, 0x2008, 0x2009, 0x200a, 0x2028, 0x2029, 0x202f,
    0x205f, 0x3000,
  ].map((cp) => String.fromCodePoint(cp)),
);

const RE_LETTER = new RegExp("^\\p{L}$", "u");
const RE_ALNUM = new RegExp("^[\\p{L}\\p{N}]$", "u");
const RE_LM = new RegExp("^[\\p{L}\\p{M}]$", "u");
// Python unicodedata.combining(ch) != 0; nonspacing and enclosing marks are the close equivalent.
const RE_COMBINING = new RegExp("^[\\p{Mn}\\p{Me}]$", "u");

export function isEthiopic(ch: string): boolean {
  const cp = ch.codePointAt(0) ?? 0;
  return (
    (cp >= 0x1200 && cp <= 0x137f) ||
    (cp >= 0x1380 && cp <= 0x139f) ||
    (cp >= 0x2d80 && cp <= 0x2ddf) ||
    (cp >= 0xab00 && cp <= 0xab2f)
  );
}
export const isAlpha = (ch: string) => RE_LETTER.test(ch);
export const isAlnum = (ch: string) => RE_ALNUM.test(ch);
export const isSpace = (ch: string) => PY_SPACE.has(ch);
const isCombining = (ch: string) => RE_COMBINING.test(ch);
function isDiacritic(ch: string): boolean {
  const cp = ch.codePointAt(0) ?? 0;
  return COMBINING_RANGES.some(([lo, hi]) => cp >= lo && cp <= hi);
}
export function isWordChar(ch: string): boolean {
  return isAlnum(ch) || ch === "'" || (isEthiopic(ch) && RE_LM.test(ch));
}

export interface Token {
  text: string;
  start: number; // in norm (code points)
  end: number;
  key: string; // phonetic key (== text for non-Latin tokens)
}

export interface NormalizedText {
  original: string;
  norm: string;
  /** Code points of `norm`. */
  chars: string[];
  srcStart: number[];
  srcEnd: number[];
  tokens: Token[];
}

/** Map a half-open span of `norm` to the covering span of `original` (code points). */
export function toOriginal(nt: NormalizedText, start: number, end: number): [number, number] {
  if (!(start >= 0 && start < end && end <= nt.chars.length)) throw new RangeError("span out of range");
  return [nt.srcStart[start], nt.srcEnd[end - 1]];
}

interface U {
  ch: string;
  s: number;
  e: number;
}

const cps = (s: string) => Array.from(s);

function unitsNfc(text: string[]): U[] {
  const units: U[] = [];
  let i = 0;
  while (i < text.length) {
    let j = i + 1;
    while (j < text.length && isCombining(text[j])) j++;
    for (const ch of cps(text.slice(i, j).join("").normalize("NFC"))) units.push({ ch, s: i, e: j });
    i = j;
  }
  return units;
}

function drop(units: U[], idx: number): void {
  const [gone] = units.splice(idx, 1);
  if (idx > 0) units[idx - 1].e = Math.max(units[idx - 1].e, gone.e);
  else if (units.length) units[0].s = Math.min(units[0].s, gone.s);
}

function expand(units: U[], table: Record<string, string>): U[] {
  const out: U[] = [];
  for (const u of units) for (const c of cps(table[u.ch] ?? u.ch)) out.push({ ch: c, s: u.s, e: u.e });
  return out;
}

function recompose(units: U[]): U[] {
  const out: U[] = [];
  let i = 0;
  while (i < units.length) {
    let j = i + 1;
    while (j < units.length && isCombining(units[j].ch)) j++;
    const group = units.slice(i, j);
    const s = Math.min(...group.map((u) => u.s));
    const e = Math.max(...group.map((u) => u.e));
    for (const c of cps(group.map((u) => u.ch).join("").normalize("NFC"))) out.push({ ch: c, s, e });
    i = j;
  }
  return out;
}

function latin(units: U[]): U[] {
  const out: U[] = [];
  for (const u of units) {
    if (isEthiopic(u.ch)) {
      out.push(u);
      continue;
    }
    for (const c of cps(u.ch.toLowerCase().normalize("NFD"))) {
      if (!isDiacritic(c)) out.push({ ch: APOSTROPHES[c] ?? c, s: u.s, e: u.e });
    }
  }
  return recompose(out);
}

function leet(units: U[]): U[] {
  const n = units.length;
  let i = 0;
  while (i < n) {
    if (!isWordChar(units[i].ch)) {
      i++;
      continue;
    }
    let j = i;
    while (j < n && isWordChar(units[j].ch)) j++;
    const letters: number[] = [];
    for (let k = i; k < j; k++) if (isAlpha(units[k].ch) && !isEthiopic(units[k].ch)) letters.push(k);
    if (letters.length) {
      for (let k = letters[0] + 1; k < letters[letters.length - 1]; k++) {
        units[k].ch = LEET[units[k].ch] ?? units[k].ch;
      }
    }
    i = j;
  }
  return units;
}

function collapseRepeats(units: U[]): U[] {
  let i = 2;
  while (i < units.length) {
    const c = units[i].ch;
    if (isAlpha(c) && !isEthiopic(c) && c === units[i - 1].ch && c === units[i - 2].ch) drop(units, i);
    else i++;
  }
  return units;
}

function whitespace(units: U[]): U[] {
  for (const u of units) if (isSpace(u.ch)) u.ch = " ";
  let i = 0;
  while (i < units.length) {
    if (units[i].ch === " " && (i === 0 || units[i - 1].ch === " ")) drop(units, i);
    else i++;
  }
  if (units.length && units[units.length - 1].ch === " ") drop(units, units.length - 1);
  return units;
}

// ---- Latin-script Amharic phonetic key (data-driven variant rules) ----

export interface VariantRule {
  pattern: string;
  replace: string;
}
let variantRules: Array<[RegExp, string]> = [];

/** Install the ordered variant substitutions from the lexicon bundle (Python syntax). */
export function setVariantRules(rules: VariantRule[]): void {
  variantRules = rules.map((r) => [pyRegex(r.pattern, "gu"), r.replace.replace(/\\(\d)/g, "$$$1")]);
}

export function latinPhoneticKey(token: string): string {
  let key = token;
  for (const [re, repl] of variantRules) key = key.replace(re, repl);
  return key;
}

function tokenize(chars: string[]): Token[] {
  const out: Token[] = [];
  const n = chars.length;
  let i = 0;
  while (i < n) {
    if (!isWordChar(chars[i])) {
      i++;
      continue;
    }
    let j = i;
    while (j < n && isWordChar(chars[j])) j++;
    const word = chars.slice(i, j);
    let a = 0;
    let b = word.length;
    while (a < b && word[a] === "'") a++;
    while (b > a && word[b - 1] === "'") b--;
    if (b > a) {
      const text = word.slice(a, b).join("");
      const isLatin = word.slice(a, b).some((c) => c >= "a" && c <= "z");
      out.push({ text, start: i + a, end: i + b, key: isLatin ? latinPhoneticKey(text) : text });
    }
    i = j;
  }
  return out;
}

export function normalize(text: string): NormalizedText {
  let units = unitsNfc(cps(text));
  for (let idx = units.length - 1; idx >= 0; idx--) if (INVISIBLE.has(units[idx].ch)) drop(units, idx);
  units = expand(units, GEEZ_PUNCT);
  units = expand(units, FOLD);
  units = latin(units);
  units = leet(units);
  units = collapseRepeats(units);
  units = whitespace(units);
  const chars = units.map((u) => u.ch);
  return {
    original: text,
    norm: chars.join(""),
    chars,
    srcStart: units.map((u) => u.s),
    srcEnd: units.map((u) => u.e),
    tokens: tokenize(chars),
  };
}
