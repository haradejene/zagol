"use client";

import type { Severity } from "@/types";
import { useLocale } from "@/hooks/useLocale";
import { Badge, type BadgeTone } from "@/components/ui/Badge";

const SEVERITY_TONE: Record<Severity, BadgeTone> = {
  none: "cream",
  low: "cream",
  medium: "warning",
  high: "pink",
  critical: "danger",
};

const SEVERITY_LABEL: Record<Severity, string> = {
  none: "det.sev.none",
  low: "det.sev.low",
  medium: "det.sev.medium",
  high: "det.sev.high",
  critical: "det.sev.critical",
};

export function SeverityBadge({ severity }: { severity: Severity }) {
  const { t } = useLocale();
  return (
    <Badge tone={SEVERITY_TONE[severity]} className="uppercase tracking-wide">
      {t(SEVERITY_LABEL[severity])}
    </Badge>
  );
}
