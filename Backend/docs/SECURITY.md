# Security and privacy posture

This document describes the current backend implementation, not a certification or guarantee.
The application is still in development and must not be used with real survivor data until an
independent security review, legal/privacy review, and pilot readiness checks are complete.
Demonstrations and fixtures must use synthetic data.

## What the server can see

| Flow | Server visibility | Persistence |
|---|---|---|
| `/detect`, deep detection, and screenshot OCR | Submitted text or OCR output is plaintext in request memory. Deep LLM calls are disabled by default; when enabled, redaction runs before the provider call. | The detection endpoints do not store the submitted content. Logs contain sizes, timings, reason codes, and status only. |
| `/ingest` and Telegram forwards | The server receives plaintext to classify and seal it. Telegram also receives the message before it reaches Zagol. | Evidence content is sealed to the user's public key and stored as ciphertext; the database stores chain and classification metadata. |
| Vault items | The server sees ciphertext and metadata, not the plaintext or the user's private key. | Ciphertext in object storage; metadata and chain records in PostgreSQL. |
| Advocate sharing and AI assistance | Sharing requires explicit per-case consent. The server sees submitted content in memory for configured AI operations, after redaction before an LLM call. | Shared items and thread messages are encrypted to recipients. AI outputs are not stored. Audit rows contain only allow-listed metadata. |
| Evidence-pack rendering | The server receives the plaintext items the user selected for the pack and renders them in memory. | The PDF is returned to the caller; only its hash and render time are stored. |
| Tier 2 verification | The server processes ID/selfie bytes and extracted fields. A review-range result stores encrypted images in an isolated bucket. | Images are encrypted with a dedicated `ID_IMAGE_ENCRYPTION_KEY`, or a domain-separated key derived from `SECRET_KEY`; they are deleted at decision or expiry. |
| USSD/SMS guidance | USSD receives a session id and a phone hash, not a raw phone number; SMS accepts fixed keywords only and rejects free-form abuse content. | USSD Redis keys are HMAC-derived and values contain only the language, with a short TTL. SMS guidance content is not persisted by the endpoint. |
| Community chat | The server receives and can read each message. Other verified members see a stable pseudonym scoped to that room; the account id is not included in the chat API response. Authorized moderators can read messages attached to pending reports. | Messages are stored as plaintext in PostgreSQL. Unreported messages are deleted after 30 days; a reported message is retained until its pending review is resolved. There are no direct messages or attachment uploads. |

Plaintext can still exist in process memory during the request flows above. Zagol cannot protect
against a compromised host, a malicious process administrator, device spyware, or a third-party
channel retaining data outside Zagol's control.

## Controls currently implemented

- Opaque, rotating session cookies; no JWT bearer authentication. Unsafe cookie-authenticated
  requests require the CSRF token. Access cookies last 15 minutes by default, sessions have a
  30-day absolute expiry and 7-day idle expiry.
- Security response headers, an explicit CORS allowlist, request-body limits, safe request ids,
  RFC 7807 errors without input echoes, and log scrubbing. Request bodies and access logs are not
  enabled.
- Rate limiting and login/OTP lockouts. Phone identifiers are HMACed for persistence and
  rate-limit subjects; raw phone values are not intended for logs or Redis.
- Least-privilege PostgreSQL roles, organisation-scoped access, append-only audit rows, explicit
  sharing consent, encrypted vault storage, and a separate encrypted ID-image bucket.
- Upload validation includes size, media type, dimensions, and image re-encoding/metadata removal.
  PDF HTML escapes supplied values; no application endpoint fetches a user-supplied URL.
- Group Telegram handling is currently flag/notify oriented. User-requested `/delete_all` is
  audited; the bot does not silently delete group messages. Personal Hash-Shield checks are
  scoped to the submitting user's hashes. There is no global hash-matching/censorship workflow;
  group-wide matches and their human-review/appeal process remain future work.
- Community members must be Tier 2 verified and accept the current room rules before reading or
  sending messages. Aliases are HMAC-derived per room, not end-to-end anonymity: the server stores
  the account relationship, and authorized moderators can inspect reported message text. Users can
  delete their own messages; if a message has a pending report, its content remains hidden from the
  room but available to moderators until review. Mute and block hide that member's messages from
  the requesting member in that room.
- Retention sweeps use timestamps and ids only: sessions are removed after expiry or 30 days after
  revocation; alerts default to 30 days; audit rows to 365 days; ID images default to 24 hours and
  are capped at 7 days; unreported community messages expire after 30 days, while pending reports
  prevent message deletion until moderator review. OTP challenges default to a 5-minute TTL; USSD
  sessions default to 180 seconds.

## Password and key derivation

Code-only accounts never send the user's PIN or phrase. The server receives a 32-64 byte
client-derived secret and hashes it with libsodium/PyNaCl Argon2id (`argon2id13`). The default
server profile is `interactive`; profile costs in the current PyNaCl build are:

| Profile | Argon2id operations | Memory |
|---|---:|---:|
| `interactive` (default) | 2 | 67,108,864 bytes (64 MiB) |
| `moderate` | 3 | 268,435,456 bytes (256 MiB) |
| `min` (tests only) | 1 | 8,192 bytes |

Production deployments should use `interactive` or `moderate`, never `min`. The server does not
derive a key from the PIN for vault decryption.

The client key-bag contract uses Argon2id13 and a random 16-byte salt; the documented moderate
profile is 3 operations and 268,435,456 bytes, followed by authenticated wrapping of the private
key. `KdfParams` currently accepts `opslimit` 1-64 and `memlimit` from 8 KiB to 1 GiB, so the
server-side schema bounds inputs but does not force every client to use the documented moderate
profile.
See [CRYPTO_CONTRACT.md](./CRYPTO_CONTRACT.md).

## External services and known limits

- **Telegram:** Telegram sees messages users forward to the bot and controls its own retention,
  transport, metadata, and group history. Zagol only controls its webhook processing and stored
  ciphertext. Use HTTPS and a configured webhook secret; the secret does not make Telegram
  end-to-end encrypted.
- **SMS:** The application currently uses the in-memory console provider. A deployed SMS gateway
  would see destination numbers and the SMS body. Keep SMS content to neutral, fixed guidance;
  do not send abuse content. Provider contracts and data-location/retention terms need review
  before enabling a real provider.
- **LLM vendor:** LLM use is disabled by default and all access goes through the redaction layer.
  Redaction reduces exposure but cannot guarantee removal of every identifier. When a live provider
  is enabled, it receives the redacted prompt. Vendor retention, training, data-location, and
  deletion terms have not been independently verified here and require legal approval before use
  with real data.
- **Infrastructure:** Application-level encryption protects vault objects and ID images. This
  repository does not enforce encryption for PostgreSQL disks, Redis persistence, MinIO/S3 disks,
  backups, or deployment volumes; configure and verify those separately. Secret rotation,
  backup-retention limits, TLS termination, and production access controls are deployment
  responsibilities.
- **Hash-Shield:** The current API is a private, user-scoped hash registry. It is not a global
  image database and does not automatically report, block, or remove content. No global
  pending-review/appeal workflow is implemented.
- **Operational review:** Dependency scanning, Bandit, a local high-confidence secrets scan, and
  automated tests are not substitutes for penetration testing, threat-led review, DPIA, or
  native/legal review.

## Checks and reporting

- `make canary` requires the local service stack (`make up`). It runs unique markers through the
  registered content flows and scans application logs, database dumps, Redis keys and values,
  object keys/metadata/bodies, ARQ payloads, and HTTP error/response bodies.
- `make security` runs Bandit and `scripts/check_secrets.py`. The secrets scanner reports file and
  line only and checks common private-key and provider-token formats; it is not a general
  high-entropy or historical-secret detector.
- `make audit` runs `pip-audit` against the locked dependency tree.
- `make performance` writes `reports/security/performance-smoke.xml` with measured text detection,
  screenshot OCR, Telegram-forward, and PDF-render latency. SRS NFR-PRF-2 sets 10 seconds for text
  detection and 20 seconds for screenshots; NFR-PRF-3 sets 10 seconds for Telegram replies. The
  SRS does not set a PDF-render latency limit, so PDF latency is reported but is not treated as an
  NFR pass/fail threshold. These smoke tests are not production load tests.

## Incident response outline

1. Disable the affected endpoint/integration or isolate the affected service; use the LLM kill
   switch and revoke sessions or credentials as appropriate.
2. Preserve relevant metadata, audit entries, deployment configuration, and security logs without
   copying survivor content into tickets or incident notes.
3. Identify affected data classes, systems, time window, and external processors. Rotate exposed
   secrets/keys and invalidate affected sessions; assess whether ciphertext or key material was
   exposed separately.
4. Notify the security/privacy lead and follow the organisation's approved legal and regulatory
   notification process. Do not invent notification timelines or legal conclusions.
5. Restore only from reviewed backups, verify access controls and retention state, and document
   root cause, containment, user-protection steps, and follow-up tests.

Before a real-user pilot, assign incident owners and contacts, rehearse this process, and complete
the independent review and privacy/legal assessments.
