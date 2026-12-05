import { afterEach, describe, expect, it, vi } from "vitest";
import {
  detectPileOn,
  evaluateStalking,
  getStalkingQuestions,
  listOrgInbox,
  listOrgReferrals,
  verifyAdminMfa,
} from "@/lib/api";
import {
  getSodium,
  openSharedBytes,
  openThreadMessage,
  sealBytesForRecipients,
  sealThreadMessage,
  toB64u,
} from "@/lib/crypto";

describe("F9-F11 stalking, pile-on, advocate share crypto, and admin API", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("round-trips shared item bytes and thread messages with X25519 + secretbox", async () => {
    const s = await getSodium();
    const recipient = s.crypto_box_keypair();
    const recipientPkB64u = await toB64u(recipient.publicKey);

    const payload = new TextEncoder().encode("synthetic evidence text");
    const { ciphertext, wrappedKeys } = await sealBytesForRecipients(payload, {
      "m-1": recipientPkB64u,
    });
    const decrypted = await openSharedBytes(
      ciphertext,
      wrappedKeys["m-1"],
      recipient.publicKey,
      recipient.privateKey,
    );
    expect(new TextDecoder().decode(decrypted)).toBe("synthetic evidence text");

    const { bodyCtB64u, wrappedKeys: msgKeys } = await sealThreadMessage(
      "synthetic thread message",
      { "m-1": recipientPkB64u },
    );
    const decodedMsg = await openThreadMessage(
      bodyCtB64u,
      msgKeys["m-1"],
      recipient.publicKey,
      recipient.privateKey,
    );
    expect(decodedMsg).toBe("synthetic thread message");
  });

  it("calls stalking, pile-on, and admin endpoints cleanly", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/stalking/questions")) {
        return new Response(
          JSON.stringify({ language: "en", fallback: false, questions: [{ id: "q1", text: "Q1" }] }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.includes("/stalking/evaluate")) {
        return new Response(
          JSON.stringify({
            language: "en",
            fallback: false,
            risk_score: 5,
            risk_level: "high",
            safe_order_warning: "Use a safe device first.",
            actions: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.includes("/detect/pileon")) {
        return new Response(
          JSON.stringify({
            total: 2,
            near_identical: 2,
            threats: 1,
            cluster_count: 1,
            clusters: [{ rep_redacted_text: "[redacted]", count: 2, categories: ["harassment"], severity: "medium" }],
            summary: "2 comments grouped.",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.includes("/admin/mfa/verify")) {
        return new Response(
          JSON.stringify({ verified: true, valid_for_s: 3600 }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify([]), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    const qs = await getStalkingQuestions("en");
    expect(qs.questions).toHaveLength(1);
    const ev = await evaluateStalking({ answers: { q1: true }, lang: "en" });
    expect(ev.safe_order_warning).toContain("safe device");
    const pile = await detectPileOn({ comments: ["a", "b"], top_n: 5, lang: "en" });
    expect(pile.cluster_count).toBe(1);
    const mfa = await verifyAdminMfa({ code: "123456" });
    expect(mfa.verified).toBe(true);
    expect(await listOrgInbox("org-1")).toEqual([]);
    expect(await listOrgReferrals("org-1")).toEqual([]);
  });
});
