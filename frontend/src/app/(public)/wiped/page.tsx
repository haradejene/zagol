"use client";

import { Suspense } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useLocale } from "@/hooks/useLocale";

/** Result of a panic wipe (FR-SAF-5). Shown after the wipe, outside the locked dashboard. */
function WipedContent() {
  const { t } = useLocale();
  const offline = useSearchParams().get("offline") === "1";
  return (
    <div className="mx-auto max-w-xl space-y-4 py-4">
      <h1 className="text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">{t("panic.title")}</h1>
      <p role="status" className="text-base font-semibold text-ink-strong">
        {offline ? t("panic.doneOffline") : t("panic.done")}
      </p>
      <p className="text-sm text-ink-muted sm:text-base">{t("panic.serverCopy")}</p>
      <Link
        href="/login"
        className="inline-flex min-h-[46px] items-center rounded-[14px] bg-emerald px-5 text-sm font-bold text-white hover:bg-emerald-strong"
      >
        {t("lock.signIn")}
      </Link>
    </div>
  );
}

export default function WipedPage() {
  return (
    <Suspense fallback={null}>
      <WipedContent />
    </Suspense>
  );
}
