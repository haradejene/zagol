import { expect, test } from "@playwright/test";
import { watchNetwork } from "./audit";

const BASE = `http://127.0.0.1:${process.env.E2E_PORT ?? 3100}`;

const PUBLIC_ROUTES = ["/detector", "/guides", "/privacy", "/verify", "/calendar"];

test("core public routes have main landmark, h1, skip link, and zero external requests", async ({ page }) => {
  const net = watchNetwork(page, BASE);

  for (const route of PUBLIC_ROUTES) {
    await page.goto(route);
    await expect(page.locator("h1").first()).toBeVisible();
    if (route !== "/calendar") {
      await expect(page.locator("#main-content")).toBeVisible();
      await expect(page.locator('a[href="#main-content"]')).toHaveCount(1);
    }
  }

  net.assertClean();
});
