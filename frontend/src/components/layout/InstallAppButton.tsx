"use client";

import { useState, useSyncExternalStore } from "react";
import { Download } from "lucide-react";
import { useLocale } from "@/hooks/useLocale";
import {
  getInstallMode,
  getServerInstallMode,
  promptInstall,
  subscribeInstall,
} from "@/lib/pwa/installPrompt";

export interface InstallAppButtonProps {
  /** "menu": light text for the dark home-page menu; "default": app styling. */
  variant?: "default" | "menu";
  className?: string;
}

/**
 * "Install app" for every browser: Chrome/Edge/Samsung open their install dialog; iPhone shows
 * the Share > Add to Home Screen steps; other browsers say to open the page in Chrome.
 * Hidden once the app runs installed.
 */
export function InstallAppButton({ variant = "default", className = "" }: InstallAppButtonProps) {
  const { t } = useLocale();
  const mode = useSyncExternalStore(subscribeInstall, getInstallMode, getServerInstallMode);
  const [help, setHelp] = useState(false);

  if (mode === "installed") return null;

  const buttonCls =
    variant === "menu"
      ? "inline-flex min-h-[44px] items-center gap-2 rounded-xl px-3 py-2 text-base font-bold text-[#F0DCCB] hover:bg-white/10"
      : "inline-flex min-h-[44px] items-center gap-2 rounded-xl border border-line-strong bg-white px-4 text-sm font-semibold text-ink-strong transition-colors hover:bg-cream-subtle";
  const helpCls =
    variant === "menu"
      ? "mt-1 rounded-xl bg-white/10 px-3 py-2 text-sm leading-relaxed text-[#F0DCCB]"
      : "mt-2 rounded-xl border border-line bg-cream-light px-3 py-2 text-sm leading-relaxed text-ink-strong";

  async function onClick() {
    if (mode === "prompt") {
      await promptInstall();
      return;
    }
    setHelp((v) => !v);
  }

  return (
    <div className={className}>
      <button type="button" onClick={() => void onClick()} className={`cursor-pointer ${buttonCls}`} aria-expanded={mode === "prompt" ? undefined : help}>
        <Download size={18} aria-hidden="true" />
        {t("pwa.install")}
      </button>
      {help && (
        <p role="status" className={helpCls}>
          {mode === "ios" ? t("pwa.helpIos") : t("pwa.helpOther")}
        </p>
      )}
    </div>
  );
}
