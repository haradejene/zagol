"use client";

import { useState } from "react";
import { templateText, type TemplatePack } from "@/lib/content";
import type { CaseCategory } from "@/types";
import { useLocale } from "@/hooks/useLocale";

const TABS: CaseCategory[] = ["sextortion", "threat", "harassment", "doxxing_threat", "stalking", "impersonation", "other"];

function keysFor(pack: TemplatePack, prefix: string): string[] {
  return Object.keys(pack.checklist ?? {})
    .filter((k) => k.startsWith(`${prefix}.`))
    .sort();
}

/**
 * What to save for each kind of abuse (FR-EVD-10). Text comes from the reviewed `checklist`
 * templates; ticks live in this component's memory only and are gone when she leaves.
 */
export function EvidenceChecklist({
  own,
  en,
  initial = "sextortion",
}: {
  own: TemplatePack;
  en: TemplatePack;
  initial?: CaseCategory;
}) {
  const { t: tr } = useLocale();
  const [tab, setTab] = useState<CaseCategory>(initial);
  const [ticked, setTicked] = useState<Set<string>>(() => new Set());
  const say = (key: string) => templateText(own, en, "checklist", key)?.text ?? "";
  const keys = [...keysFor(en, "common"), ...keysFor(en, tab)];

  return (
    <section aria-labelledby="checklist-title" className="rounded-2xl border border-line bg-white p-5">
      <h3 id="checklist-title" className="text-base font-semibold text-ink-strong">
        {say("title")}
      </h3>
      <p className="mt-1 text-sm text-ink-muted">{say("intro")}</p>
      <div role="tablist" aria-label={tr("ev.kindOfAbuse")} className="mt-3 flex flex-wrap gap-2">
        {TABS.map((id) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
            className={`min-h-10 rounded-full border px-3.5 text-sm font-medium ${
              tab === id ? "border-emerald bg-emerald-soft text-emerald-strong" : "border-line bg-cream-light text-ink-strong"
            }`}
          >
            {tr(`ev.catName.${id}`)}
          </button>
        ))}
      </div>
      <ul className="mt-3 space-y-2">
        {keys.map((k) => (
          <li key={k}>
            <label className="flex min-h-11 cursor-pointer items-start gap-3 rounded-xl px-2 py-2 text-[15px] text-ink-strong hover:bg-cream-light">
              <input
                type="checkbox"
                checked={ticked.has(k)}
                onChange={() =>
                  setTicked((prev) => {
                    const next = new Set(prev);
                    if (next.has(k)) next.delete(k);
                    else next.add(k);
                    return next;
                  })
                }
                className="mt-1 h-5 w-5 accent-emerald"
              />
              <span>{say(k)}</span>
            </label>
          </li>
        ))}
      </ul>
    </section>
  );
}
