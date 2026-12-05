"use client";

import { useEffect, useState } from "react";
import { Button } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";
import { getCaseNotes, putCaseNotes } from "@/lib/api";
import { decryptCaseNotes, encryptCaseNotes, type UnlockedVaultKeys } from "@/lib/crypto";

export interface NotesAppend {
  id: number;
  text: string;
}

/**
 * Her private notes for one case (FR-EVD-9). Encrypted on the device before upload, stored apart
 * from the evidence chain, decrypted only into this component's memory. Mount with `key={caseId}`.
 */
export function CaseNotes({
  caseId,
  keys,
  append,
}: {
  caseId: string;
  keys: UnlockedVaultKeys;
  /** Text to add at the end (e.g. case facts she accepted). Applied once per id. */
  append?: NotesAppend | null;
}) {
  const { t } = useLocale();
  const [text, setText] = useState("");
  const [state, setState] = useState<"loading" | "ready" | "saving" | "error">("loading");
  const [savedAt, setSavedAt] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);

  // Adjust state while rendering when a new append arrives (no effect needed).
  // Starts at the id present at mount, so an older append is never applied to another case.
  const [appliedId, setAppliedId] = useState<number | null>(() => append?.id ?? null);
  if (append && append.id !== appliedId) {
    setAppliedId(append.id);
    setText((t) => (t.trim() ? `${t.trimEnd()}\n\n${append.text}` : append.text));
    setDirty(true);
  }

  useEffect(() => {
    let active = true;
    getCaseNotes(caseId)
      .then(async (out) => {
        const plain = out.notes_ct ? await decryptCaseNotes(out.notes_ct, caseId, keys) : "";
        if (!active) return;
        setText((t) => (t ? `${plain}${plain ? "\n\n" : ""}${t}` : plain));
        setSavedAt(out.updated_at ?? null);
        setState("ready");
      })
      .catch(() => active && setState("error"));
    return () => {
      active = false;
    };
  }, [caseId, keys]);

  async function save(next: string) {
    setState("saving");
    try {
      const ct = next.trim() ? await encryptCaseNotes(next, caseId, keys) : null;
      const out = await putCaseNotes(caseId, ct);
      setSavedAt(out.updated_at ?? null);
      setDirty(false);
      setState("ready");
    } catch {
      setState("error");
    }
  }

  return (
    <section aria-labelledby={`notes-${caseId}`} className="rounded-2xl border border-line bg-white p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id={`notes-${caseId}`} className="text-base font-semibold text-ink-strong">
          {t("ev.notes.title")}
        </h3>
        <span className="text-xs text-ink-muted" role="status">
          {state === "loading"
            ? t("ev.notes.opening")
            : state === "saving"
              ? t("ev.notes.saving")
              : state === "error"
                ? t("ev.notes.error")
                : dirty
                  ? t("ev.notes.notSaved")
                  : savedAt
                    ? t("ev.notes.saved", { when: new Date(savedAt).toLocaleString() })
                    : t("ev.notes.private")}
        </span>
      </div>
      <textarea
        aria-label={t("ev.notes.label")}
        rows={5}
        value={text}
        disabled={state === "loading"}
        onChange={(e) => {
          setText(e.target.value);
          setDirty(true);
        }}
        placeholder={t("ev.notes.placeholder")}
        className="mt-3 w-full rounded-xl border border-line-strong bg-cream-light p-3 text-base text-ink-strong"
      />
      <div className="mt-2 flex flex-wrap justify-end gap-2">
        <Button
          type="button"
          variant="secondary"
          size="sm"
          disabled={state === "loading" || state === "saving" || (!text && !savedAt)}
          onClick={() => {
            setText("");
            void save("");
          }}
        >
          {t("ev.notes.clear")}
        </Button>
        <Button
          type="button"
          variant="primary"
          size="sm"
          disabled={state === "loading" || state === "saving" || !dirty}
          onClick={() => void save(text)}
        >
          {t("ev.notes.save")}
        </Button>
      </div>
    </section>
  );
}
