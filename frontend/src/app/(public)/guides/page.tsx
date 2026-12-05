"use client";

import { Card } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";

// Locale keys: guides.<id>.title / .tag / .s1…
const GUIDES = [
  { id: "sextortion", steps: 4 },
  { id: "livestream", steps: 3 },
  { id: "reporting", steps: 3 },
];

export default function GuidesPage() {
  const { t } = useLocale();
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">{t("guides.title")}</h1>
        <p className="mt-2 max-w-2xl text-[15px] text-ink-muted sm:text-base">{t("guides.subtitle")}</p>
      </div>

      <div className="grid gap-6 md:grid-cols-3">
        {GUIDES.map((guide) => (
          <Card key={guide.id} title={t(`guides.${guide.id}.title`)} description={t(`guides.${guide.id}.tag`)}>
            <ol className="list-decimal space-y-2 pl-5 text-sm text-ink">
              {Array.from({ length: guide.steps }, (_, i) => (
                <li key={i}>{t(`guides.${guide.id}.s${i + 1}`)}</li>
              ))}
            </ol>
          </Card>
        ))}
      </div>
    </div>
  );
}
