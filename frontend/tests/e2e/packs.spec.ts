import { expect, test } from "@playwright/test";
import { watchNetwork } from "./audit";

const BASE = `http://127.0.0.1:${process.env.E2E_PORT ?? 3100}`;

// These tests mock the API with page.route. A service worker would forward the request to the
// real backend instead (page.route cannot see it), so keep it out of this file.
test.use({ serviceWorkers: "block" });

test("public /verify shows broken_seq for a tampered manifest upload", async ({ page }) => {
  const net = watchNetwork(page, BASE);

  await page.route("**/api/v1/verify", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        valid: false,
        found: true,
        signature_valid: false,
        chain_valid: false,
        receipts_valid: true,
        broken_seq: 2,
        reason: "chain_mismatch",
        signer_key_id: "key-dev-1",
        issued_at: "2026-01-01T00:00:00Z",
        item_count: 3,
        code: "ZGL-TEST-1234",
        pdf_sha256: null,
      }),
    });
  });

  await page.goto("/verify");
  await expect(page.getByRole("heading", { level: 1, name: /Verify an Evidence Pack/i })).toBeVisible();

  await page.getByRole("textbox", { name: "Manifest JSON" }).fill(
    JSON.stringify({
      manifest: { case_id: "c-1", items: [{ seq: 1 }, { seq: 2, tampered: true }] },
      signature: "tampered-sig",
    }),
  );
  await page.getByRole("button", { name: "Verify Manifest" }).click();

  await expect(page.getByText("Tampered / Invalid")).toBeVisible();
  await expect(page.getByText(/First broken or tampered item detected at sequence #2\./)).toBeVisible();
  await expect(page.getByText("chain_mismatch")).toBeVisible();

  net.assertClean();
});

test("public /verify/[code] looks up and displays intact pack details", async ({ page }) => {
  const net = watchNetwork(page, BASE);

  await page.route("**/api/v1/verify/ZGL-TEST-9999", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        valid: true,
        found: true,
        signature_valid: true,
        chain_valid: true,
        receipts_valid: true,
        broken_seq: null,
        reason: null,
        signer_key_id: "key-dev-1",
        issued_at: "2026-01-01T00:00:00Z",
        item_count: 2,
        code: "ZGL-TEST-9999",
        pdf_sha256: "abcdef0123456789",
      }),
    });
  });

  const respPromise = page.waitForResponse("**/api/v1/verify/ZGL-TEST-9999");
  await page.goto("/verify/ZGL-TEST-9999");
  await respPromise;
  await expect(page.getByText("Intact", { exact: true })).toBeVisible();
  await expect(page.locator("h2", { hasText: /Verified/i })).toBeVisible();
  await expect(page.getByText("abcdef0123456789")).toBeVisible();

  net.assertClean();
});
