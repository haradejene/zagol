import { expect, test } from "@playwright/test";
import { watchNetwork } from "./audit";

const BASE = `http://127.0.0.1:${process.env.E2E_PORT ?? 3100}`;

test("public /circle/accept accepts a trusted circle invitation token", async ({ page }) => {
  const net = watchNetwork(page, BASE);

  await page.route("**/api/v1/circle/invitations/accept", async (route) => {
    const body = route.request().postDataJSON() as { token: string };
    expect(body.token).toBe("synthetic-invite-token-123456");
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        accepted: true,
        linked_account: false,
      }),
    });
  });

  await page.goto("/circle/accept?token=synthetic-invite-token-123456");
  await expect(page.getByRole("heading", { level: 1, name: /Accept Invitation/i })).toBeVisible();
  await page.getByRole("button", { name: "Accept Invitation" }).click();
  await expect(page.getByText("Invitation accepted.")).toBeVisible();

  net.assertClean();
});
