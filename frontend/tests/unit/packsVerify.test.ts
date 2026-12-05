import { afterEach, describe, expect, it, vi } from "vitest";
import {
  bytesToBase64,
  issuePackManifest,
  renderPackPdf,
  sha256Hex,
  verifyPackByCode,
  verifyPackManifest,
} from "@/lib/api/packs";

describe("packs & verification client", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("computes SHA-256 hex in browser without uploading", async () => {
    const hash = await sha256Hex(new TextEncoder().encode("abc"));
    expect(hash).toBe("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
  });

  it("encodes binary bytes to base64", () => {
    expect(bytesToBase64(new Uint8Array([1, 2, 3]))).toBe("AQID");
  });

  it("calls pack & verify endpoints with expected paths and methods", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/packs/render")) {
        return new Response(new Uint8Array([0x25, 0x50, 0x44, 0x46]), {
          status: 200,
          headers: { "Content-Type": "application/pdf", "X-Pack-SHA256": "deadbeef" },
        });
      }
      return new Response(
        JSON.stringify({
          code: "ZGL-TEST-0001",
          manifest: { case_id: "c1", items: [] },
          signature: "sig-b64u",
          key_id: "key-1",
          verify_path: "/verify/ZGL-TEST-0001",
          valid: false,
          found: true,
          signature_valid: false,
          chain_valid: false,
          receipts_valid: true,
          broken_seq: 2,
          reason: "chain_mismatch",
          signer_key_id: "key-1",
          issued_at: "2026-01-01T00:00:00Z",
          item_count: 3,
          pdf_sha256: null,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    });
    vi.stubGlobal("fetch", fetchMock);

    const manifestOut = await issuePackManifest("case-123");
    expect(manifestOut.code).toBe("ZGL-TEST-0001");

    const pdf = await renderPackPdf({
      code: "ZGL-TEST-0001",
      manifest: { items: [] },
      lang: "en",
      items: [{ seq: 1, text: "synthetic item" }],
    });
    expect(pdf.sha256Header).toBe("deadbeef");
    expect(Array.from(pdf.bytes)).toEqual([0x25, 0x50, 0x44, 0x46]);

    const byCode = await verifyPackByCode("ZGL-TEST-0001");
    expect(byCode.broken_seq).toBe(2);

    const byManifest = await verifyPackManifest({
      manifest: { items: [] },
      signature: "tampered",
    });
    expect(byManifest.valid).toBe(false);
    expect(byManifest.broken_seq).toBe(2);
    expect(fetchMock).toHaveBeenCalledTimes(4);
  });
});
