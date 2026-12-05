/**
 * Compile a lexicon pattern written in Python `re` syntax into an equivalent JS RegExp.
 *
 * Python 3 `str` patterns are Unicode-aware: `\w` is `isalnum() or "_"`, `\d` is category Nd,
 * and `\b` is a boundary between those word characters. In JS (even with the `u` flag) they are
 * ASCII only, so a Ge'ez letter would count as a non-word character. This rewrites them:
 *   \w -> [\p{L}\p{N}_]   \W -> [^\p{L}\p{N}_]   \d -> \p{Nd}   \D -> \P{Nd}
 *   \b -> (?:(?<=W)(?!W)|(?<!W)(?=W))   \B -> the negation
 * Inside a character class, \w and \d expand to their class members; \W, \D and \b are refused
 * there (the lexicon does not use them, and silently mistranslating would break parity).
 * Unsupported Python-only syntax (named groups `(?P<..>)`, inline flags) is refused too.
 */
const WORD = "\\p{L}\\p{N}_";
const W = `[${WORD}]`;
const BOUNDARY = `(?:(?<=${W})(?!${W})|(?<!${W})(?=${W}))`;
const NOT_BOUNDARY = `(?:(?<=${W})(?=${W})|(?<!${W})(?!${W}))`;

export class PyRegexError extends Error {}

export function translatePyRegex(src: string): string {
  let out = "";
  let inClass = false;
  for (let i = 0; i < src.length; i++) {
    const c = src[i];
    if (c === "\\") {
      const n = src[i + 1];
      if (n === undefined) throw new PyRegexError("trailing backslash");
      i++;
      if (inClass) {
        if (n === "w") out += WORD;
        else if (n === "d") out += "\\p{Nd}";
        else if (n === "W" || n === "D" || n === "b" || n === "B") {
          throw new PyRegexError(`\\${n} inside a class is not supported`);
        } else out += `\\${n}`;
      } else if (n === "w") out += W;
      else if (n === "W") out += `[^${WORD}]`;
      else if (n === "d") out += "\\p{Nd}";
      else if (n === "D") out += "\\P{Nd}";
      else if (n === "b") out += BOUNDARY;
      else if (n === "B") out += NOT_BOUNDARY;
      else if (n === "A" || n === "Z") throw new PyRegexError(`\\${n} is not supported`);
      else out += `\\${n}`;
      continue;
    }
    if (inClass) {
      if (c === "]") inClass = false;
      out += c;
      continue;
    }
    if (c === "[") {
      inClass = true;
      out += c;
      // A leading "]" (or "^]") is a literal in Python.
      if (src[i + 1] === "^") {
        out += "^";
        i++;
      }
      if (src[i + 1] === "]") {
        out += "\\]";
        i++;
      }
      continue;
    }
    if (c === "(" && src[i + 1] === "?") {
      const n = src[i + 2];
      if (n === "P" || (n !== undefined && /[aiLmsux]/.test(n))) {
        throw new PyRegexError(`(?${n} is not supported`);
      }
    }
    out += c;
  }
  if (inClass) throw new PyRegexError("unterminated character class");
  return out;
}

export function pyRegex(src: string, flags = "gu"): RegExp {
  return new RegExp(translatePyRegex(src), flags.includes("u") ? flags : `${flags}u`);
}
