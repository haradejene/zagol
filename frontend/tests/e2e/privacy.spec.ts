import { expect, test, type Page } from "@playwright/test";
import { assertNothingPersisted, CANARY, waitForServiceWorker, watchNetwork } from "./audit";

const BASE = `http://127.0.0.1:${process.env.E2E_PORT ?? 3100}`;
const PUBLIC_PAGES = ["/", "/detector", "/guides", "/privacy", "/login", "/register"];

const PIN = "482915";
const DURESS_PIN = "771199";

async function registerCodeAccount(page: Page) {
  await page.goto("/register");
  await page.getByLabel("Secret login passphrase").fill("synthetic test passphrase 4471");
  await page.getByLabel("Vault encryption PIN").fill(PIN);
  await page.getByLabel("Optional duress PIN").fill(DURESS_PIN);
  await page.getByRole("button", { name: "Create account" }).click();
  await page.getByLabel("I have saved my account code and secret login passphrase.").check({ timeout: 60_000 });
  await page.getByRole("button", { name: "Continue to your dashboard" }).click();
  await page.waitForURL(/\/dashboard/);
}

/** The PIN lock appears after every full page load (keys live in memory only). */
async function unlock(page: Page, pin: string) {
  await expect(page.getByRole("heading", { name: "Enter your PIN" })).toBeVisible();
  await page.getByLabel("PIN", { exact: true }).fill(pin);
  await page.getByRole("button", { name: "Unlock" }).click();
  await expect(page.getByRole("heading", { name: "Enter your PIN" })).toBeHidden({ timeout: 30_000 });
}

test("public pages: only same-origin requests, nothing persisted", async ({ page }) => {
  const net = watchNetwork(page, BASE);
  for (const path of PUBLIC_PAGES) {
    await page.goto(path);
    await expect(page.locator("body")).toBeVisible();
  }
  await waitForServiceWorker(page);
  for (const path of PUBLIC_PAGES) await page.goto(path);
  net.assertClean();
  await assertNothingPersisted(page);
});

test("detector: the checked text is never persisted or put in a URL", async ({ page }) => {
  const net = watchNetwork(page, BASE);
  await page.goto("/detector");
  await waitForServiceWorker(page);
  await page
    .getByPlaceholder("Paste the suspicious message")
    .fill(`send me money or I will post your photos ${CANARY}`);
  await page.getByRole("button", { name: /Quick Check/ }).click();
  await page.waitForTimeout(2_000);
  net.assertClean();
  await assertNothingPersisted(page);
});

test("detector: the quick check runs on the device, offline, with no network at all", async ({ page, context }) => {
  await page.goto("/detector");
  await waitForServiceWorker(page);
  // The verified model is fetched once and kept for offline use.
  await expect(page.getByTestId("model-state")).toHaveText("Works offline", { timeout: 20_000 });
  await context.setOffline(true);
  const during: string[] = [];
  page.on("request", (req) => during.push(req.url()));
  await page
    .getByPlaceholder("Paste the suspicious message")
    .fill(`send 5000 birr or I will post your photos to everyone ${CANARY}`);
  const started = Date.now();
  await page.getByRole("button", { name: /Quick Check/ }).click();
  await expect(page.getByText("Checked on this device.")).toBeVisible({ timeout: 2_000 });
  expect(Date.now() - started).toBeLessThan(2_000);
  await expect(page.getByText(/payment demand/i)).toBeVisible();
  expect(during, "requests during an offline check").toEqual([]);
  await assertNothingPersisted(page);
  await context.setOffline(false);
});

test("detector: a screenshot is read on the device; the image never leaves", async ({ page }) => {
  test.setTimeout(120_000);
  const net = watchNetwork(page, BASE);
  const requests: Array<{ url: string; method: string }> = [];
  page.on("request", (req) => requests.push({ url: req.url(), method: req.method() }));
  await page.goto("/detector");
  // A synthetic screenshot, drawn in the page (no real data).
  const png = await page.evaluate(() => {
    const c = document.createElement("canvas");
    c.width = 900;
    c.height = 160;
    const ctx = c.getContext("2d")!;
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, c.width, c.height);
    ctx.fillStyle = "#000";
    ctx.font = "40px Arial, sans-serif";
    ctx.fillText("send 5000 birr or I will post", 30, 70);
    ctx.fillText("your photos to everyone", 30, 125);
    return c.toDataURL("image/png").split(",")[1];
  });
  await page.getByLabel("Screenshot", { exact: true }).setInputFiles({
    name: "synthetic.png",
    mimeType: "image/png",
    buffer: Buffer.from(png, "base64"),
  });
  await page.getByRole("button", { name: "Read text", exact: true }).click();
  const read = page.getByLabel("Text read from the screenshot");
  await expect(read).toHaveValue(/birr/i, { timeout: 90_000 });
  await page.getByRole("button", { name: "Check this text" }).click();
  await expect(page.getByText("Checked on this device.")).toBeVisible();

  // Only the self-hosted engine files were fetched; no upload and no API call for the image.
  expect(requests.filter((r) => r.method !== "GET"), "uploads").toEqual([]);
  expect(requests.filter((r) => new URL(r.url).pathname.startsWith("/api/v1/detect")), "detector API calls").toEqual([]);
  expect(requests.some((r) => r.url.includes("/models/ocr/lang/eng.traineddata.gz"))).toBe(true);
  net.assertClean();
  const dbs = await page.evaluate(async () => (await indexedDB.databases()).map((d) => d.name));
  // Only the service worker's cache-expiry bookkeeping; tesseract's keyval-store is never created.
  expect(dbs.filter((n) => n !== "serwist-expiration"), "IndexedDB after OCR").toEqual([]);
  await assertNothingPersisted(page);
});

// Signed-in flows share ONE registered session: the backend allows 5 code registrations per
// client per hour (auth-code-reg), and vault keys live only in this page's memory.
test.describe.serial("signed in", () => {
  let page: Page;
  let net: ReturnType<typeof watchNetwork>;

  test.beforeAll(async ({ browser }) => {
    page = await browser.newPage();
    net = watchNetwork(page, BASE);
    await registerCodeAccount(page);
    await waitForServiceWorker(page);
  });

  test.afterAll(async () => {
    await page.close();
  });

  test("vault: a sealed item never lands in storage, caches or URLs", async () => {
    // Client-side navigation: keys unlocked at registration stay in memory, like for a real user.
    await page.getByRole("link", { name: "Evidence Vault" }).first().click();
    await page.getByRole("button", { name: "New Encrypted Case" }).click({ timeout: 60_000 });
    await page.getByLabel("Case Title (encrypted before upload)").fill(`Case ${CANARY}`);
    await page.getByRole("button", { name: "Create Encrypted Case" }).click();
    await page.getByText(`Case ${CANARY}`).first().click();
    await page.getByRole("button", { name: "Add Sealed Item" }).click();
    await page.getByPlaceholder("Paste abusive message text or URL").fill(`threat text ${CANARY}`);
    await page.getByRole("button", { name: "Encrypt & Upload" }).click();
    await expect(page.getByRole("button", { name: "Encrypt & Upload" })).toBeHidden({ timeout: 30_000 });
    net.assertClean();
    await assertNothingPersisted(page);
  });

  test("notes: encrypted on the phone, the server only ever sees ciphertext", async () => {
    const puts: string[] = [];
    page.on("request", (req) => {
      if (req.method() === "PUT" && req.url().includes("/notes")) puts.push(req.postData() ?? "");
    });
    const notes = page.getByLabel("My notes (encrypted before saving)");
    await expect(notes).toBeEnabled({ timeout: 30_000 });
    await notes.fill(`note ${CANARY}`);
    await page.getByRole("button", { name: "Save notes" }).click();
    await expect(page.getByText(/^Saved \d/)).toBeVisible({ timeout: 30_000 });
    expect(puts.length).toBe(1);
    expect(puts[0]).not.toContain(CANARY);
    expect(JSON.parse(puts[0]).notes_ct).toMatch(/^[A-Za-z0-9_-]+$/);
    // What the server returns is ciphertext too.
    const caseId = await page.evaluate(() =>
      document.querySelector("[id^=notes-]")?.id.replace("notes-", ""),
    );
    const stored = await page.request.get(`/api/v1/cases/${caseId}/notes`);
    expect(await stored.text()).not.toContain(CANARY);
    await assertNothingPersisted(page);
  });

  test("read it for me: a neutral summary, made on the phone", async () => {
    await page.getByRole("button", { name: "Read it for me" }).first().click();
    await expect(page.getByText("Neutral summary (the original message stays hidden):")).toBeVisible({ timeout: 30_000 });
    await page.getByRole("button", { name: "Close summary" }).click();
  });

  test("offline: a new item is sealed and queued, then uploads when back online", async () => {
    const context = page.context();
    await context.setOffline(true);
    await page.getByRole("button", { name: "Add Sealed Item" }).click();
    await page.getByPlaceholder("Paste abusive message text or URL").fill(`offline text ${CANARY}`);
    await page.getByRole("button", { name: "Encrypt & Upload" }).click();
    await expect(page.getByText("1 item(s) waiting to upload")).toBeVisible({ timeout: 30_000 });
    // Only ciphertext waits on the phone: the canary is in no storage, IndexedDB included.
    const dbs = await page.evaluate(async () => (await indexedDB.databases()).map((d) => d.name));
    expect(dbs).toContain("zagol-outbox");
    await assertNothingPersisted(page);
    await context.setOffline(false);
    await expect(page.getByText("1 saved item(s) uploaded.")).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText(/waiting to upload/)).toHaveCount(0);
    net.assertClean();
  });

  test("PIN lock: a reload locks the vault; a wrong PIN is refused", async () => {
    await page.goto("/dashboard/evidence");
    await expect(page.getByText(`Case ${CANARY}`)).toHaveCount(0);
    await page.getByLabel("PIN", { exact: true }).fill("000000");
    await page.getByRole("button", { name: "Unlock" }).click();
    await expect(page.getByText("That PIN did not open the vault")).toBeVisible({ timeout: 30_000 });
    await page.getByLabel("PIN", { exact: true }).fill(PIN);
    await page.getByRole("button", { name: "Unlock" }).click();
    await expect(page.getByText(`Case ${CANARY}`).first()).toBeVisible({ timeout: 30_000 });
  });

  test("duress PIN opens a decoy vault that gives no hint of the real one", async () => {
    await page.goto("/dashboard/evidence");
    await unlock(page, DURESS_PIN);
    await expect(page.getByRole("button", { name: "New Encrypted Case" })).toBeVisible();
    const body = await page.locator("main").innerText();
    expect(body).not.toContain(CANARY);
    expect(body).not.toMatch(/Encrypted Case \(|alternate|decoy|duress/i);
    // The dashboard counts come from the decoy vault too.
    await page.getByRole("link", { name: "Home" }).first().click();
    await expect(page.getByText("Vault cases")).toBeVisible();
    expect(await page.locator("main").innerText()).not.toContain(CANARY);
    // Back to the real vault.
    await page.goto("/dashboard/evidence");
    await unlock(page, PIN);
    await expect(page.getByText(`Case ${CANARY}`).first()).toBeVisible({ timeout: 30_000 });
  });

  test("share target: content is handed over by the service worker, never via the URL", async () => {
    const landed = await page.evaluate(async (canary) => {
      const form = new FormData();
      form.set("title", "shared");
      form.set("text", `shared text ${canary}`);
      const res = await fetch("/dashboard/share-target", { method: "POST", body: form });
      return res.url;
    }, CANARY);
    const url = new URL(landed);
    expect(url.pathname).toBe("/dashboard/share-target");
    expect([...url.searchParams.keys()]).toEqual(["sid"]);
    expect(landed.includes(CANARY)).toBe(false);

    await page.goto(landed);
    await unlock(page, PIN); // the id waits in the service worker until the vault is open
    await expect(page.getByText(`shared text ${CANARY}`)).toBeVisible();
    await expect(page).toHaveURL(/\/dashboard\/share-target$/); // id removed from the address bar

    // The id is single-use: opening it again shows "no longer available".
    await page.goto(landed);
    await unlock(page, PIN);
    await expect(page.getByText(/no longer available/)).toBeVisible();

    net.assertClean();
    await assertNothingPersisted(page);
  });

  test("Lock now drops decrypted content from the page", async () => {
    await page.goto("/dashboard/evidence");
    await unlock(page, PIN);
    await expect(page.getByText(`Case ${CANARY}`).first()).toBeVisible({ timeout: 30_000 });
    await page.getByRole("link", { name: "Settings" }).first().click();
    await page.getByRole("button", { name: "Lock now" }).click();
    await expect(page.getByRole("heading", { name: "Enter your PIN" })).toBeVisible();
    expect(await page.content()).not.toContain(CANARY);
  });

  // Runs last: it signs this account out everywhere.
  test("panic wipe clears the device and signs out every session", async () => {
    await unlock(page, PIN);
    await page.getByRole("button", { name: "Panic wipe…" }).click();
    await expect(page.getByText("Your encrypted evidence stays on the server")).toBeVisible();
    await page.getByRole("button", { name: "Wipe this device now" }).click();
    await page.waitForURL(/\/wiped$/, { timeout: 15_000 });
    await expect(page.getByText("This device is wiped and every device is signed out.")).toBeVisible();
    // /wiped is a public page, so the offline service worker comes back with static files only.
    const left = await page.evaluate(() => ({
      local: Object.keys(localStorage),
      session: Object.keys(sessionStorage),
    }));
    expect(left).toEqual({ local: [], session: [] });
    await assertNothingPersisted(page);
    const me = await page.request.get("/api/v1/me");
    expect(me.status()).toBe(401);
    net.assertClean();
  });
});
