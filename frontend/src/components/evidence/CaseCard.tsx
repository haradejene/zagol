"use client";

import type { Case } from "@/types";
import { useLocale } from "@/hooks/useLocale";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { SeverityBadge } from "@/components/detector/SeverityBadge";

export interface CaseCardProps {
  item: Case;
  onExportPdf?: (caseId: string) => void;
  onSelect?: (caseId: string) => void;
  onShareWithAdvocate?: (caseId: string) => void;
  onDelete?: (caseId: string) => void;
}

export function CaseCard({
  item,
  onExportPdf,
  onSelect,
  onShareWithAdvocate,
  onDelete,
}: CaseCardProps) {
  const { t } = useLocale();
  return (
    <Card className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="font-bold text-ink-strong">{item.title}</h3>
          <p className="text-xs text-ink-muted">
            {t("ev.card.meta", {
              cat: t(`ev.catName.${item.category}`),
              date: new Date(item.updatedAt).toLocaleDateString(),
            })}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <SeverityBadge severity={item.severity} />
          <Badge tone={item.sharedWithAdvocate ? "emerald" : "cream"}>
            {item.sharedWithAdvocate
              ? `${t("dh.status.shared")} · ${t(`ev.status.${item.status}`)}`
              : t(`ev.status.${item.status}`)}
          </Badge>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line/60 pt-3 text-xs text-ink-muted">
        <span>
          {t("ev.card.count", { n: item.evidenceCount })} ·{" "}
          {item.sharedWithAdvocate ? t("ev.card.visible") : t("ev.card.private")}
        </span>
        <div className="flex flex-wrap items-center gap-2">
          {onSelect && (
            <Button
              variant="secondary"
              size="sm"
              onClick={() => onSelect(item.id)}
            >
              {t("dh.openVault")}
            </Button>
          )}
          {onShareWithAdvocate && !item.sharedWithAdvocate && (
            <Button
              variant="accent"
              size="sm"
              onClick={() => onShareWithAdvocate(item.id)}
            >
              {t("ev.card.send")}
            </Button>
          )}
          {onExportPdf && (
            <Button
              variant="primary"
              size="sm"
              onClick={() => onExportPdf(item.id)}
            >
              {t("ev.card.export")}
            </Button>
          )}
          {onDelete && (
            <Button
              variant="danger"
              size="sm"
              onClick={() => onDelete(item.id)}
            >
              {t("ev.item.delete")}
            </Button>
          )}
        </div>
      </div>
    </Card>
  );
}
