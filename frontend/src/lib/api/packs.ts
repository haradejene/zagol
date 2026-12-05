import type { PackManifestOut, RenderIn, VerifyIn, VerifyOut } from "@/types";
import { apiBlobWithHeaders, apiRequest } from "./client";

/** Issues a signed metadata-only manifest for a case. */
export async function issuePackManifest(caseId: string): Promise<PackManifestOut> {
  return apiRequest<PackManifestOut>(`/cases/${caseId}/manifest`, {
    method: "POST",
  });
}

/**
 * Renders a court-ready PDF in memory from client-supplied plaintext items and manifest.
 * Returns the raw PDF bytes and the server-computed X-Pack-SHA256 header if present.
 */
export async function renderPackPdf(
  payload: RenderIn,
): Promise<{ bytes: Uint8Array; sha256Header: string | null }> {
  const { bytes, headers } = await apiBlobWithHeaders("/packs/render", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return {
    bytes,
    sha256Header: headers.get("X-Pack-SHA256"),
  };
}

/** Public verification by short verification code (anonymous). */
export async function verifyPackByCode(code: string): Promise<VerifyOut> {
  return apiRequest<VerifyOut>(`/verify/${encodeURIComponent(code.trim())}`);
}

/** Public verification of a downloaded manifest + signature JSON (anonymous). */
export async function verifyPackManifest(payload: VerifyIn): Promise<VerifyOut> {
  return apiRequest<VerifyOut>("/verify", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Computes lowercase hex SHA-256 in the browser without uploading any bytes. */
export async function sha256Hex(bytes: Uint8Array): Promise<string> {
  const copy = new Uint8Array(bytes.byteLength);
  copy.set(bytes);
  const digest = await crypto.subtle.digest("SHA-256", copy.buffer);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

/** Encodes raw bytes to standard base64 for RenderItemIn.image_b64. */
export function bytesToBase64(bytes: Uint8Array): string {
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}
