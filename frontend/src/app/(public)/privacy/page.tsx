"use client";

import { Card } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";

export default function PrivacyPage() {
  const { t } = useLocale();
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">{t("privacyPage.title")}</h1>
        <p className="mt-2 max-w-2xl text-[15px] text-ink-muted sm:text-base">{t("privacyPage.subtitle")}</p>
      </div>

      {(["photos", "evidence", "community"] as const).map((id) => (
        <Card key={id} title={t(`privacyPage.${id}.title`)}>
          <p className="text-sm text-ink">{t(`privacyPage.${id}.body`)}</p>
        </Card>
      ))}
    </div>
  );
}
