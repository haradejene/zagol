import type { Case } from "@/types";
import { Card } from "@/components/ui/Card";
import { SeverityBadge } from "@/components/detector/SeverityBadge";

export function TriagePanel({ cases }: { cases: Case[] }) {
  return (
    <div className="space-y-3">
      {cases.map((c) => (
        <Card key={c.id} className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold text-ink-strong">{c.title}</h3>
            <SeverityBadge severity={c.severity} />
          </div>
          <p className="text-xs text-ink-muted">
            Case ID: {c.id} · Evidence items: {c.evidenceCount} · Status:{" "}
            {c.status}
          </p>
          {c.aiTriageSummary && (
            <div className="rounded-xl bg-cream-light p-3 text-sm text-ink">
              <span className="font-semibold text-ink-strong">AI Triage: </span>
              {c.aiTriageSummary}
            </div>
          )}
        </Card>
      ))}
    </div>
  );
}
