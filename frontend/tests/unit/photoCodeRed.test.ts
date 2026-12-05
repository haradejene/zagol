import { afterEach, describe, expect, it, vi } from "vitest";
import {
  checkPhotoHash,
  createTakedownPack,
  deletePhotoHash,
  getCodeRedSteps,
  listPhotoHashes,
  registerPhotoHash,
  setGroupBlocklist,
} from "@/lib/api/photoProtection";

describe("photo shield & code red client", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("sends only perceptual hash hex (never image bytes) to /photo/hashes and /photo/check", async () => {
    const bodies: string[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (init?.body) bodies.push(String(init.body));
      const url = String(input);
      if (url.includes("/codered/steps")) {
        return new Response(
          JSON.stringify({
            language: "en",
            fallback: false,
            steps: ["Pause and save evidence"],
            honest_limits: "Hashes match exact or near-identical crops.",
            stopncii_url: "https://stopncii.org/",
            take_it_down_url: "https://takeitdown.ncmec.org/",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.includes("/codered/takedown-pack")) {
        return new Response(
          JSON.stringify({
            language: "en",
            fallback: false,
            needs_native_review: false,
            packs: [
              {
                platform: "tiktok",
                report_category: "Non-consensual intimate imagery",
                text: "Report text",
                last_verified: "2026-12-01",
                todo_verify: true,
                followup_at: "2026-12-08T00:00:00Z",
                auto_submitted: false,
              },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (init?.method === "DELETE") {
        return new Response(null, { status: 204 });
      }
      return new Response(
        JSON.stringify({
          id: "h-1",
          algo: "dhash",
          hash_hex: "0123456789abcdef",
          share_with_groups: false,
          created_at: "2026-12-01T00:00:00Z",
          matched: true,
          best_similarity: 0.94,
          min_distance: 4,
          matches: [],
          honest_limits: "Honest limits",
          stopncii_guidance: "Use StopNCII",
          stopncii_url: "https://stopncii.org/",
          enabled: true,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    });
    vi.stubGlobal("fetch", fetchMock);

    await registerPhotoHash({
      algo: "dhash",
      hash_hex: "0123456789abcdef",
      share_with_groups: false,
      under_18: false,
      lang: "en",
    });
    await checkPhotoHash({
      algo: "dhash",
      hash_hex: "0123456789abcdef",
      under_18: false,
      lang: "en",
    });
    await listPhotoHashes();
    await deletePhotoHash("h-1");
    await setGroupBlocklist({ telegram_chat_id: -100123, enabled: true });

    const steps = await getCodeRedSteps("en");
    expect(steps.steps).toHaveLength(1);

    const pack = await createTakedownPack({
      platforms: ["tiktok"],
      urls: ["https://example.invalid/post"],
      account_handles: ["@synthetic"],
      date_first_seen: "2026-12-01",
      neutral_summary: "Synthetic test",
      lang: "en",
    });
    expect(pack.packs[0].auto_submitted).toBe(false);

    // Ensure no image bytes / data URIs appear in any request body.
    for (const raw of bodies) {
      expect(raw).not.toContain("data:image");
      expect(raw).not.toContain("image_b64");
    }
    const registerPayload = JSON.parse(bodies[0]) as Record<string, unknown>;
    expect(registerPayload.hash_hex).toMatch(/^[0-9a-f]{16}$/);
  });
});
