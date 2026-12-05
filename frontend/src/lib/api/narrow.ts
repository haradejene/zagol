/**
 * Runtime-checked narrowing for backend fields the OpenAPI schema declares as plain `string`.
 * Unknown values fall back to a safe default instead of flowing through the UI unchecked.
 */
import type {
  CaseStatus,
  ConsentPurpose,
  EvidenceSource,
  Severity,
} from "@/types";

const SEVERITIES: readonly Severity[] = ["none", "low", "medium", "high", "critical"];
const CASE_STATUSES: readonly CaseStatus[] = ["open", "archived", "shared"];
const SOURCES: readonly EvidenceSource[] = ["app", "telegram", "share"];
const CONSENT_PURPOSES: readonly ConsentPurpose[] = [
  "deep_check",
  "ocr_fallback",
  "llm_image",
  "telegram_ingest",
  "insights",
  "advocate_share",
];

function pick<T extends string>(allowed: readonly T[], value: string, fallback: T): T {
  return (allowed as readonly string[]).includes(value) ? (value as T) : fallback;
}

/** Unknown severities become "medium": never hide a possible threat as "none" (prefer false alarms). */
export function asSeverity(value: string): Severity {
  return pick(SEVERITIES, value, "medium");
}

export function asCaseStatus(value: string): CaseStatus {
  return pick(CASE_STATUSES, value, "open");
}

export function asEvidenceSource(value: string): EvidenceSource {
  return pick(SOURCES, value, "app");
}

/** Drops purposes this client does not know, so the UI never offers a toggle it cannot explain. */
export function asConsentPurposes(values: readonly string[]): ConsentPurpose[] {
  return values.filter((v): v is ConsentPurpose =>
    (CONSENT_PURPOSES as readonly string[]).includes(v),
  );
}
