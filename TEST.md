# Zagol manual test plan

Test every page and feature of the deployed app, one at a time. Each test gives the steps
("How") and what you should see ("Expected").

**Rules while testing**
- Use **synthetic text only**. Never paste real messages, names or photos.
- Use this sample threat text when a test needs one:
  `SYNTHETIC TEST: Send me 5000 birr by tonight or I will post your photos on Telegram. @fake_user_123`
- Use a desktop browser (Chrome) for most tests. Use a phone for the install, share and offline tests.
- Mark each test ✅ / ❌ and write down what you saw if it fails.

---

## 0. Setup

| What | Value |
|---|---|
| Frontend | `http://zagol-app-dvoe.vercel.app/` (called **APP** below) |
| Backend | `https://zagol-api.onrender.com` (called **API** below) |

### 0.1 Wake the backend
- **How:** open `API/readyz`. The first request after 15 minutes idle can take 30 to 60 seconds.
- **Expected:** JSON with `db`, `redis` and `storage` all ok. (`API/` on its own shows a 404 JSON. That is normal.)

### 0.2 The frontend reaches the backend
- **How:** while signed out, open `APP/api/v1/me`.
- **Expected:** a JSON error from the backend saying you are not signed in (401). That proves the proxy works.
  If you get a Vercel error page or a 404 HTML page, check `BACKEND_ORIGIN` in Vercel.

---

## 1. Public pages (not signed in)

### 1.1 Home page
- **How:** open `APP/`.
- **Expected:** the home page loads with no console errors. The Quick Exit button is visible.
  In DevTools → Network, every request goes to APP (no third-party domains).

### 1.2 Quick Exit (every screen)
- **How:** on any page, press the Quick Exit button (or press `Esc` twice if enabled).
- **Expected:** you leave Zagol at once for a neutral site. Pressing Back does not show the Zagol page you were on.

### 1.3 Guides
- **How:** open `APP/guides`.
- **Expected:** the safety guides list loads. Open one and it shows its content.

### 1.4 Privacy page
- **How:** open `APP/privacy`.
- **Expected:** the privacy explanation loads.

### 1.5 Language switch
- **How:** switch the language to Amharic, then Afaan Oromoo, then Tigrinya, then back to English.
- **Expected:** text changes language. Some local text may be marked as needing native review. Nothing breaks.

---

## 2. Anonymous Threat Detector (`APP/detector`)

### 2.1 Quick check on the phone
- **How:** paste the sample text into **Message**, press **Check this text**.
- **Expected:** a result with a risk level (high or critical for the sample), reasons, a confidence,
  and the "AI can be wrong" note. It shows **"Basic check"** because the Stage 1 model is not deployed (see section 16).
  Network tab: **no request** is sent for this check.

### 2.2 Harmless text
- **How:** paste `SYNTHETIC TEST: See you at the café tomorrow at 3.` → **Check this text**.
- **Expected:** a low or none risk level.

### 2.3 Offline check
- **How:** DevTools → Network → Offline. Paste the sample text → **Check this text**.
- **Expected:** it still works (the check runs on the device).

### 2.4 Deep check (consent first)
- **How:** back online. Paste the sample text. Optional: type `Selam, Dawit` in **Names to hide**.
  Press **Preview what would be shared**.
- **Expected:** a preview shows the text with names, phones and handles masked. Nothing is sent yet.
- **How:** press **Run deeper check** (or **Check on server**).
- **Expected:** one request to `/api/v1/detect`. A deeper result with category, severity and guidance.
  If Gemini is down or the key is wrong, you get the basic result with a note that the simpler check was used.

### 2.5 Screenshot reading
- **How:** take a screenshot of the sample text (synthetic), choose it under **Screenshot**, press **Read text**.
- **Expected:** the text appears in **Text read from the screenshot** (it is read on the phone). You can then check it.
- **How:** press **Read it on our server instead** / **Read on server**.
- **Expected:** server OCR is off on Render (`OCR_ENABLED=false`), so you get a clear "not available" message. This is expected.

### 2.6 Save as evidence
- **How:** after a check, press **Save as evidence**.
- **Expected:** if you are not signed in, you are asked to sign in or register. If you are signed in, the item is sealed into your vault (check it in section 5).

---

## 3. Accounts

### 3.1 Register with a code account
- **How:** open `APP/register` → **Anonymous Code Account**. Fill in **Secret Login Passphrase**,
  **Vault Encryption PIN** and optionally **Optional Duress PIN (Decoy Vault)** (use a different PIN).
  Press **Create Protected Account**.
- **Expected:** the **Save Your Account Code** screen shows a code like `XXXX-XXXX-XXXX-XXXX`.
  **Write it down. You cannot recover it.** Press **Enter Encrypted Dashboard** → you reach `/dashboard`.

### 3.2 Register with a phone (OTP)
- **How:** **Phone OTP Account** → enter a phone number → enter the **6-Digit SMS OTP**.
- **Expected:** this works only if an SMS provider is configured. Without one, you see an error. This is expected on the free deployment; use code accounts.

### 3.3 Sign out and sign in
- **How:** sign out. Open `APP/login` → **Account Code**. Enter the **Account Code**, the **Secret Phrase / PIN**
  and the **Vault PIN**. Press **Sign In Anonymously**.
- **Expected:** you reach the dashboard and your vault is unlocked (you can open your cases).

### 3.4 Wrong password
- **How:** sign in with a wrong passphrase.
- **Expected:** a neutral error message. After many tries you get rate-limited (a "try again later" message).

### 3.5 Auto-lock
- **How:** signed in, leave the tab idle past the lock timeout (or move the app to the background on a phone).
- **Expected:** the vault locks and asks for your PIN. Cases need the PIN again before they open.

### 3.6 Duress PIN (decoy vault)
- **How:** lock the vault, then unlock it with the **duress PIN** from 3.1.
- **Expected:** a decoy (empty or harmless) vault opens. Your real cases are not shown. Nothing on screen says it is a decoy.

### 3.7 Disguise mode (calendar)
- **How:** in **Settings**, turn on disguise mode. Reload the app or open `APP/calendar`.
- **Expected:** a normal-looking calendar app. Use the unlock gesture/PIN described in Settings to get back to Zagol.

---

## 4. Dashboard (`APP/dashboard`)

### 4.1 Overview
- **How:** open the dashboard.
- **Expected:** cards and links to Evidence Vault, Photo Shield, Trusted Circle, Stalking, Assistant,
  Telegram, Verification, Community and Settings. The helpline strip is shown. Quick Exit is visible.

---

## 5. Evidence Vault (`APP/dashboard/evidence`)

### 5.1 Create a case
- **How:** create a new case named `SYNTHETIC Case 1`.
- **Expected:** the case appears in the list.

### 5.2 Add a text item
- **How:** in the case, add a text item with the sample text.
- **Expected:** the item appears with a time and a sealed/chain status. In the Network tab the upload body is
  **ciphertext only** (you cannot read the sample text in it).

### 5.3 Add a screenshot item
- **How:** add a synthetic screenshot.
- **Expected:** it shows blurred. Click to reveal it. The image is decrypted only in the browser.

### 5.4 Paste an item
- **How:** copy the sample text, then paste (Ctrl+V) on the vault page.
- **Expected:** the pasted text becomes a new item.

### 5.5 Read it for me
- **How:** on a blurred item, press **Read it for me**.
- **Expected:** a short summary in plain words (who, what threat, which platform, any handle and time),
  without you needing to look at the content.

### 5.6 Filters
- **How:** use the filters (category, severity, date, sender).
- **Expected:** the list narrows to matching items. Clearing filters shows all items again.

### 5.7 Case notes (encrypted)
- **How:** in **My notes (encrypted before saving)**, type `SYNTHETIC note` → **Save notes**.
- **Expected:** status "Saved <date>". Reload and unlock: the note is still there. In the Network tab the saved note is ciphertext.
  **Clear notes** empties it.

### 5.8 Case facts
- **How:** open the case facts panel.
- **Expected:** facts collected from the items (platforms, handles, times). You can add them to your notes.

### 5.9 Evidence checklist
- **How:** open the checklist.
- **Expected:** a list of what to collect (screenshots, links, dates…), with items ticked as you add evidence.

### 5.10 Offline queue
- **How:** DevTools → Offline. Add a text item.
- **Expected:** the item is queued (shown as waiting). Go back online: it uploads by itself and the page does **not** reload or lock.

### 5.11 Chain status / tamper evidence
- **How:** open an item's details.
- **Expected:** hash and chain status show as intact/verified.

### 5.12 Export an evidence pack
- **How:** on the case, press export (evidence pack PDF).
- **Expected:** a preview of what will go in the pack, then a PDF download. The PDF has Gregorian and Ethiopian dates,
  item hashes and a verify code / link.

### 5.13 Verify a pack (`APP/verify`)
- **How:** open `APP/verify` and enter the pack code (or open `APP/verify/<code>` from the PDF).
- **Expected:** "valid/intact" for a real code. A made-up code shows "not found / not valid".
  (The verify link in the PDF uses `PACK_VERIFY_URL` in Render; make sure it points to APP.)

### 5.14 Share with an advocate
- **How:** on a case, choose share with an advocate/organisation. Pick an organisation (you need one from section 14).
- **Expected:** a preview of exactly what is shared, then an explicit confirm. Nothing is shared without that confirm.
  The case then appears in the admin **Shared Cases Inbox** (14.5).

---

## 6. Share inbox (`APP/dashboard/share-target`)

### 6.1 Android share
- **How:** install the PWA on Android (browser menu → Install). In another app, share text or a screenshot → choose Zagol.
- **Expected:** Zagol opens on the share page with the content ready to check or save.

### 6.2 iPhone fallback
- **How:** on iPhone (or desktop) open the page directly.
- **Expected:** buttons **Paste** and **Choose screenshot**, and a box **"Or type or paste here"**. All three fill in the content.

---

## 7. Photo Shield and Code Red (`APP/dashboard/photo-protection`)

### 7.1 Protect a photo
- **How:** choose a synthetic photo (e.g. a picture of an object). Confirm the age question (18+).
- **Expected:** the photo is hashed on the device. Network tab: **only the hash** is sent, never the image.

### 7.2 Under-18 path
- **How:** choose the under-18 answer.
- **Expected:** guidance only. No hashing, no upload.

### 7.3 Check a photo
- **How:** check the same photo again.
- **Expected:** it reports a match with your protected photo.

### 7.4 Code Red
- **How:** start Code Red. Fill in the platform, account (`@account`), link (`https://...`) and date fields with fake values.
- **Expected:** step-by-step takedown steps and report templates for that platform. Nothing is sent to any platform automatically.

---

## 8. Trusted Circle (`APP/dashboard/circle`)

### 8.1 Add a contact
- **How:** add a contact by **Phone (SMS)** (`+251911000000`) or **Telegram**.
- **Expected:** the contact appears and an invite is made (a link/code to share yourself).

### 8.2 Accept an invite
- **How:** open the invite link in a private window (`APP/circle/accept?...`) and accept.
- **Expected:** the invite shows as accepted on the owner's circle page.

### 8.3 Send an alert
- **How:** send an alert to the circle.
- **Expected:** a preview first, then an explicit send. The alert text is neutral. Delivery depends on SMS/Telegram being configured.

### 8.4 Danger protocol
- **How:** open the danger protocol.
- **Expected:** human-written steps, trusted person advice and helplines (7711, 991, EWLA).

---

## 9. Stalking check-up (`APP/dashboard/stalking`)

### 9.1 Check-up
- **How:** answer the check-up questions.
- **Expected:** a list of steps (account security, location sharing, devices) ordered by risk.

### 9.2 Pile-on
- **How:** use the pile-on section if shown (many attackers at once).
- **Expected:** guidance for coordinated harassment.

---

## 10. Safety Assistant (`APP/dashboard/assistant`)

### 10.1 Ask a question
- **How:** press the quick prompt **How do I save evidence safely?**
- **Expected:** "Thinking…", then an answer with a **Sources** list (titles with "updated" dates) and a disclaimer.
  Answers come from Gemini; if Gemini fails you see "A simpler answer: the full assistant is busy right now."

### 10.2 Danger message
- **How:** press **Someone is threatening to leak my photos unless I pay**.
- **Expected:** a highlighted danger box at the top with steps, trusted person advice and helplines. It never advises paying.

### 10.3 Clear chat
- **How:** press **Clear chat**. Then reload the page.
- **Expected:** the conversation is gone both times (it is never saved).

### 10.4 Offline
- **How:** go offline and send a question.
- **Expected:** "The assistant needs a connection. Your evidence vault and safety guides still work offline."

---

## 11. Telegram bot (`APP/dashboard/telegram`)

### 11.1 Status
- **How:** open the page.
- **Expected:** the badge shows **Not linked**.

### 11.2 Link
- **How:** press **Make a code**. A code shows with a countdown ("Works once, for 9:59 more").
  Press **Copy** (or **Open the bot**). In Telegram, send `/start <code>` to your bot. Back in Zagol press **Check again**.
- **Expected:** the badge shows **Linked** and "Linked since <date>".

### 11.3 Forward a message
- **How:** in Telegram, forward the sample text to the bot.
- **Expected:** the bot replies with a risk result and saves it. The item appears in your vault (section 5).

### 11.4 Expired code
- **How:** make a code and wait 10 minutes.
- **Expected:** "That code expired. Make a new one."

### 11.5 Unlink
- **How:** press **Unlink Telegram** → **Unlink now**.
- **Expected:** "Telegram is unlinked. Evidence you already saved stays in your vault." Badge shows **Not linked**.
  Forwarding to the bot no longer saves.

### 11.6 Group protection
- **How:** add the bot to a test group as an admin, send `/protect` in the group, then post the sample text.
- **Expected:** the bot flags the message for the group admins. It does not delete it.

---

## 12. Verification, Tier 2 (`APP/dashboard/verification`)

### 12.1 Submit ID and liveness
- **How:** **ID Document Photo** (use a fake document made for testing, never a real ID) → **Start Liveness Challenge** →
  **Liveness Selfie** → **Submit for Review**.
- **Expected:** status "pending review". It appears in the admin **Verification Review Queue** (14.6).

### 12.2 Community vouching
- **How:** **Generate My Vouch Code** in account A. In account B, enter it in **Vouch for a Peer (Code)** → **Vouch**.
- **Expected:** the vouch is recorded.

### 12.3 Partner QR
- **How:** paste a token in **QR Verification Token** → **Redeem Token**.
- **Expected:** a valid token upgrades you; a fake token gives a clear error.

---

## 13. Community (`APP/dashboard/community`)

### 13.1 Access
- **How:** open the page with an account that is **not** Tier 2.
- **Expected:** "Verified Women Only". You cannot post.
- **How:** after approval (14.6), open it again.
- **Expected:** you can read and post under a pseudonym.

---

## 14. Admin portal (`APP/admin`)

### There is NO admin password

Zagol has **no built-in admin account and no default admin password**. An admin is a normal account that you
make super admin with a script, then protect with an authenticator app (TOTP). Your admin "password" is:

1. your account code + passphrase + vault PIN (from 3.1), and
2. a 6-digit code from your authenticator app (Google Authenticator, Microsoft Authenticator, Aegis…).

### 14.1 Make yourself super admin (one time)
1. Register a new code account for the admin (section 3.1). Save the account code.
2. While signed in, open `APP/api/v1/me`. Copy your `id` (a UUID).
3. On your computer, in PowerShell:
   ```powershell
   cd C:\Users\tsion\Desktop\Zagol\zagol-app\Backend
   $env:APP_ENV = "dev"
   .venv\Scripts\python.exe -m scripts.grant_superadmin <your-id> --database-url "<Neon DIRECT URL, postgresql+asyncpg://...?ssl=require>"
   ```
   Use the **direct** Neon host (without `-pooler`), the same one you put in Render.
- **Expected:** the script prints that you were granted (or `already_super_admin`). `user_not_found` means the id or the database is wrong.

### 14.2 Enroll MFA
- **How:** sign in as that account, open `APP/admin`. Press **Enroll MFA**. Scan the QR / enter the secret in your
  authenticator app. Type the 6-digit code in **TOTP MFA Code** → **Verify MFA**.
- **Expected:** the admin pages unlock. Without MFA, super admin actions are refused.

### 14.3 Create an organisation
- **How:** `APP/admin/subscription` → **Super Admin Controls** → **New Organisation Name** = `SYNTHETIC Legal Aid` → **Create Org**.
- **Expected:** the org appears in the list with its UUID.

### 14.4 Add a member and activate the plan
- **How:** in **User UUID** paste an advocate's user id (another test account's `id` from `/api/v1/me`, or your own).
  Choose **Advocate** or **Manager** → add. Then press **Activate Plan**.
- **Expected:** the member is listed; the plan shows active. **Suspend Plan** blocks the org; **Remove** removes the member.
- **How:** paste the org UUID into **Organisation ID (UUID)** in the top bar. If asked, press **Register Member Key**.
- **Expected:** the admin pages now work for that org.

### 14.5 Shared cases
- **How:** share a case from a survivor account (5.14). Open `APP/admin/cases` → **Shared Cases Inbox** → select the case →
  **Decrypt in Browser**.
- **Expected:** the shared items decrypt in the browser only.
  - **Internal Notes:** type a note → **Save**. Only the org sees it.
  - **Encrypted Thread:** type a reply → **Send**. The survivor sees it in her case.
  - **AI Panel (Gated):** **Summarize**, **Translate (AM)**, **Suggest Actions**, **Draft Report**, **AI Triage** each give a result
    (Gemini) marked as AI help, not a decision.
  - **Refer Case:** pick a service → **Refer**. A referral is recorded; nothing is sent outside automatically.
- With no shares: "No shared cases found."

### 14.6 Verification queue
- **How:** `APP/admin/registrations`.
- **Expected:** the submission from 12.1. **Approve** → that user becomes Tier 2 (Community opens).
  **Reject** → stays Tier 1. **Revoke Tier 2** removes it again.

### 14.7 Referral directory
- **How:** `APP/admin/referrals`.
- **Expected:** the **Referral Directory** list of services. Add/edit works.

### 14.8 Non-admin access
- **How:** sign in as a normal user and open `APP/admin`.
- **Expected:** access refused. No data shown.

---

## 15. Settings and panic wipe (`APP/dashboard/settings`) — do this LAST

### 15.1 Settings
- **How:** toggle **Simple-language mode** and **Ethiopian Calendar Display**.
- **Expected:** text becomes simpler; dates show in the Ethiopian calendar.

### 15.2 Permissions
- **How:** in the permissions/consents list, press **Revoke** on one.
- **Expected:** it disappears; that feature asks for consent again next time.

### 15.3 Panic wipe / delete everything
- **How:** press **Delete Everything** → read "This cannot be undone." → confirm (or **Cancel** to stop).
- **Expected:** you land on `APP/wiped`. The account and all evidence are gone. Signing in with that account code fails.
  Local storage for the site is empty. Works offline too (the local part is wiped at once; the server delete runs when online).

---

## 16. Backend-only checks

### 16.1 Readiness
- `API/readyz` → db, redis, storage ok.

### 16.2 API docs hidden
- `API/docs` → 404 (docs are off in production). Expected.

### 16.3 USSD simulator
- **How:** `POST API/api/v1/channels/ussd/simulator` (e.g. with Postman) using the body from the OpenAPI file.
- **Expected:** a USSD menu text reply.

### 16.4 Telegram webhook
- **How:** open `https://api.telegram.org/bot<TOKEN>/getWebhookInfo` in your browser (do not share this link).
- **Expected:** the URL is `API/api/v1/telegram/webhook/<secret>` and `last_error_message` is empty.

---

## 17. Known limitations on the free deployment (not bugs)

| What you see | Why |
|---|---|
| Detector says "Basic check" | The Stage 1 model file is not in git, so it is not on Render. Rules-only check. |
| First request takes 30–60 s | Render free tier sleeps after 15 minutes idle. |
| Phone OTP / SMS alerts fail | No SMS provider configured. Use code accounts. |
| Server OCR not available | `OCR_ENABLED=false` to fit in 512 MB. Screenshot reading on the phone still works. |
| Background jobs (scheduled cleanup, re-checks) don't run | No worker on the free tier. |
| Gemini answers | The free Gemini tier may use requests to improve Google's models. Only redacted, synthetic text should go to it. |

---

## Result sheet

| # | Test | ✅/❌ | Notes |
|---|---|---|---|
| 0.1 | Backend ready | | |
| 2.1 | Quick check | | |
| 2.4 | Deep check | | |
| 3.1 | Register | | |
| 3.6 | Duress PIN | | |
| 5.2 | Add item (ciphertext) | | |
| 5.10 | Offline queue | | |
| 5.12 | Export pack | | |
| 5.13 | Verify pack | | |
| 7.1 | Photo hash only | | |
| 10.1 | Assistant | | |
| 11.2 | Telegram link | | |
| 14.2 | Admin MFA | | |
| 14.5 | Shared case | | |
| 15.3 | Panic wipe | | |
