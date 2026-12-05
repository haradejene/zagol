"use client";

import { useState } from "react";
import { Button, Modal } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";
import { panicWipe } from "@/lib/safety/panic";

/**
 * Panic wipe with the explanation FR-SAF-5 requires: the server copy stays and can be reopened.
 * The wipe clears the keys first, which locks and unmounts this screen, so the result is shown on
 * the public /wiped page.
 */
export function PanicDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { t } = useLocale();
  const [busy, setBusy] = useState(false);

  async function handleWipe() {
    setBusy(true);
    const { serverSignedOut } = await panicWipe();
    window.location.replace(serverSignedOut ? "/wiped" : "/wiped?offline=1");
  }

  return (
    <Modal open={open} onClose={onClose} title={t("panic.title")}>
      <div className="space-y-4">
        <p className="text-sm text-ink">{t("panic.explain")}</p>
        <p className="text-sm font-semibold text-ink-strong">{t("panic.serverCopy")}</p>
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="secondary" onClick={onClose} disabled={busy}>
            {t("panic.cancel")}
          </Button>
          <Button variant="danger" onClick={handleWipe} disabled={busy}>
            {busy ? t("panic.wiping") : t("panic.confirm")}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
