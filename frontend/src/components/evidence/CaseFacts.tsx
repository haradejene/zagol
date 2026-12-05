"use client";

import { useState } from "react";
import { Button } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";
import { templateText, type TemplatePack } from "@/lib/content";
import { factsAsNoteText, type CaseFacts as Facts } from "@/lib/vault/readForMe";

const FACT_KEYS: Array<keyof Facts> = ["platform", "senders", "amounts", "deadlines", "timestamps"];

/**
 * Case facts (AI_SPEC section 11), found on this device from the decrypted text items. They are
 * suggestions: nothing is saved until she adds them to her notes, where she can edit them.
 */
export function CaseFacts({
  own,
  en,
  collect,
  onAddToNotes,
}: {
  own: TemplatePack;
  en: TemplatePack;
  /** Decrypts this case's text items in memory and extracts facts. */
  collect: () => Promise<Facts>;
  onAddToNotes: (text: string) => void;
}) {
  const { t } = useLocale();
  const LABELS = Object.fromEntries(FACT_KEYS.map((k) => [k, t(`ev.facts.${k}`)])) as Record<keyof Facts, string>;
  const [facts, setFacts] = useState<Facts | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const notice = templateText(own, en, "summary", "extract_notice")?.text;
  const rows = facts
    ? FACT_KEYS
        .map((k) => [k, Array.isArray(facts[k]) ? (facts[k] as string[]).join(", ") : facts[k]] as const)
        .filter(([, v]) => Boolean(v))
    : [];

  return (
    <section aria-labelledby="facts-title" className="rounded-2xl border border-line bg-white p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="facts-title" className="text-base font-semibold text-ink-strong">
          {t("ev.facts.title")}
        </h3>
        <Button
          type="button"
          variant="secondary"
          size="sm"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            setFailed(false);
            try {
              setFacts(await collect());
            } catch {
              setFailed(true);
            } finally {
              setBusy(false);
            }
          }}
        >
          {busy ? t("ev.facts.reading") : facts ? t("ev.facts.again") : t("ev.facts.find")}
        </Button>
      </div>
      <p className="mt-1 text-sm text-ink-muted">{t("ev.facts.hint")}</p>
      {failed && <p className="mt-2 text-sm text-ink-strong">{t("ev.facts.failed")}</p>}
      {facts && rows.length === 0 && <p className="mt-3 text-sm text-ink-muted">{t("ev.facts.none")}</p>}
      {rows.length > 0 && (
        <>
          <dl className="mt-3 space-y-1.5 text-[15px]">
            {rows.map(([k, v]) => (
              <div key={k} className="flex flex-wrap gap-x-2">
                <dt className="font-semibold text-ink-strong">{LABELS[k]}:</dt>
                <dd className="break-all text-ink">{v}</dd>
              </div>
            ))}
          </dl>
          {notice && <p className="mt-2 text-xs text-ink-muted">{notice}</p>}
          <div className="mt-3 flex justify-end">
            <Button type="button" variant="primary" size="sm" onClick={() => onAddToNotes(factsAsNoteText(facts!, LABELS))}>
              {t("ev.facts.addToNotes")}
            </Button>
          </div>
        </>
      )}
    </section>
  );
}
