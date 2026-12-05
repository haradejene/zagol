"use client";

import { SerwistProvider } from "@serwist/next/react";
import { startInstallPromptCapture } from "@/lib/pwa/installPrompt";

// Chrome offers installation once, early in the page load: listen as soon as this code runs.
startInstallPromptCapture();

export function PwaProvider({ children }: { children: React.ReactNode }) {
  return (
    <SerwistProvider
      swUrl="/sw.js"
      disable={process.env.NODE_ENV === "development"}
      // A reload on reconnect would lock the vault (keys live in memory) and drop unsaved work;
      // the offline queue uploads on the "online" event instead (FR-CHN-1).
      reloadOnOnline={false}
    >
      {children}
    </SerwistProvider>
  );
}
