"use client";

import Link from "next/link";
import type { ThreatAnalysisResult } from "@/types";
import { AlertTriangle, ShieldCheck } from "lucide-react";
import { Badge, Card } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";
import { SeverityBadge } from "./SeverityBadge";

export function ResultCard({ result }: { result: ThreatAnalysisResult }) {
  const { t } = useLocale();
  // On-device results carry locale keys; server results carry text already in her language.
  const tx = (s: string) => t(s);
  const category = (() => {
    const v = t(result.category);
    return v === result.category && v.startsWith("det.cat.") ? v.slice(8).replace(/_/g, " ") : v;
  })();
  const disclaimer = result.explanation?.disclaimer ?? t("det.disclaimer");

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-xs font-bold tracking-wider text-ink-faint uppercase">
            {t("det.detectedCategory")}
          </p>
          <h3 className="text-lg font-bold capitalize text-ink-strong">
            {category}
          </h3>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <SeverityBadge severity={result.severity} />
          <Badge tone="emerald">{t("det.confidence", { score: result.score })}</Badge>
          {result.degraded && (
            <Badge tone="cream">{t("det.fallback")}</Badge>
          )}
        </div>
      </div>

      {result.urgentWarning && (
        <div className="flex items-start gap-2.5 rounded-xl border border-danger/20 bg-danger-soft p-3.5 text-sm font-medium text-danger">
          <AlertTriangle size={18} className="mt-0.5 shrink-0 text-danger" />
          <span>{tx(result.urgentWarning)}</span>
        </div>
      )}

      {result.explanation?.why_flagged && (
        <p className="text-sm font-medium text-ink-strong">
          {result.explanation.why_flagged}
        </p>
      )}

      <div>
        <h4 className="text-sm font-bold text-ink-strong">
          {t("det.whyFlagged")}
        </h4>
        <ul className="mt-1.5 list-disc space-y-1 pl-5 text-sm text-ink-muted">
          {result.indicators.map((item) => (
            <li key={item}>{tx(item)}</li>
          ))}
        </ul>
      </div>

      <div>
        <h4 className="text-sm font-bold text-ink-strong">
          {t("det.nextSteps")}
        </h4>
        <ol className="mt-1.5 list-decimal space-y-1 pl-5 text-sm text-ink-strong">
          {result.recommendedActions.map((step) => (
            <li key={step}>{tx(step)}</li>
          ))}
        </ol>
      </div>

      {result.explanation?.helplines && (
        <div className="rounded-xl border border-line bg-white p-3 text-xs text-ink-strong">
          <span className="font-semibold">{t("det.helplines")} </span>
          {result.explanation.helplines}
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-cream-light p-3.5 text-xs text-ink-muted">
        <span className="flex items-center gap-1.5">
          <ShieldCheck size={15} className="text-emerald" />
          {disclaimer}
        </span>
        <Link
          href="/register"
          className="font-bold text-pink hover:underline"
        >
          {t("det.signUpToSave")}
        </Link>
      </div>
    </Card>
  );
}
