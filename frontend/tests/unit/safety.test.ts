import { describe, expect, it } from "vitest";
import { DEFAULT_AUTO_LOCK, lockReason } from "@/lib/safety/autoLock";
import { filterOwnCases } from "@/lib/vault/ownCases";
import type { UnlockedVaultKeys } from "@/lib/crypto";
import type { CaseOut } from "@/types";

describe("auto-lock", () => {
  const now = 1_000_000;
  it("locks after the idle limit", () => {
    expect(lockReason({ lastActivityAt: now - DEFAULT_AUTO_LOCK.idleMs, hiddenSince: null }, DEFAULT_AUTO_LOCK, now)).toBe("idle");
    expect(lockReason({ lastActivityAt: now - 1_000, hiddenSince: null }, DEFAULT_AUTO_LOCK, now)).toBeNull();
  });

  it("locks after time in the background, unless turned off", () => {
    const state = { lastActivityAt: now, hiddenSince: now - 60_000 };
    expect(lockReason(state, DEFAULT_AUTO_LOCK, now)).toBe("background");
    expect(lockReason(state, { ...DEFAULT_AUTO_LOCK, backgroundMs: null }, now)).toBeNull();
    expect(lockReason({ lastActivityAt: now, hiddenSince: now }, { ...DEFAULT_AUTO_LOCK, backgroundMs: 0 }, now)).toBe("background");
  });
});

describe("decoy vault (FR-SAF-4)", () => {
  const keys = { slot: "alternate" } as UnlockedVaultKeys;
  const row = (id: string, title_ct: string) => ({ id, title_ct }) as CaseOut;

  it("drops cases the open key cannot decrypt instead of showing them as locked", async () => {
    const decrypt = async (ct: string) => {
      if (ct.startsWith("decoy:")) return ct.slice(6);
      throw new Error("wrong key");
    };
    const own = await filterOwnCases([row("a", "real:x"), row("b", "decoy:Shopping"), row("c", "real:y")], keys, decrypt);
    expect(own.map((c) => [c.raw.id, c.title])).toEqual([["b", "Shopping"]]);
  });
});
