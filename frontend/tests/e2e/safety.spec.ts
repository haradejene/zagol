import { expect, test } from "@playwright/test";
import { watchNetwork } from "./audit";

const BASE = `http://127.0.0.1:${process.env.E2E_PORT ?? 3100}`;

test("disguise calendar: neutral, working converter, secret long-press opens the app", async ({ page }) => {
  const net = watchNetwork(page, BASE);
  await page.goto("/calendar");
  await expect(page).toHaveTitle("Calendar");
  await expect(page.locator('link[rel="manifest"]')).toHaveAttribute("href", "/calendar.webmanifest");
  expect((await page.locator("body").innerText()).toLowerCase()).not.toContain("zagol");
  await expect(page.locator('[aria-current="date"]')).toHaveCount(1);

  // Gregorian 11 September 2024 is 1 Meskerem 2017.
  await page.getByRole("spinbutton", { name: "Day" }).fill("11");
  await page.getByRole("combobox", { name: "Month" }).selectOption("9");
  await page.getByRole("spinbutton", { name: "Year" }).fill("2024");
  await expect(page.getByRole("status")).toHaveText("1 Meskerem 2017");

  // Holding the month name for 2 seconds opens the real app (sign-in when signed out).
  const title = page.getByRole("heading", { level: 1 });
  await title.hover();
  await page.mouse.down();
  await page.waitForTimeout(2_300);
  await page.mouse.up();
  await page.waitForURL(/\/(login|dashboard)/);
  net.assertClean();
});

test("holding Quick Exit wipes the device and leaves, even offline", async ({ page, context }) => {
  // The exit lands on a neutral external page; stub it so the test stays offline.
  await page.route("https://www.google.com/**", (route) =>
    route.fulfill({ status: 200, contentType: "text/html", body: "<title>weather</title>" }),
  );
  await page.goto("/privacy");
  await page.evaluate(() => {
    localStorage.setItem("zagol_locale", "am");
    sessionStorage.setItem("probe", "1");
  });
  await context.setOffline(true); // the local wipe must not depend on the server
  // The page re-renders in Amharic, so accept either label.
  const exit = page.getByRole("button", { name: /Quick Exit|ፈጣን መውጫ|ውጣ/ }).first();
  await exit.hover();
  // The exit navigation starts only after the wipe has finished. Offline it cannot load (the app
  // is already hidden), so wait for the attempt rather than the page.
  const exitAttempt = page.waitForRequest(/google\.com/, { timeout: 15_000 });
  await page.mouse.down();
  await exitAttempt;
  await page.mouse.up();
  await context.setOffline(false);
  await page.goto("/privacy");
  expect(await page.evaluate(() => localStorage.getItem("zagol_locale"))).toBeNull();
  expect(await page.evaluate(() => sessionStorage.getItem("probe"))).toBeNull();
});

test("a tap on Quick Exit leaves without wiping the language", async ({ page }) => {
  await page.route("https://www.google.com/**", (route) =>
    route.fulfill({ status: 200, contentType: "text/html", body: "<title>weather</title>" }),
  );
  await page.goto("/privacy");
  await page.evaluate(() => localStorage.setItem("zagol_locale", "en"));
  await page.getByRole("button", { name: "Quick Exit" }).first().click();
  await page.waitForURL(/google\.com/);
  await page.goto("/privacy");
  expect(await page.evaluate(() => localStorage.getItem("zagol_locale"))).toBe("en");
});
