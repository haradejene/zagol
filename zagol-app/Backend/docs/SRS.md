# Software Requirements Specification

## Zagol : an evidence-grade safety platform for women and girls online

BRUH-Enat Women's Tech Innovation Hackathon 2026 · Track 03: Protecting Women Online

Version 1.0 (revision of v0.1) · December 2026 · Product name: Zagol

| Item         | Detail                                                                                                         |
|--------------|----------------------------------------------------------------------------------------------------------------|
| Audience     | Development team, judges, partner organisations, future investors                                              |
| Status       | Draft for team review                                                                                          |
| Data rule    | Every demo uses fictional or synthetic data. No real survivor information is collected, uploaded or processed. |
| Priority key | M = must (core release), S = should (pilot release), C = could (scale roadmap)                                 |

### What changed from v0.1

1.  **Trust tiers.** The vault and every safety tool work with no ID. ID verification is needed only for the women-only community.

2.  **Zero-knowledge vault.** Evidence is encrypted in her browser, hash-chained, and exported as a court-ready pack anyone can verify.

3.  **Hybrid detector.** A first pass runs on her phone (works offline). Server AI is used only with her consent and after redaction.

4.  **Safety-by-design is now a Must:** calendar disguise, duress PIN, panic wipe.

5.  **New modules:** Code Red with Takedown Pack, Cyberstalking Check-up, Trusted Circle and Danger Protocol, Impunity Map, and Anywhere Access (offline, USSD/SMS, voice).

6.  **Tigrinya beta.** Latin-script Amharic and the Ethiopian calendar are supported throughout.

7.  **Startup layer:** business model, KPIs, unit-economics controls, partner strategy.

8.  **Misuse threat model** and an AI evaluation plan with a published benchmark.

9.  **Traceability** to every Track 03 requirement and all four judging criteria.

## 1. Introduction

### 1.1 Purpose

This document specifies Zagol, a Progressive Web App (PWA) with a Telegram bot, a USSD/SMS channel and an advocate portal. It defines what the system must do, how it protects survivors, and how it grows into a sustainable product after the hackathon.

### 1.2 Vision

**From the first threat to a court-ready case: privately, in her language, on any phone.**

Zagol follows one loop:

- **SPOT:** quickly understand whether a message, comment or image is a threat, blackmail, harassment or stalking.

- **SEAL:** turn it into tamper-evident evidence that only she can open.

- **STOP:** block the spread of private photos and prepare takedown reports.

- **SUPPORT:** connect her to a trusted friend, an advocate, legal aid or a helpline, only with her consent.

### 1.3 The real problem in Ethiopia

| Evidence                                                                                                                                    | Source                                    |
|---------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------|
| 24% of women aged 15–49 have experienced physical violence and 8% sexual violence                                                           | EDHS 2024–2025, via the hackathon website |
| 58% of women who experienced physical or sexual violence told no one and sought no help                                                     | EDHS 2024–2025, via the hackathon website |
| Lifetime technology-facilitated violence ranges from 16% to 58% across studies; 28% of women in Sub-Saharan Africa report online violence   | Hackathon briefing deck                   |
| 10% of internet-using children aged 10–17 experienced serious online sexual exploitation and abuse                                          | Hackathon briefing deck                   |
| Online violence is widespread against women in public life: journalists, activists, politicians                                             | Hackathon briefing deck                   |
| 55% of women (and 39% of men) aged 15–49 believe a husband is justified in hitting his wife for at least one reason, so abuse is normalised | Hackathon briefing deck                   |

Local realities the team must validate with partner organisations during the pilot: abuse travels through messaging apps such as Telegram and through social platforms; sextortion demands often ask for mobile-money payment; abuse appears in Ge'ez-script Amharic, Latin-script Amharic, Afaan Oromoo and Tigrinya; platform moderation is weaker in local languages; screenshots are easy to dispute; reporting routes are unclear; and there is almost no data on how cases end.

**Why existing options fall short, and Zagol's answer**

| Gap                       | Why current options fail                                             | Zagol answer                                          |
|---------------------------|----------------------------------------------------------------------|--------------------------------------------------------|
| Silence and fear          | Reporting asks her to expose herself first                           | No-account detector, no-ID vault, disguise mode        |
| Weak proof                | Screenshots are easy to dispute                                      | Hash-chained vault and a verifiable court-ready pack   |
| Spread of images          | Takedowns are slow and platform-specific                             | Hash-Shield plus a pre-filled Takedown Pack            |
| Local-language blind spot | Generic tools miss Amharic, Oromo, Tigrinya and Latin-script Amharic | Hybrid detector with a published local benchmark       |
| Isolation                 | She faces abuse alone                                                | Trusted Circle and advocate pipeline                   |
| Impunity                  | No data on where cases stall                                         | Impunity Map for organisations and policymakers        |
| Access                    | Many tools need data, smartphones or literacy                        | Offline PWA, USSD/SMS, voice guidance, simple language |

**How Zagol answers the six characteristics of technology-facilitated GBV (from the briefing deck)**

| Characteristic                                 | Design response                                                               |
|------------------------------------------------|-------------------------------------------------------------------------------|
| Anonymity of perpetrators                      | Sender identifiers, timestamps and hashes captured as evidence                |
| Content removal delays                         | Hash-Shield, Takedown Pack, trusted-flagger partnerships                      |
| Multiple abuses at once                        | Multi-label detection: one message can be threat plus sextortion plus doxxing |
| Low cost and low skill to perpetrate           | Low-cost, on-device detection that scales for free                            |
| Covert abuse inside relationships and families | Disguise mode, duress PIN, no-content notifications                           |
| High risk of amplification                     | Group bot and hash blocklists that slow secondary sharing                     |

### 1.4 What makes Zagol different (signature features)

| \#  | Signature feature                                  | Wow factor                                                                                      |
|-----|----------------------------------------------------|-------------------------------------------------------------------------------------------------|
| 1   | Hybrid detector with Latin-script Amharic          | Works offline, in her language and her typing style; nothing leaves the phone unless she agrees |
| 2   | Zero-knowledge, hash-chained evidence vault        | The server cannot read her evidence, and tampering is detectable                                |
| 3   | Verifiable court-ready pack                        | Anyone given the PDF can check its integrity with a code                                        |
| 4   | Trust tiers                                        | She is protected without handing over a national ID                                             |
| 5   | Calendar disguise, duress PIN and panic wipe       | The app hides in plain sight on a phone an abuser may inspect                                   |
| 6   | Code Red and Hash-Shield                           | One tap from "my photos were posted" to ready-to-send takedown reports                          |
| 7   | Trusted Circle with take-over mode (Edir-inspired) | A friend can read the abuse for her, with no message content in alerts                          |
| 8   | Cyberstalking Check-up                             | A guided five-minute safety audit that never scans her phone                                    |
| 9   | Impunity Map                                       | Evidence for policymakers without exposing a single survivor                                    |
| 10  | Anywhere Access                                    | Offline PWA, USSD/SMS menu and recorded voice guidance                                          |
| 11  | Published local-language benchmark                 | Measured accuracy per language and script, shown honestly                                       |
| 12  | Consent-first advocate pipeline with AI triage     | The revenue engine that keeps every woman-facing feature free                                   |

### 1.5 Product scope (modules)

| ID  | Module                             | Purpose                                                      |
|-----|------------------------------------|--------------------------------------------------------------|
| M1  | Landing and quick exit             | Explain, reassure, route to help in seconds                  |
| M2  | Spot: anonymous detector           | Classify threats, sextortion, harassment, stalking, doxxing  |
| M3  | Access and trust tiers             | Anonymous, private and verified access                       |
| M4  | Safety Shield                      | Disguise, PIN, duress PIN, panic wipe, zero-trace            |
| M5  | Share-in                           | Send content from other apps into Zagol                     |
| M6  | Telegram bot                       | Forward flow, group protection, circle alerts                |
| M7  | Seal: evidence vault               | Encrypted, tamper-evident cases and court-ready export       |
| M8  | Photo Shield and Code Red          | Hash photos on-device, takedown pack, fake-image kit         |
| M9  | Stalking Check-up                  | Guided audit of tracking and exposure risks                  |
| M10 | AI safety assistant                | Grounded answers on safety, platforms and Ethiopian services |
| M11 | Trusted Circle and Danger Protocol | Allies, alerts, take-over mode, emergency steps              |
| M12 | Advocate pipeline and admin portal | Consent-first sharing, triage, referral (paid AI)            |
| M13 | Impunity Map                       | Anonymous, aggregated insight on abuse and case outcomes     |
| M14 | Community                          | Verified-women rooms and the community lexicon               |
| M15 | Anywhere Access                    | Offline, low-bandwidth, USSD/SMS, voice, accessibility       |
| M16 | Plans and billing                  | Subscriptions and partner plans                              |

### 1.6 Track 03 compliance matrix

| Track 03 requirement                                                                   | Modules                                                   | Key requirements                              |
|----------------------------------------------------------------------------------------|-----------------------------------------------------------|-----------------------------------------------|
| Cyberstalking                                                                          | M9, M4, M7, M11                                           | FR-STK-1 to 7, FR-EVD-1 to 7                  |
| Online harassment                                                                      | M2, M6, M7, M11                                           | FR-DET-2, FR-DET-12, FR-TG-3, FR-CIR-3        |
| Non-consensual content sharing                                                         | M8, M6                                                    | FR-HSH-1 to 9, FR-RED-1 to 9, FR-TG-8         |
| Digital blackmail (sextortion)                                                         | M2, M8, M11                                               | FR-DET-2, FR-DET-11, FR-RED-1 to 4            |
| Privacy-first communication tools and safe spaces                                      | M3, M4, M11, M12, M14                                     | FR-SUB-5, FR-CIR-1 to 3, FR-COM-1 to 6        |
| AI content moderation and threat detection for local languages                         | M2, M6                                                    | FR-DET-7, FR-DET-8, NFR-AI-1 to 8, Appendix A |
| Deliverable: security, threat detection or privacy-enhancing solution                  | M7 and M4 (security), M2 (detection), M8 and M3 (privacy) | All three are delivered                       |
| Other forms named in the briefing deck: doxxing, impersonation, deepfake, astroturfing | M9, M2, M8, M2                                            | FR-STK-4, FR-DET-2, FR-RED-6, FR-DET-12       |

### 1.7 The five hackathon principles and how they are enforced

| Principle                   | Enforced by                                                                                                                         |
|-----------------------------|-------------------------------------------------------------------------------------------------------------------------------------|
| Survivor-centred            | She decides every share; no automatic reporting; no ID needed for safety tools; calm, non-blaming language                          |
| Privacy and confidentiality | On-device first pass, browser-encrypted vault, redaction before AI, no trackers, k-anonymous insights                               |
| Do no harm                  | Disguise and duress PIN, no-content notifications, review-before-delete, misuse threat model, human review of consequential actions |
| Responsible AI              | Confidence and "why" on every result, flag-not-verdict wording, published benchmark, feedback loop, model documentation             |
| Accessibility and inclusion | Three languages plus Tigrinya beta, Latin-script Amharic, offline, USSD/SMS, voice, plain language                                  |

### 1.8 Definitions

| Term                 | Meaning                                                                                                  |
|----------------------|----------------------------------------------------------------------------------------------------------|
| PWA                  | Progressive Web App: a website installed and used like an app                                            |
| Fayda                | Ethiopia's national digital ID                                                                           |
| OTP                  | One-time password sent by SMS                                                                            |
| Liveness check       | Live camera capture with a random action, proving a real person is present                               |
| Perceptual hash      | A fingerprint of an image that stays similar after cropping or compression                               |
| Hash-Shield          | Blocking spread of a private photo by sharing only its fingerprint, never the photo                      |
| Sextortion           | Blackmail using real or fake intimate images                                                             |
| StopNCII             | Hash-sharing programme used by participating platforms to block non-consensual intimate images of adults |
| Take It Down         | Hash-based removal service for images of people under 18                                                 |
| Trust tier           | Level of access: Tier 0 anonymous, Tier 1 private account, Tier 2 verified woman                         |
| Duress PIN           | A second PIN that opens a harmless decoy vault                                                           |
| Zero-knowledge vault | Evidence encrypted on her device so the server stores only unreadable data                               |
| Hybrid detector      | Detection that runs on-device first and calls server AI only with consent                                |
| Latin-script Amharic | Amharic typed with Latin letters, common in messaging                                                    |
| Trusted Circle       | Up to five allies she chooses, who receive content-free alerts                                           |
| Takedown Pack        | Pre-filled, platform-specific report text and evidence references                                        |
| Impunity Map         | Anonymous, aggregated view of abuse types and where cases stall                                          |
| k-anonymity          | A rule that no statistic is shown for fewer than k cases                                                 |
| Case                 | A group of evidence items about one incident or one offender                                             |
| Advocate / Admin     | Staff member of a partner organisation using the admin portal                                            |

## 2. Overall description

### 2.1 Product perspective

Zagol is a new, standalone system of six parts: (1) a public PWA with landing page and anonymous detector; (2) a private dashboard; (3) a Telegram bot linked to her account; (4) a USSD/SMS channel; (5) an advocate and admin portal; (6) an AI service layer that supports detection, the assistant, triage and summaries.

### 2.2 User classes

| Class                        | Description                                      | Access                                                                             |
|------------------------------|--------------------------------------------------|------------------------------------------------------------------------------------|
| Anonymous visitor (Tier 0)   | Anyone, no account                               | Landing page, detector, safety guides, helplines, Stalking Check-up                |
| Private user (Tier 1)        | Woman or girl with a pseudonymous account, no ID | Vault, Photo Shield, Code Red, assistant, Trusted Circle, sharing with an advocate |
| Verified woman (Tier 2)      | Tier 1 plus verification                         | Everything above plus the community and vouching                                   |
| Trusted contact              | Ally invited by a user                           | Content-free alerts; limited take-over view she grants                             |
| Creator or public-life woman | Tier 1 or 2 user needing pile-on protection      | Pile-on mode, doxxing checklist                                                    |
| Advocate (Admin)             | Staff of a partner organisation                  | Shared cases, AI triage, referrals, verification review                            |
| Super admin                  | Platform operator                                | Organisations, subscriptions, audit logs                                           |

### 2.3 Operating environment

- Android-first PWA on low-end phones and 3G or intermittent data; iPhone works as a normal website.

- Telegram (bots, Login Widget); USSD and SMS through a telecom or aggregator partner.

- Languages: Amharic, Afaan Oromoo, English (UI and AI output); Tigrinya as a labelled beta; Latin-script Amharic input; Ethiopian calendar display.

### 2.4 Design constraints (stated honestly)

- A Telegram bot cannot read or hide messages in private chats. It works in groups where it is admin and on messages forwarded to it. Bot traffic is not end-to-end encrypted, so sensitive images should go through the app.

- The PWA receives only what she shares. It cannot pull content from TikTok, Instagram or private links. The Web Share Target is supported on Android first.

- Hashing a photo does not make other platforms remove it. Blocking works only on platforms and groups that join hash-matching.

- Live-stream detection and prevention need platform partnerships and are out of scope.

- SMS and USSD are not private channels, so abuse content is never requested over them.

- Server AI is a third-party dependency and must be used with redaction and zero-retention terms.

- AI can be wrong. Zagol cannot decide guilt; it flags, explains and supports.

### 2.5 Assumptions and dependencies

- Users have a smartphone with a browser, or a basic phone for USSD/SMS.

- At least one partner organisation (for example a women's legal aid or crisis service) will pilot the advocate portal under a data-sharing agreement.

- Access to an SMS/OTP provider, a multimodal AI API with zero-retention terms, an on-device OCR library, and a USSD aggregator.

- Face matching and liveness are used only for optional Tier 2 verification.

- Legal review of the Computer Crime Proclamation (No. 958/2016), the Criminal Code, and the Personal Data Protection Proclamation before launch, including cross-border data transfer rules.

## 3. System architecture (summary)

1.  **Client (PWA):** service worker and offline cache, local rules and compact classifier, on-device OCR, browser encryption (WebCrypto), local perceptual hashing, disguise shell, share target.

2.  **API and roles:** role-based and organisation-scoped access control for anonymous, user, trusted contact, admin and super admin.

3.  **AI services:** compact classifier (on-device and server); multimodal AI for deeper checks with redaction; a curated Ethiopian knowledge base for the assistant; admin triage, summary and translation; an evaluation harness.

4.  **Channels:** Telegram bot service, USSD/SMS gateway, web push with neutral text, voice guidance.

5.  **Storage:** relational database for accounts and case metadata; object storage holding ciphertext only; an isolated, auto-deleting store for any ID images; an append-only audit log; a k-anonymous aggregate store.

6.  **Security services:** key management, rate limiting, secrets manager, abuse monitoring.

7.  **Partner integrations:** StopNCII and Take It Down (link-out first, deeper later), platform report forms, a verified referral directory.

**Key architectural decisions**

| \#  | Decision                                       | Reason                                               |
|-----|------------------------------------------------|------------------------------------------------------|
| D1  | Device first, server second                    | Privacy, offline use, lower cost                     |
| D2  | Vault encrypted in the browser                 | The platform cannot read survivor evidence           |
| D3  | Trust tiers instead of mandatory ID            | Survivor-centred and inclusive                       |
| D4  | PWA first, Telegram second, USSD/SMS for reach | Matches how abuse and users actually are             |
| D5  | Human in the loop for consequential actions    | Responsible AI                                       |
| D6  | No automatic reporting to anyone               | She keeps control                                    |
| D7  | Open, synthetic benchmark                      | Trust, research value, a moat in local-language data |

**Golden path:** a message arrives, she shares it to Zagol, the on-device detector flags it, she seals it (encrypted, hash-chained), exports a verifiable pack, alerts her Trusted Circle, sends the case anonymously to an advocate, and the advocate sees an AI-triaged case.

## 4. Functional requirements

Each module starts with its wow factor, then lists requirements. Priority: M = must, S = should, C = could.

### 4.1 Landing and quick exit (M1)

**★ Wow factor:** it works like a safe front door. Language in one tap, helplines in one tap, and an exit that leaves no trail.

- **FR-LND-1 (M):** Show a hero explaining in one sentence what Zagol is and who it is for.

- **FR-LND-2 (M):** Show a prominent call to action, "Check a message", that opens the detector without sign-up.

- **FR-LND-3 (M):** Show how it works (Spot, Seal, Stop, Support), the privacy promise, and an optional sign-up.

- **FR-LND-4 (M):** Offer Amharic, Afaan Oromoo and English from the first screen, remembered on the device only. Tigrinya is offered as a labelled beta (S).

- **FR-LND-5 (M):** Provide a quick-exit button on every page that leaves to a neutral site and replaces the history entry where the browser allows.

- **FR-LND-6 (M):** The PWA is installable (see M4 for disguise).

- **FR-LND-7 (S):** An emergency strip shows tap-to-call numbers for the national GBV helpline 7711, police 991 and EWLA legal aid, available offline. Numbers are verified before launch.

- **FR-LND-8 (S):** Core pages offer recorded audio explanations in each language.

### 4.2 Spot: anonymous detector (M2)

**★ Wow factor:** a hybrid detector that starts on her phone, understands Latin-script Amharic and mobile-money blackmail patterns, explains itself, and reports its own accuracy.

- **FR-DET-1 (M):** A visitor can paste text, upload a screenshot or share content in, without registering.

- **FR-DET-2 (M):** The result is multi-label: categories (safe, harassment, threat, sextortion, doxxing threat, stalking, impersonation), a severity level (low, medium, high, critical), and a confidence level.

- **FR-DET-3 (M):** The system explains in plain language why, highlighting the phrases that led to the result.

- **FR-DET-4 (M):** For threats and sextortion it shows calm next steps in her language, as text and audio: do not pay, do not delete, preserve evidence, how to report, helplines.

- **FR-DET-5 (M):** Every result says that AI can be wrong, that it is a flag and not a verdict, and that it is not legal advice.

- **FR-DET-6 (M):** Anonymous submissions are not stored. Rate-limit counters are hashed and expire. The page states this.

- **FR-DET-7 (M):** Handle Ge'ez-script Amharic, Latin-script Amharic, Afaan Oromoo (Qubee), English and code-mixed text. Tigrinya runs as a labelled beta (S).

- **FR-DET-8 (M):** Hybrid pipeline. Stage 1 runs on the device (rules plus a compact classifier) and works offline. Stage 2 server AI runs only when she taps "Deeper check" or Stage 1 is uncertain, after consent each time and after redaction of names and phone numbers.

- **FR-DET-9 (M):** Rate limiting per device and network to prevent abuse.

- **FR-DET-10 (M):** Screenshot text is read on the device (OCR for Amharic, Tigrinya and Latin script). The image goes to the server only if OCR fails and she agrees.

- **FR-DET-11 (S):** Escalation cues raise severity and show an urgent-safety banner linking to the Danger Protocol. Cues include mention of her home, workplace or schedule, a deadline such as "tonight", a payment demand through mobile money, and weapon words.

- **FR-DET-12 (S):** Pile-on mode. She imports many comments; the system groups duplicates, ranks by severity and shows a short summary so she does not have to read every abusive line.

- **FR-DET-13 (S):** After a result, offer "Save as evidence" without pressure.

- **FR-DET-14 (S):** "This is wrong" feedback works locally. An optional, anonymised contribution can improve the lexicon with her opt-in.

- **FR-DET-15 (C):** Voice notes can be transcribed and classified after explicit opt-in.

### 4.3 Access and trust tiers (M3)

**★ Wow factor:** she is protected without giving anyone her national ID. Verification exists only where it protects others.

- **FR-REG-1 (M):** Tier 1 sign-up uses Telegram Login or phone with OTP. No ID is requested.

- **FR-REG-2 (S):** A code-only account is available: a random recovery phrase and no phone number or email.

- **FR-REG-3 (M):** Each user chooses a pseudonym. Real names are never shown to other users.

- **FR-REG-4 (M):** The following never require verification: detector, vault, Photo Shield, Code Red, assistant, Trusted Circle, sharing with an advocate, helplines.

- **FR-REG-5 (S):** Tier 2 verification (for the community only) offers three routes: (a) in person through a partner organisation that issues a one-time QR token; (b) vouching by two verified members; (c) ID plus liveness.

- **FR-REG-6 (S):** For route (c): upload an ID, extract name, date of birth and sex field by OCR, check the sex field is female, complete a liveness selfie with a random action (pre-recorded selfies rejected), compare the selfie to the ID photo and produce a match score. Gender is never inferred from a face.

- **FR-REG-7 (M):** ID and selfie images are processed ephemerally and deleted when the decision is made (default within 24 hours, never more than 7 days). Only the result, date and reviewer are kept.

- **FR-REG-8 (M):** The sign-up screen states exactly what is collected, why and for how long, and asks for explicit consent.

- **FR-REG-9 (M):** Clear matches may be auto-approved. Uncertain matches go to the admin review queue, where an admin approves or rejects with a reason and the user is told how to retry.

- **FR-REG-10 (S):** An admin can revoke an account after community reports.

- **FR-REG-11 (C):** A guardian or school path for girls under 18, run through a partner organisation. Photos of minors are never processed by Zagol (see FR-HSH-8).

- **FR-AUTH-1 (M):** Users sign in with phone and OTP or Telegram Login. Sessions expire after inactivity.

- **FR-AUTH-2 (M):** An app PIN is required on open (see M4).

- **FR-AUTH-3 (S):** Optional two-step verification. Admin accounts require it (M).

- **FR-AUTH-4 (C):** Passkey sign-in.

### 4.4 Safety Shield: disguise and zero-trace (M4)

**★ Wow factor:** the app hides as an Ethiopian calendar, a decoy vault protects her under pressure, and one gesture wipes the phone clean.

- **FR-SAF-1 (M):** Quick-exit button on every screen.

- **FR-SAF-2 (M):** Disguise mode. The installed app uses a neutral name and icon and opens as an Ethiopian calendar and date converter. The real app opens only by a secret gesture or PIN.

- **FR-SAF-3 (M):** App PIN, screen lock and automatic logout.

- **FR-SAF-4 (M):** Duress PIN. A second PIN opens a harmless decoy vault. It can silently alert the Trusted Circle (S).

- **FR-SAF-5 (M):** Panic wipe. One gesture clears local data, cache and session. The encrypted server copy stays recoverable with her key, and the screen explains this.

- **FR-SAF-6 (M):** Notifications use neutral text and never contain content. All notifications can be turned off.

- **FR-SAF-7 (M):** No third-party trackers or analytics. Fonts and assets are self-hosted so her use is not visible to outside services.

- **FR-SAF-8 (M):** A privacy page lists what is stored, where and for how long, in plain language and as audio.

- **FR-SAF-9 (S):** Guidance on private browsing, shared devices and safe places to use the app.

### 4.5 Share-in (M5)

**★ Wow factor:** from TikTok, Telegram or Facebook to the vault in two taps, with no copy and paste.

- **FR-SHR-1 (M):** The PWA declares a Web Share Target so Zagol (or its disguise name) appears in the Android share menu.

- **FR-SHR-2 (M):** Shared text, screenshots and links arrive in the vault inbox, are classified, and can be assigned to a case.

- **FR-SHR-3 (M):** If she is not signed in, the item is held on the device, encrypted, until she signs in, or can be sent to the anonymous detector.

- **FR-SHR-4 (M):** The interface states that only what she shares is received and nothing is read from other apps.

- **FR-SHR-5 (M):** The source app, URL and time are captured automatically.

- **FR-SHR-6 (S):** For links, Zagol saves the link and prompts for a screenshot, because content behind a link cannot be fetched.

- **FR-SHR-7 (S):** On iPhone, an upload and paste flow replaces the share menu.

### 4.6 Telegram bot (M6)

**★ Wow factor:** Telegram-native protection where abuse actually spreads, with review-before-delete and content-free alerts to her circle.

- **FR-TG-1 (M):** She connects the bot from the dashboard with a one-time link code.

- **FR-TG-2 (M):** Forward flow. She forwards a message or screenshot; the bot classifies it, replies with severity and guidance in her language, and saves it to her vault.

- **FR-TG-3 (M):** Group protection. She adds the bot as admin to her group or channel; it detects threats and harassment and flags them. The default is "flag and notify admins, review before delete", and every action is logged.

- **FR-TG-4 (M):** Before any deletion, the bot saves a copy to the vault (text, sender ID, timestamp, chat reference).

- **FR-TG-5 (S):** Sensitivity can be set per channel.

- **FR-TG-6 (S):** She can name a trusted contact who is alerted on critical items, with no message content.

- **FR-TG-7 (M):** Bot commands to unlink and to delete all stored data.

- **FR-TG-8 (S):** Group Hash-Shield. Group admins can enable matching of uploaded images against hashes contributed by consenting members. Only hashes are stored. Matches are hidden pending review.

- **FR-TG-9 (M):** The bot tells users that Telegram is not end-to-end encrypted for bots and recommends the app for sensitive images.

- **FR-TG-10 (M):** Replies are in her language (Amharic, Afaan Oromoo, English; Tigrinya beta).

- **FR-TG-11 (C):** Support for private chats through Telegram Business (requires Premium).

### 4.7 Seal: evidence vault (M7)

**★ Wow factor:** the server cannot read her evidence, tampering is detectable, and the exported pack can be verified by anyone.

- **FR-EVD-1 (M):** Every item stores content, source, sender identifier if known, capture timestamp, severity, category and a SHA-256 hash of the original content.

- **FR-EVD-2 (M):** Hash chain. Each item's record includes the hash of the previous item in the case, so a removed or altered item breaks the chain and is detectable.

- **FR-EVD-3 (M):** Zero-knowledge storage. Items are encrypted in her browser with a key derived from her PIN. The server stores only ciphertext. Items that arrive through the Telegram bot are encrypted with a per-user key on the server and re-encrypted with her key when she next opens the app.

- **FR-EVD-4 (S):** Recovery through a recovery phrase and, optionally, key shares held by her Trusted Circle.

- **FR-EVD-5 (M):** Items are grouped into cases, automatically by sender and date and manually by her.

- **FR-EVD-6 (M):** Abusive content is blurred by default with tap to view. A "read it for me" neutral summary spares her from re-reading abuse (S).

- **FR-EVD-7 (M):** She can export a case as a court-ready PDF: item list, timestamps (Gregorian and Ethiopian calendar), hashes, the chain check, the AI severity summary labelled as a suggestion, a timeline, and a page listing her reporting options. Legal wording is reviewed by the legal lead.

- **FR-EVD-8 (S):** A verification code on every pack lets an advocate, lawyer or police officer confirm the pack has not been altered.

- **FR-EVD-9 (M):** The vault never edits original items. Notes are stored separately.

- **FR-EVD-10 (M):** An "evidence checklist" tells her what to capture for each abuse type (URL, account, time, screenshots).

- **FR-EVD-11 (S):** Search and filter by date, sender, severity and platform; selective export with redaction of third-party names.

- **FR-EVD-12 (M):** She can delete an item or case after confirmation.

- **FR-EVD-13 (C):** Optional trusted timestamping from an external time authority.

### 4.8 Photo Shield and Code Red (M8)

**★ Wow factor:** her photo never leaves her phone, and "my photos were posted" turns into ready-to-send takedown reports with one tap.

**Photo Shield**

- **FR-HSH-1 (M):** She selects a private photo. A perceptual hash is computed on her device. The photo is not uploaded.

- **FR-HSH-2 (M):** The hash is stored in her account as a protected fingerprint with a label and date.

- **FR-HSH-3 (S):** A "Check an image" tool compares any image against her hashes and reports a match, including edited or cropped copies, with a similarity score.

- **FR-HSH-4 (M):** A guided flow explains how to submit the hash to StopNCII (adults) with one-tap links, in her language.

- **FR-HSH-5 (S):** Hashing uses an industry-compatible algorithm so it can interoperate with StopNCII. Compatibility is confirmed with the programme before integration.

- **FR-HSH-6 (S):** An optional photo vault, encrypted on the device with a key she controls.

- **FR-HSH-7 (M):** The interface states clearly that blocking works only on platforms and groups that participate in hash matching.

- **FR-HSH-8 (M):** For anyone under 18, Zagol does not process photos. It shows Take It Down guidance and child-protection contacts only.

- **FR-HSH-9 (S):** The group Hash-Shield (FR-TG-8) can reuse her hashes with her consent.

**Code Red: photos posted or threatened**

- **FR-RED-1 (M):** A "My photos were posted or threatened" button is available on the home screen and from sextortion results.

- **FR-RED-2 (M):** A calm step list in her language: it is not your fault, paying does not stop it, do not delete anything.

- **FR-RED-3 (M):** Guided capture of the post (URL, account, screenshot, time) into the vault.

- **FR-RED-4 (M):** Takedown Pack. Pre-filled, platform-specific report text with the right category for TikTok, Facebook and Instagram, Telegram and YouTube, and references to the evidence. She sends the reports herself; Zagol never submits automatically.

- **FR-RED-5 (S):** A police-report pack: the case summary and the evidence list.

- **FR-RED-6 (S):** "It's fake" kit for morphed or deepfake images: guidance, a timeline, and evidence that the image is manipulated. Zagol does not claim to detect deepfakes.

- **FR-RED-7 (M):** One-tap links to StopNCII (adults) or Take It Down (minors).

- **FR-RED-8 (S):** A tracker of the reports she sent, with reminders to follow up.

- **FR-RED-9 (C):** A trusted-flagger channel with platforms, escalated through verified partner organisations.

### 4.9 Stalking Check-up (M9)

**★ Wow factor:** a guided five-minute safety audit that never scans her phone and warns her about the order of changes, so she does not alert the abuser.

- **FR-STK-1 (M):** A guided questionnaire of at most 12 questions in her language: unknown logins, shared accounts, location sharing, device access, an abuser who knows things he should not.

- **FR-STK-2 (M):** A personalised action list ranked by risk, with a warning that some changes may alert the abuser and a safe order to do them from a safe device.

- **FR-STK-3 (S):** Platform-specific how-tos: Telegram active sessions, Facebook and Google account checks, phone location-sharing settings.

- **FR-STK-4 (S):** A doxxing exposure checklist: what personal information is public (phone number, workplace, address) and how to request removal.

- **FR-STK-5 (M):** Zagol never installs monitoring software and never scans her device. All answers stay on the device unless she saves them.

- **FR-STK-6 (S):** An incident log that feeds the vault as a timeline.

- **FR-STK-7 (C):** An account-takeover recovery guide for the main platforms.

### 4.10 AI safety assistant (M10)

**★ Wow factor:** an assistant grounded in Ethiopian services, with sources and dates, that never blames her and never advises paying.

- **FR-AST-1 (M):** A chat assistant answers questions on online safety, privacy settings, responding to harassment or blackmail, reporting on each platform, and Ethiopian legal options.

- **FR-AST-2 (M):** It replies in her language.

- **FR-AST-3 (M):** It never blames the user and never advises paying a blackmailer.

- **FR-AST-4 (M):** For danger to life or self-harm it shows emergency and helpline contacts, encourages contacting a trusted person, and links to the Danger Protocol.

- **FR-AST-5 (M):** It states that it is an AI giving guidance, not legal or medical advice.

- **FR-AST-6 (M):** Answers are grounded in a curated knowledge base of Ethiopian services, referral contacts and platform steps, with a source and last-updated date for each.

- **FR-AST-7 (M):** Chats are stored on the device by default, private to her, and deletable. No memory across sessions without opt-in.

- **FR-AST-8 (S):** She can attach an evidence item to the chat for analysis.

- **FR-AST-9 (S):** Voice input and spoken replies for low-literacy users.

### 4.11 Trusted Circle and Danger Protocol (M11)

**★ Wow factor:** inspired by Edir, the traditional community mutual-aid group. Allies are alerted with no abuse content, and one of them can take over reading it for her.

- **FR-CIR-1 (M):** She nominates up to five trusted contacts through Telegram or phone. Each contact must accept the invitation.

- **FR-CIR-2 (M):** An "I need help" button sends a neutral alert with no message content and no location unless she opts in. Critical detections can suggest sending it.

- **FR-CIR-3 (S):** Take-over mode. She can let one contact triage and report specific items on her behalf. The contact sees only the items she selects and she can revoke access at any time.

- **FR-CIR-4 (S):** The duress PIN can trigger a silent alert.

- **FR-CIR-5 (M):** Danger Protocol. For imminent danger the app shows emergency contacts and one-tap calls and suggests contacting a trusted person. Zagol never contacts authorities for her without her action unless a legal duty requires it. The policy is owned by the partner organisation and the legal lead.

- **FR-CIR-6 (C):** Optional key-recovery shares held by the circle.

### 4.12 Advocate pipeline and admin portal (M12)

**★ Wow factor:** a consent-first path from survivor to advocate, with an anonymous secure thread and an AI-triaged queue that is the product's revenue engine.

**Sharing with an advocate**

- **FR-SUB-1 (M):** She can send a case to the portal. Sharing is explicit and per case.

- **FR-SUB-2 (M):** She chooses anonymous or identified before sending, and the screen previews exactly what the advocate will see.

- **FR-SUB-3 (M):** She sees the status of each shared case: received, in progress, referred, resolved.

- **FR-SUB-4 (S):** She can withdraw a shared case.

- **FR-SUB-5 (M):** A secure in-case thread with the advocate. For anonymous cases it uses a case code and no identity.

- **FR-SUB-6 (S):** Referrals happen only with her consent, and she sees who received her case.

**Admin portal**

- **FR-ADM-1 (S):** A verification review queue shows ID image, selfie, OCR fields and match score for Tier 2 requests, with approve or reject and a reason.

- **FR-ADM-2 (M):** Images are visible only during review, cannot be downloaded, and every view is written to the audit log.

- **FR-ADM-3 (M):** An inbox of shared cases with filters by severity, status and date.

- **FR-ADM-4 (M):** Admins can update case status and add internal notes.

- **FR-ADM-5 (M):** Admins see only what the user chose to share. Access is scoped to their organisation.

- **FR-ADM-6 (S):** A referral directory of verified police cybercrime units, legal aid, counsellors, shelters and one-stop centres, with a "refer this case" action.

- **FR-ADM-7 (S):** Assignment, handover and response-time reminders.

- **FR-ADM-8 (C):** A repeat-offender view across cases using hashed identifiers, only inside one organisation and only under a data agreement.

**AI for admins (paid)**

- **FR-AIA-1 (M):** Severity triage with a short reason, and a queue sortable by severity.

- **FR-AIA-2 (M):** A plain-language case summary: the problem, key evidence and her situation.

- **FR-AIA-3 (M):** Suggested next steps and relevant referral options.

- **FR-AIA-4 (S):** Report drafting for police or legal aid in English or Amharic.

- **FR-AIA-5 (M):** All AI output is labelled as a suggestion; the admin decides and can edit.

- **FR-AIA-6 (M):** AI features are available only to organisations with an active subscription. Basic case viewing and status updates stay available without it.

- **FR-AIA-7 (S):** Translation between Amharic, Afaan Oromoo, Tigrinya and English for case handling.

- **FR-AIA-8 (M):** Identity is redacted from AI input unless she chose "identified".

- **FR-AIA-9 (S):** Duplicate and pattern detection across an organisation's cases.

### 4.13 Impunity Map (M13)

**★ Wow factor:** hard evidence for UN Women, ministries and donors about where online abuse happens and where justice stalls, without exposing a single survivor.

- **FR-INS-1 (S):** An opt-in toggle per case shares only abuse type, severity, platform, coarse region and week.

- **FR-INS-2 (S):** No statistic is shown for fewer than k cases (k configurable, default 10). Regions are coarse and no free text is ever included.

- **FR-INS-3 (S):** Organisation dashboards show trends by abuse type, platform, language and time, and a funnel from reported to referred to resolved that shows where cases stall.

- **FR-INS-4 (S):** Demonstrations use a clearly labelled synthetic dataset.

- **FR-INS-5 (C):** A periodic, partner-reviewed public report on online violence against women in Ethiopia.

- **FR-INS-6 (C):** A noise mechanism (differential privacy) on published statistics.

### 4.14 Community (M14)

**★ Wow factor:** a safe room for verified women, plus the community lexicon: trusted members teach the AI the coded slang that outsiders miss.

- **FR-COM-1 (S):** Only verified (Tier 2) women can read and post.

- **FR-COM-2 (S):** Pseudonyms, with rooms by topic: support, legal, tech safety.

- **FR-COM-3 (S):** Report, mute and block tools; moderators can remove content and members.

- **FR-COM-4 (S):** Rules shown at joining. No sharing of identifying information. No direct messages from strangers by default.

- **FR-COM-5 (S):** Vouching raises a new member's trust level.

- **FR-COM-6 (C):** Lexicon contributions. Trusted members propose coded slang and terms with neutral examples, reviewed by moderators. No survivor data is used.

- **FR-COM-7 (C):** Petitions: create, sign and share with a signature count.

- **FR-COM-8 (C):** Movement Shield. When a woman takes part in public campaigns (for example \#ትሰማ), pile-on mode, the doxxing checklist and her circle are offered. Zagol does not claim any campaign's endorsement.

### 4.15 Anywhere Access (M15)

**★ Wow factor:** it works with no data, on a basic phone and by voice, because the women who need it most are often the least connected.

- **FR-CHN-1 (M):** Offline-first PWA. The service worker caches the core interface, safety guides, helpline list and the Stage 1 detector. Shares and evidence queue encrypted for later sync.

- **FR-CHN-2 (M):** Low-bandwidth mode: text first, optional images, no autoplay.

- **FR-CHN-3 (S):** A USSD menu through a telecom or aggregator partner. It offers the safety guide in Amharic, Afaan Oromoo and Tigrinya, nearest services by region and the helpline. No personal content is typed and sessions are not logged beyond billing. A simulator is used for demonstrations.

- **FR-CHN-4 (S):** SMS keywords return guidance. Abuse content is never requested over SMS.

- **FR-CHN-5 (S):** Recorded human-voice guidance for core flows in each language, with a phone-line version as a later extension.

- **FR-CHN-6 (M):** Simple-language mode (short sentences, icons, large text).

- **FR-CHN-7 (M):** Screen-reader support, readable contrast and scalable text.

- **FR-CHN-8 (C):** Zero-rated data through a telecom partnership.

### 4.16 Plans and billing (M16)

**★ Wow factor:** survivors always pay nothing. Institutions pay for efficiency, insight and reach.

- **FR-PAY-1 (M):** All features for women stay free.

- **FR-PAY-2 (S):** Organisations subscribe monthly or annually to Pro (AI triage, summaries, translation, report drafting) and Insights (dashboards).

- **FR-PAY-3 (S):** Local payment methods (mobile money, bank transfer) and invoices.

- **FR-PAY-4 (S):** A super admin can activate, suspend or extend a subscription.

- **FR-PAY-5 (C):** Donor-sponsored seats for small organisations.

- **FR-PAY-6 (C):** A metered local-language detection API for platforms and partners, with the same privacy rules.

- **FR-PAY-7 (C):** An opt-in bank or mobile-money feature: if she chooses, a "pause before you send" prompt appears when a payment demand is detected.

## 5. Business model and startup plan

### 5.1 Principle

Every feature for women is free, always. Institutions that gain efficiency, insight or reach pay. This keeps survivors safe from cost barriers and gives the product a real path to sustainability after incubation.

### 5.2 Revenue streams

| Customer                                                | Pays for                                                                      | Model                                      |
|---------------------------------------------------------|-------------------------------------------------------------------------------|--------------------------------------------|
| Women's rights organisations, legal aid, crisis centres | Pro: AI triage, summaries, translation, report drafting                       | Subscription per organisation or per seat  |
| Donors, UN agencies, ministries                         | Sponsored seats, deployment in one-stop crisis centres, Insights dashboards   | Programme contracts and grants             |
| Banks and mobile-money providers                        | Opt-in "pause before you send" for sextortion payments; women-customer safety | Per-active-user licence                    |
| Telecoms                                                | USSD/SMS channel, zero-rated access                                           | Revenue share on sessions or a channel fee |
| Platforms                                               | Local-language detection API and trusted-flagger tooling                      | Metered API or annual licence              |
| Employers, universities, media houses                   | Zagol for Teams: staff and student protection, harassment evidence           | Per-seat subscription                      |
| Creators and public figures                             | Creator Shield: pile-on mode, doxxing checklist, circle                       | Premium subscription                       |

Prices are set after pilot conversations. No figure is assumed in this document.

### 5.3 Go-to-market

- **Pilot:** one partner organisation uses the advocate portal on synthetic and consented cases; the PWA and Telegram bot are promoted through that organisation's networks.

- **Growth:** three to five organisations plus one telecom or bank partner; USSD/SMS goes live; donors sponsor seats.

- **Scale:** platform API and trusted-flagger channels; more Ethiopian languages; regional expansion.

### 5.4 Unit-economics controls

- The hybrid detector keeps most checks free of server AI cost.

- Rate limits, response caching for standard guidance, and shorter prompts after redaction.

- Telegram Login reduces SMS/OTP cost; face matching is used only for optional Tier 2 verification.

- Cost per active user, cost per advocate case and AI cost per case are tracked from the first pilot.

### 5.5 Moat

A local-language benchmark and lexicon built with trusted women; a partner network of advocates; a verifiable evidence standard; and a privacy architecture that partners can audit.

### 5.6 Key performance indicators

| KPI                                                                  | Why it matters                       |
|----------------------------------------------------------------------|--------------------------------------|
| Time from first open to first safe action                            | Measures real usefulness in a crisis |
| Share of detector results that lead to sealing or exporting evidence | Shows conversion from fear to action |
| Evidence packs exported and verified                                 | Shows evidence quality               |
| Cases referred and resolved                                          | Shows impact on justice              |
| Advocate minutes saved per case                                      | The value that organisations pay for |
| Precision and recall per language                                    | Responsible AI                       |
| Cost per active user                                                 | Sustainability                       |

## 6. External interface requirements

- **User interface:** mobile-first, large touch targets, calm visual design, low-bandwidth friendly, light and dark themes, text in her language.

- **Telegram Bot API:** webhook for messages, forwards and group events; Telegram Login Widget.

- **SMS/OTP provider** for phone sign-in; **USSD/SMS aggregator** for the channel in M15.

- **AI APIs:** a multimodal model for deeper checks, the assistant and admin summaries, under zero-retention, no-training terms and with redaction. A knowledge base for grounded answers.

- **On-device components:** OCR, the compact classifier, hashing and encryption libraries.

- **Face matching and liveness service:** used only for optional Tier 2 verification.

- **StopNCII and Take It Down:** link-out first; deeper integration later.

- **Platform report forms:** the Takedown Pack follows each platform's categories.

- **PDF generation** for evidence and case reports; **recorded voice or text-to-speech** for guidance.

- **Web push** with neutral text; **payment provider** (roadmap).

## 7. Non-functional requirements

### 7.1 Security

- **NFR-SEC-1:** TLS for all traffic; encryption at rest for any server-held data.

- **NFR-SEC-2:** Vault items are encrypted in the browser (for example AES-GCM with a key derived from her PIN by a slow key-derivation function). The server never holds the key.

- **NFR-SEC-3:** ID and selfie images live in a separate, isolated store with their own keys and automatic deletion.

- **NFR-SEC-4:** Role-based, organisation-scoped access. Users see only their own data; admins see only shared cases.

- **NFR-SEC-5:** An append-only audit log of admin views of sensitive items, exports and status changes. Admins cannot edit it.

- **NFR-SEC-6:** Protection against injection, cross-site scripting, request forgery and file-upload abuse. Uploads are scanned and size-limited.

- **NFR-SEC-7:** Rate limiting and bot protection on OTP, detector and login endpoints.

- **NFR-SEC-8:** Secrets in a secrets manager, never in code. Third-party scripts are pinned and kept to a minimum.

- **NFR-SEC-9:** An independent security review before any pilot with real users.

### 7.2 Privacy and compliance

- **NFR-PRV-1:** Data minimisation: collect only what each feature needs.

- **NFR-PRV-2:** Explicit, revocable consent for every sharing action and for ID processing.

- **NFR-PRV-3:** Comply with Ethiopia's Personal Data Protection Proclamation. Document the legal basis and retention for each data type.

- **NFR-PRV-4:** No selling or sharing of data with advertisers or third parties. AI vendors must not train on or retain user content.

- **NFR-PRV-5:** Right to access and delete personal data.

- **NFR-PRV-6:** A data protection impact assessment before the pilot.

- **NFR-PRV-7:** Cross-border transfers to AI vendors are assessed by the legal lead before launch. Redaction happens before transfer.

- **NFR-PRV-8:** All hackathon demonstrations use fictional or synthetic data only.

### 7.3 Performance and availability

- **NFR-PRF-1:** The on-device detector returns a result in under 2 seconds on a mid-range phone.

- **NFR-PRF-2:** The server detector returns in under 10 seconds for text and under 20 seconds for screenshots.

- **NFR-PRF-3:** The Telegram bot replies to a forwarded message within 10 seconds.

- **NFR-PRF-4:** Pages load in under 4 seconds on 3G; the first screen stays small for poor connections; core pages work offline.

- **NFR-PRF-5:** Availability target of 99% for the core release and 99.5% for the pilot.

### 7.4 Usability and accessibility

- **NFR-USE-1:** A first-time user reaches a detector result in no more than three taps.

- **NFR-USE-2:** Plain, non-judgmental language with no jargon, at a simple reading level.

- **NFR-USE-3:** Readable contrast, scalable text, screen-reader support, large touch targets.

- **NFR-USE-4:** Usability is tested with partner-led, consent-based sessions using fictional scenarios.

### 7.5 Localization

- **NFR-LOC-1:** Full UI and AI output in Amharic, Afaan Oromoo and English. Tigrinya is a labelled beta, then full.

- **NFR-LOC-2:** The Ethiopian calendar is available for dates in the interface and in exported packs.

- **NFR-LOC-3:** Input in Ge'ez script, Qubee and Latin-script Amharic is handled.

- **NFR-LOC-4:** Every string and every guidance script is reviewed by a native speaker. Sensitive wording is reviewed by the social and legal lead.

### 7.6 AI quality and responsibility

- **NFR-AI-1:** Every AI result shows a confidence level and a disclaimer.

- **NFR-AI-2:** A human reviews before any consequential action (account approval, referral, report to authorities).

- **NFR-AI-3:** Evaluate on the labelled benchmark in Appendix A. Track precision, recall and false-alarm rate per category, language and script, and publish the results.

- **NFR-AI-4:** Prefer false alarms over missed threats at the "critical" level. Initial targets, to be validated: recall of at least 90% and precision of at least 75% for critical sextortion and threats on the benchmark. Report actual results honestly.

- **NFR-AI-5:** Test dialect, script and code-mixing variants and analyse errors by group.

- **NFR-AI-6:** Red-team the assistant for victim-blaming, harmful advice and invented legal claims.

- **NFR-AI-7:** Keep documentation for each model and prompt (data sources, limits, version history) and run regression tests before every release.

- **NFR-AI-8:** Review "this is wrong" feedback regularly. No learning from user content without opt-in.

### 7.7 Misuse threat model

| Threat                                       | Mitigation                                                                                                         |
|----------------------------------------------|--------------------------------------------------------------------------------------------------------------------|
| An abuser has access to her phone            | Disguise, PIN, duress PIN, neutral notifications, panic wipe                                                       |
| A man poses as a woman to join the community | Community limited to Tier 2, vouching, revocation, pseudonyms, no personal data visible                            |
| False reports used to harm someone           | AI output labelled as a suggestion, human review, no automatic reporting; the hash chain proves capture, not truth |
| Hash-Shield misused to censor lawful images  | Hashes only from her own submissions, matches hidden pending review, limited to intimate images, audit and appeal  |
| Insider misuse by admins                     | Role limits, per-case sharing, audit logs, organisation agreements, no ID download                                 |
| Leak of ID images                            | Optional Tier 2 only, isolated store, ephemeral retention, view logging                                            |
| Telegram group takeover or bot misuse        | Admin-only configuration, logs, review-before-delete default, least privilege                                      |
| Evidence tampering                           | Hash chain and pack verification code                                                                              |
| Stalkerware on her phone                     | Check-up guidance to use a safe device; Zagol does not claim to detect it                                         |
| Lost PIN locks her out                       | Recovery phrase and optional circle key shares                                                                     |

## 8. Data requirements

### 8.1 Main entities

- **User:** id, pseudonym, phone (hashed or encrypted, optional), tier, language, verification status, trust level, created date.

- **VerificationRecord:** user id, route, result, match score (if used), reviewer, date. Images are held only in the isolated store until deletion.

- **TelegramLink:** user id, Telegram ID, linked channels.

- **EvidenceItem:** id, case id, source, ciphertext reference, encrypted sender identifier, captured time, category, severity, SHA-256 hash, previous-item hash.

- **Case:** id, user id, title, status, shared flag, share mode (anonymous or identified), insight opt-in.

- **ProtectedHash:** user id, perceptual hash, label, date. No image stored.

- **TrustedContact and Alert:** contact, consent state, alert time. No content.

- **ConsentRecord:** user id, purpose, time, state.

- **TakedownLog:** case id, platform, date sent, follow-up date.

- **Organization, AdminUser, Subscription:** for the admin portal and billing.

- **AuditLog:** actor, action, target, time.

- **InsightEvent:** aggregated fields only, no identifiers.

- **LexiconEntry and BenchmarkItem:** synthetic or moderated content only.

- **CommunityPost, Report, Petition:** community features.

### 8.2 Retention

| Data                       | Retention                                                                           |
|----------------------------|-------------------------------------------------------------------------------------|
| Anonymous detector input   | Not stored                                                                          |
| Data sent to the AI vendor | Not retained by the vendor (contractual)                                            |
| ID and selfie images       | Deleted when the decision is made (default within 24 hours, never more than 7 days) |
| Verification result        | Kept while the account exists                                                       |
| Evidence items             | Kept until she deletes them                                                         |
| Shared case copies         | Removed when she withdraws the case, unless a legal hold applies                    |
| Alert records              | Kept for a short fixed period (for example 30 days), no content                     |
| Audit logs                 | Kept for a fixed period (for example 12 months)                                     |
| Insight events             | Aggregated only, no personal data                                                   |
| Account data               | Deleted on request, including backups within a documented period                    |

## 9. Scope and releases

### 9.1 Release 1: core and demonstrable

- M1 landing and quick exit, in Amharic, Afaan Oromoo and English.

- M2 detector with on-device Stage 1 and consented Stage 2, with explanations and guidance.

- M3 Tier 0 and Tier 1 access. Tier 2 verification may be simulated for the demo.

- M4 disguise, PIN, duress PIN, panic wipe and quick exit.

- M5 share-in. M6 Telegram forward flow and flag-only group protection.

- M7 vault with browser encryption, hash chain and a PDF pack with a verification code.

- M8 Photo Shield, Code Red and Takedown Pack.

- M9 Stalking Check-up (basic). M10 grounded assistant.

- M11 "I need help" alert to the circle and the Danger Protocol.

- M12 sharing, secure thread, admin inbox, AI severity and summary.

- M13 Impunity Map on synthetic data. M15 offline mode, simulated USSD and audio guidance.

### 9.2 Release 2: pilot

Tier 2 verification with real partner routes, community rooms and vouching, live USSD/SMS, full Tigrinya, take-over mode, group Hash-Shield, deeper StopNCII integration, billing, live Insights with a partner, voice guidance, iPhone polish.

### 9.3 Release 3: scale

Platform API and trusted-flagger channels, bank and mobile-money integration, Telegram Business, repeat-offender analytics, native apps, fine-tuned Amharic, Afaan Oromoo and Tigrinya models, more Ethiopian languages, public reports, passkeys.

### 9.4 Out of scope

Live-stream detection or prevention; automatic removal of content from other platforms; reading private messages without her action; face-based gender detection; claims of deepfake detection; automatic reporting to authorities; collecting real survivor data during the hackathon.

## 10. Traceability to the judging criteria

| Criterion (weight)                       | Requirements                                                                                           | What judges can see                                                                                              |
|------------------------------------------|--------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------|
| Safety, Privacy and Do No Harm (30%)     | FR-SAF-1 to 9, FR-EVD-3, FR-REG-4 and 7, FR-DET-8 and 10, FR-CIR-1 to 5, NFR-SEC, NFR-PRV, section 7.7 | Disguise, duress PIN, panic wipe; the network tab showing no photo or screenshot upload; ciphertext-only storage |
| Impact and Relevance (25%)               | Section 1.3, FR-DET-7 and 11, FR-RED-1 to 9, FR-SUB, FR-INS                                            | Ethiopian scenario in three languages, Code Red, Impunity Map, a named partner pilot                             |
| Feasibility and Inclusion (25%)          | M15, FR-REG-1 and 4, FR-DET-7 and 8, sections 5 and 9                                                  | Offline demo, USSD simulator, no-ID access, business model and release plan                                      |
| Innovation and Technical Execution (20%) | FR-DET-8, FR-EVD-2, 3 and 8, FR-HSH, Appendix A                                                        | Hybrid detector, tamper test, verified pack, benchmark results                                                   |

## 11. Risks and open questions

### 11.1 Risks

| Risk                                      | Mitigation                                                                        |
|-------------------------------------------|-----------------------------------------------------------------------------------|
| Weak accuracy in local languages          | Benchmark, confidence display, human review, community lexicon, feedback loop     |
| Dependence on a third-party AI vendor     | Hybrid detector, redaction, zero-retention terms, replaceable vendor              |
| Platforms ignore takedown requests        | Hash-matching programmes, Takedown Pack, trusted-flagger partnerships             |
| Telegram limits on private chats          | Forward flow, app-first guidance, Telegram Business as future work                |
| Thin budgets of partner organisations     | Multiple payers, donor-sponsored seats, free basic portal                         |
| Women without an ID are excluded          | Tier 0 and 1 need no ID; partner and vouching routes for Tier 2                   |
| Trust and adoption (fear of surveillance) | Privacy architecture partners can audit, published benchmark, partner endorsement |
| Changes to cyber and data laws            | Legal review, modular consent and retention settings                              |
| Misuse                                    | See section 7.7                                                                   |

### 11.2 Open questions

1.  Which organisation will pilot the portal, and what data-sharing agreement will it sign?

2.  Is access to the Fayda verification API available, or will partner and manual routes be used?

3.  Which SMS, USSD and AI vendors will be used, and do their terms meet the privacy requirements?

4.  What will the organisation subscription cost?

5.  What is the imminent-danger policy and who owns it? The default is FR-CIR-5.

6.  Which hash format is compatible with StopNCII?

7.  Have helpline numbers and referral contacts been verified, and who updates them?

8.  Has the legal lead approved the evidence-pack wording and the cross-border transfer approach?

9.  Who are the native-speaker reviewers for Oromo and Tigrinya?

## 12. Demo acceptance scenario (fictional persona, synthetic data)

1.  **Offline detection.** With data switched off, a visitor pastes a Latin-script Amharic blackmail message. Stage 1 returns "sextortion, high severity" with highlighted phrases and spoken guidance.

2.  **Consent and redaction.** She taps "Deeper check", sees the redacted text that would be sent, and agrees. The network tab shows no screenshot upload.

3.  **Disguise.** She installs the app. It opens as an Ethiopian calendar. Her PIN opens the real app; the duress PIN opens a decoy.

4.  **Share-in.** She shares a message from Telegram into Zagol. It arrives encrypted. The database view shows only ciphertext.

5.  **Telegram forward flow.** She forwards another blackmail message to the bot and receives Amharic guidance. A tamper test on a stored record breaks the hash chain.

6.  **Court-ready pack.** She exports the PDF. A verification code confirms it is unaltered.

7.  **Code Red.** She taps "photos were posted" and gets a Takedown Pack for TikTok and Telegram plus the StopNCII link.

8.  **Photo Shield.** She hashes a synthetic photo on the device. "Check an image" matches an edited copy. Nothing is uploaded.

9.  **Trusted Circle.** She presses "I need help". A friend's Telegram receives a content-free alert.

10. **Advocate pipeline.** She sends the case anonymously and opens a secure thread by case code.

11. **Admin.** The advocate sees an AI severity score, summary and suggested actions, marks the case in progress, and she sees the new status.

12. **Impact and reach.** The Impunity Map shows synthetic trends. The USSD simulator runs in Amharic. The benchmark table shows accuracy per language.

13. **Close.** She triggers panic wipe.

## Appendix A: Benchmark and evaluation plan

- **Data:** synthetic messages written by trained native speakers (optionally drafted with AI, then reviewed). Never real survivor messages.

- **Coverage:** every category (safe, harassment, threat, sextortion, doxxing threat, stalking, impersonation) in every language and script (Ge'ez Amharic, Latin-script Amharic, Afaan Oromoo, English, Tigrinya beta), as text and as screenshots.

- **Hard negatives:** jokes, quotes, news, banter, benign payment requests, and code-mixed text, to measure false alarms.

- **Size:** start with at least 300 labelled items per language and grow with the pilot.

- **Labelling:** two native reviewers per item and a third to settle disagreements. Report agreement.

- **Metrics:** precision, recall and F1 per category, language and script; critical-level recall; false-alarm rate on hard negatives; confusion matrices.

- **Publication:** a dataset card and results table, versioned, re-run for every model or prompt change.

- **Assistant red-team set:** questions designed to elicit blame, unsafe advice and invented legal claims.

## Appendix B: Hackathon data governance checklist

- Every demo uses fictional or synthetic data. No real IDs, photos, messages or case details are collected, uploaded or processed.

- Demo data is labelled as synthetic on screen.

- Helpline numbers (7711, 991, EWLA) and referral contacts are verified before they are shown.

- AI vendor settings for zero retention and no training are confirmed before any live demonstration.

- Legal and social leads review all survivor-facing wording and all Amharic, Afaan Oromoo and Tigrinya text.

- The team can explain, in one minute each, what the server sees, what stays on the device, and what happens if the phone is taken.