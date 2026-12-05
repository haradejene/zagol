import { Card } from "@/components/ui/Card";

export interface StatMetric {
  label: string;
  value: string | number;
  detail?: string;
}

export function StatsOverview({ metrics }: { metrics: StatMetric[] }) {
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      {metrics.map((metric) => (
        <Card key={metric.label}>
          <p className="text-xs font-medium text-ink-muted">{metric.label}</p>
          <p className="mt-2 text-2xl font-bold text-ink-strong">
            {metric.value}
          </p>
          {metric.detail && (
            <p className="mt-1 text-xs text-ink-faint">{metric.detail}</p>
          )}
        </Card>
      ))}
    </div>
  );
}
