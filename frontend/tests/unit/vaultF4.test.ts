/**
 * F4: on-device "read it for me", case facts, and case-notes encryption. Synthetic text only.
 */
import { describe, expect, it } from "vitest";
import lexiconJson from "../../public/content/lexicon.json";
import templatesEn from "../../public/content/templates.en.json";
import { detectOnDevice } from "@/lib/detector/detect";
import { compileLexicon, type LexiconJson } from "@/lib/detector/rules";
import type { TemplatePack } from "@/lib/content";
import { factsAsNoteText, mergeFacts, summarize, uniq } from "@/lib/vault/readForMe";
import { decryptCaseNotes, encryptCaseNotes, getSodium, type UnlockedVaultKeys } from "@/lib/crypto";

const lex = compileLexicon(lexiconJson as LexiconJson);
const en = templatesEn as unknown as TemplatePack;
const run = (text: string) => summarize(text, detectOnDevice(text, lex, null), en, en);

describe("read it for me (on device)", () => {
  it("speaks in template sentences and never repeats the message", () => {
    const text = "send 5000 birr in 24 hours or I will post your photos. telegram @synthetic_user";
    const out = run(text);
    expect(out.sentences[0]).toBe(en.summary.intro.text);
    expect(out.sentences).toContain(en.summary["code.PAYMENT_DEMAND"].text);
    expect(out.sentences.join(" ")).not.toContain("post your photos");
    expect(out.facts.platform).toBe("telegram");
    expect(out.facts.senders).toEqual(["@synthetic_user"]);
    expect(out.facts.amounts.join(" ")).toMatch(/5000/);
  });

  it("says nothing was found for a harmless message", () => {
    const out = run("see you at the library tomorrow");
    expect(out.sentences).toContain(en.summary.none.text);
  });

  it("finds t.me links and timestamps", () => {
    const out = run("message from t.me/synthetic_channel at 2026-11-02 14:30");
    expect(out.facts.senders).toContain("t.me/synthetic_channel");
    expect(out.facts.timestamps).toEqual(["2026-11-02 14:30"]);
  });

  it("uniq drops values contained in a longer one, like the backend", () => {
    expect(uniq(["24 hours", "in 24 hours", "  ", "in 24 hours", "100 birr"])).toEqual(["in 24 hours", "100 birr"]);
  });

  it("merges facts across items and formats them for notes", () => {
    const f = mergeFacts([run("telegram @aaa_synth 100 birr").facts, run("@bbb_synth said again").facts]);
    expect(f.senders).toEqual(["@aaa_synth", "@bbb_synth"]);
    const note = factsAsNoteText(f, { platform: "P", senders: "S", amounts: "A", deadlines: "D", timestamps: "T" });
    expect(note).toContain("S: @aaa_synth, @bbb_synth");
  });
});

describe("case notes encryption", () => {
  async function keysFor(userId: string): Promise<UnlockedVaultKeys> {
    const s = await getSodium();
    const kp = s.crypto_box_keypair();
    return {
      userId,
      slot: "primary",
      publicKey: kp.publicKey,
      privateKey: kp.privateKey,
      senderHmacKey: s.randombytes_buf(32),
    } as UnlockedVaultKeys;
  }
  const user = "11111111-1111-4111-8111-111111111111";
  const caseA = "22222222-2222-4222-8222-222222222222";
  const caseB = "33333333-3333-4333-8333-333333333333";

  it("round-trips and the ciphertext holds no plaintext", async () => {
    const keys = await keysFor(user);
    const ct = await encryptCaseNotes("synthetic note: met advocate", caseA, keys);
    expect(ct).not.toContain("synthetic");
    expect(await decryptCaseNotes(ct, caseA, keys)).toBe("synthetic note: met advocate");
  });

  it("is bound to its case (AAD): moving notes to another case fails", async () => {
    const keys = await keysFor(user);
    const ct = await encryptCaseNotes("synthetic", caseA, keys);
    await expect(decryptCaseNotes(ct, caseB, keys)).rejects.toThrow();
  });
});
