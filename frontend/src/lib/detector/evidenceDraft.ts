/**
 * "Save as evidence" hand-off from the detector to the vault (F3).
 *
 * The checked text moves between screens in this module's memory only: never in a URL, storage
 * or the service worker (CLAUDE.md rule 3). It works because the jump is a client-side navigation.
 * A full reload, a panic wipe or `clearEvidenceDraft()` drops it.
 */
import type { CaseCategory, Severity } from "@/types";

export interface EvidenceDraft {
  text: string;
  category: CaseCategory;
  severity: Severity;
}

const CATEGORIES: readonly CaseCategory[] = [
  "sextortion",
  "threat",
  "harassment",
  "doxxing_threat",
  "stalking",
  "impersonation",
];

let draft: EvidenceDraft | null = null;

export function stashEvidenceDraft(text: string, categories: Record<string, number>, severity: Severity): void {
  const top = Object.entries(categories).sort((a, b) => b[1] - a[1])[0]?.[0];
  const category = CATEGORIES.find((c) => c === top) ?? "other";
  draft = { text, category, severity: severity === "none" ? "low" : severity };
}

export function peekEvidenceDraft(): EvidenceDraft | null {
  return draft;
}

export function clearEvidenceDraft(): void {
  draft = null;
}
