/**
 * Auto-lock rules (FR-SAF-3, CLAUDE.md rule 3). Preferences live in memory only: the storage audit
 * allows nothing but the language in localStorage, so they reset to these safe defaults on reload.
 */

export interface AutoLockPrefs {
  /** Lock after this long without input. */
  idleMs: number;
  /** Lock after the app has been in the background this long; null never locks on background. */
  backgroundMs: number | null;
}

export const DEFAULT_AUTO_LOCK: AutoLockPrefs = { idleMs: 5 * 60_000, backgroundMs: 60_000 };

export const IDLE_CHOICES_MS = [60_000, 5 * 60_000, 15 * 60_000] as const;
export const BACKGROUND_CHOICES_MS = [0, 60_000, 5 * 60_000, null] as const;

let prefs: AutoLockPrefs = { ...DEFAULT_AUTO_LOCK };
const listeners = new Set<() => void>();

export function getAutoLockPrefs(): AutoLockPrefs {
  return prefs;
}

export function setAutoLockPrefs(next: AutoLockPrefs): void {
  prefs = { ...next };
  for (const l of listeners) l();
}

export function subscribeAutoLockPrefs(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export interface ActivityState {
  lastActivityAt: number;
  /** When the page went to the background; null while visible. */
  hiddenSince: number | null;
}

export type LockReason = "idle" | "background" | null;

export function lockReason(state: ActivityState, p: AutoLockPrefs, now: number): LockReason {
  if (state.hiddenSince !== null && p.backgroundMs !== null && now - state.hiddenSince >= p.backgroundMs) {
    return "background";
  }
  if (now - state.lastActivityAt >= p.idleMs) return "idle";
  return null;
}
