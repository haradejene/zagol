"use client";

import { SHARE_TAKE_MESSAGE, isShareId, type SharedPayload } from "./shareStore";

/**
 * Takes a shared payload from the service worker by its one-time id. Resolves `null` if the
 * worker restarted, the id expired or was already used (she is asked to share again).
 */
export async function takeSharedPayload(
  sid: string | null,
  timeoutMs = 3000,
): Promise<SharedPayload | null> {
  if (!isShareId(sid) || typeof navigator === "undefined" || !("serviceWorker" in navigator)) {
    return null;
  }
  const registration = await navigator.serviceWorker.ready;
  const worker = navigator.serviceWorker.controller ?? registration.active;
  if (!worker) return null;

  return new Promise((resolve) => {
    const channel = new MessageChannel();
    const timer = setTimeout(() => {
      channel.port1.close();
      resolve(null);
    }, timeoutMs);
    channel.port1.onmessage = (event: MessageEvent<{ payload: SharedPayload | null }>) => {
      clearTimeout(timer);
      channel.port1.close();
      resolve(event.data?.payload ?? null);
    };
    worker.postMessage({ type: SHARE_TAKE_MESSAGE, sid }, [channel.port2]);
  });
}

/** Removes the one-time id from the address bar so it is not kept in history. */
export function forgetShareIdInUrl(): void {
  const url = new URL(window.location.href);
  if (!url.searchParams.has("sid") && !url.searchParams.has("share_error")) return;
  url.searchParams.delete("sid");
  url.searchParams.delete("share_error");
  window.history.replaceState(null, "", url.pathname + url.search + url.hash);
}
