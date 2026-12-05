"use client";

import type { RegistrationReviewItem } from "@/types";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";

export interface RegistrationQueueCardProps {
  item: RegistrationReviewItem;
  onDecision?: (id: string, decision: "approved" | "rejected") => void;
}

export function RegistrationQueueCard({
  item,
  onDecision,
}: RegistrationQueueCardProps) {
  return (
    <Card className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-sm font-semibold text-ink-strong">
            Applicant {item.phoneMasked}
          </p>
          <p className="text-xs text-ink-muted">
            Document: {item.idDocumentType.replace(/_/g, " ")} · Liveness:{" "}
            {Math.round(item.livenessScore * 100)}% · Submitted{" "}
            {new Date(item.submittedAt).toLocaleString()}
          </p>
        </div>
        <Badge
          tone={
            item.status === "approved"
              ? "emerald"
              : item.status === "rejected"
                ? "danger"
                : "cream"
          }
        >
          {item.status}
        </Badge>
      </div>

      {item.status === "pending" && onDecision && (
        <div className="flex items-center gap-2 pt-1">
          <Button
            variant="accent"
            size="sm"
            onClick={() => onDecision(item.id, "approved")}
          >
            Approve
          </Button>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => onDecision(item.id, "rejected")}
          >
            Reject
          </Button>
        </div>
      )}
    </Card>
  );
}
