import { describe, expect, it } from "vitest";
import {
  SHARE_FILES_FIELD,
  ShareStore,
  isShareId,
  payloadFromFormData,
} from "@/lib/pwa/shareStore";
import manifest from "../../public/manifest.json";

const payload = { title: "t", text: "synthetic shared text", url: "", files: [] };

describe("share target hand-off (CLAUDE.md rule 3: no plaintext in URLs)", () => {
  it("hands a payload over exactly once", () => {
    const store = new ShareStore();
    const id = store.put(payload);
    expect(isShareId(id)).toBe(true);
    expect(id).not.toContain("synthetic");
    expect(store.take(id)).toEqual(payload);
    expect(store.take(id)).toBeNull();
  });

  it("expires unclaimed payloads", () => {
    let now = 1_000;
    const store = new ShareStore(() => now, () => crypto.randomUUID(), 100);
    const id = store.put(payload);
    now += 101;
    expect(store.take(id)).toBeNull();
    expect(store.size).toBe(0);
  });

  it("reads the fields the manifest declares, including shared files", async () => {
    const form = new FormData();
    form.set("title", "a");
    form.set("text", "b");
    form.set("url", "https://example.invalid/post");
    form.append(SHARE_FILES_FIELD, new File([new Uint8Array([1, 2])], "x.png", { type: "image/png" }));
    const parsed = await payloadFromFormData(form);
    expect(parsed).toMatchObject({ title: "a", text: "b", url: "https://example.invalid/post" });
    expect(parsed.files).toHaveLength(1);
    expect(manifest.share_target.params.files[0].name).toBe(SHARE_FILES_FIELD);
  });

  it("accepts only UUID share ids", () => {
    expect(isShareId(null)).toBe(false);
    expect(isShareId("hello world")).toBe(false);
    expect(isShareId(crypto.randomUUID())).toBe(true);
  });
});
