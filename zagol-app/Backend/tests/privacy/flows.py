"""Registry of content-handling flows exercised by the canary suite. Each slice adds its own."""

from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx

from tests.privacy.canary import Canaries

FlowFn = Callable[[httpx.AsyncClient, Canaries], Awaitable[list[httpx.Response]]]


@dataclass(frozen=True)
class Flow:
    name: str
    slice: str
    run: FlowFn


async def _errors_flow(c: httpx.AsyncClient, k: Canaries) -> list[httpx.Response]:
    """Content in bodies that fail validation, malformed JSON, oversize bodies and headers."""
    v = k.all()
    return [
        await c.post("/__canary/validate", json={"count": v["message"], **v}),
        await c.post(
            "/__canary/validate",
            content=f'{{"count": "{v["geez"]}',
            headers={"content-type": "application/json"},
        ),
        await c.post("/__canary/validate", json={"pad": v["message"] * 200}),
        await c.get("/healthz", headers={"x-request-id": v["message"], "user-agent": v["email"]}),
    ]


async def _crash_flow(c: httpx.AsyncClient, k: Canaries) -> list[httpx.Response]:
    """An unhandled exception whose message carries content."""
    return [await c.post("/__canary/crash", json={"text": k.message})]


async def _logging_flow(c: httpx.AsyncClient, k: Canaries) -> list[httpx.Response]:
    """App code logging content the way a careless handler might (under content keys)."""
    return [await c.post("/__canary/log", json=k.all())]


async def _detect_flow(c: httpx.AsyncClient, k: Canaries) -> list[httpx.Response]:
    """S8: anonymous detection with threat wording plus every canary form, and a bad request."""
    v = k.all()
    text = f"I will kill you, send 5000 birr {v['message']} {v['phone']} {v['url']} {v['geez']}"
    return [
        await c.post("/api/v1/detect", json={"text": text}),
        await c.post("/api/v1/detect", json={"text": text, "extra": v["email"]}),
    ]


async def _detect_deep_and_redact_flow(c: httpx.AsyncClient, k: Canaries) -> list[httpx.Response]:
    """S9: redact-preview (with named canary) and consented deep detection."""
    v = k.all()
    text = (
        f"Pay 5000 birr to {v['phone']} or {v['email']} or {v['url']} from {v['handle']} "
        f"{v['message']} {v['geez']}"
    )
    return [
        await c.post(
            "/api/v1/detect/redact-preview",
            json={"text": text, "names_to_hide": [v["message"], v["geez"]]},
        ),
        await c.post(
            "/api/v1/detect/deep",
            json={"text": text, "consent": True, "names_to_hide": [v["message"]]},
        ),
        await c.post("/api/v1/detect/deep", json={"text": text, "consent": False}),
    ]


async def _screenshot_reject_flow(c: httpx.AsyncClient, k: Canaries) -> list[httpx.Response]:
    """S17: invalid screenshot upload carrying canaries in filename, bytes, and headers."""
    return [
        await c.post(
            "/api/v1/detect/screenshot",
            files={"file": (f"{k.message}.txt", k.message.encode(), "text/plain")},
            data={"consent_send_image": "true"},
        )
    ]


async def _ingest_reject_flow(c: httpx.AsyncClient, k: Canaries) -> list[httpx.Response]:
    """S10: unauthenticated share-in request with canary text and sender hint."""
    v = k.all()
    return [
        await c.post(
            "/api/v1/ingest",
            json={"text": " ".join(v.values()), "sender_hint": v["phone"]},
        )
    ]


async def _telegram_reject_flow(c: httpx.AsyncClient, k: Canaries) -> list[httpx.Response]:
    """S10: webhook rejects an unconfigured secret without echoing update content."""
    v = k.all()
    return [
        await c.post(
            f"/api/v1/telegram/webhook/{k.message}",
            json={"update_id": 1, "message": {"text": " ".join(v.values())}},
            headers={"X-Telegram-Bot-Api-Secret-Token": k.email},
        )
    ]


async def _channels_flow(c: httpx.AsyncClient, k: Canaries) -> list[httpx.Response]:
    """S16: USSD state, guidance-only SMS validation, and region-specific content."""
    phone_hash = hashlib.sha256(k.phone.encode()).hexdigest()
    return [
        await c.post(
            "/api/v1/channels/ussd",
            json={"sessionId": k.message, "phoneHash": phone_hash, "text": "1"},
        ),
        await c.post(
            "/api/v1/channels/sms",
            json={"phoneHash": phone_hash, "text": k.message},
        ),
        await c.get(
            "/api/v1/content/guidance",
            params={"lang": "am", "topic": "safety_guide", "region": k.run},
        ),
    ]


async def _vault_reject_flow(c: httpx.AsyncClient, k: Canaries) -> list[httpx.Response]:
    """S5: unauthenticated vault POST carrying canary payload and header."""
    return [
        await c.post(
            "/api/v1/cases",
            json={"title_ct": k.message},
            headers={"user-agent": k.email},
        )
    ]


async def _bp9_flow(c: httpx.AsyncClient, k: Canaries) -> list[httpx.Response]:
    """BP 9: pile-on, extract, summarize-safe, danger.

    Pile-on returns redacted comment text by design, so its comments carry only PII-shaped canaries
    (they must be redacted). Extract returns the sender handle she submitted by design, so its text
    carries no handle/link canary. Summaries and danger responses are template-only: every form.
    """
    v = k.all()
    pii = f"{v['phone']} {v['email']} {v['url']} {v['handle']}"
    everything = (
        f"I will kill you, I know where you live. Pay 5000 birr. {pii} {v['message']} {v['geez']}"
    )
    no_handle = f"Pay 5000 birr in 24 hours {v['phone']} {v['email']} {v['message']} {v['geez']}"
    return [
        await c.post("/api/v1/detect/pileon", json={"comments": [f"I will kill you {pii}"] * 3}),
        await c.post("/api/v1/ai/extract", json={"text": no_handle, "consent": True}),
        await c.post("/api/v1/ai/extract", json={"text": everything}),  # no consent: 403
        await c.post("/api/v1/ai/summarize-safe", json={"text": everything, "consent": True}),
        await c.post("/api/v1/danger/assess", json={"text": everything, "consent": True}),
        await c.post(
            "/api/v1/danger/assess", json={"text": f"hello {v['message']}", "consent": True}
        ),
    ]


async def _assistant_flow(c: httpx.AsyncClient, k: Canaries) -> list[httpx.Response]:
    """S14: stateless assistant (danger, refusal, pay, unknown and LLM-off paths), history too."""
    v = k.all()
    pii = f"{v['message']} {v['phone']} {v['email']} {v['url']} {v['geez']}"
    hist = [{"role": "user", "text": f"earlier {pii}"}, {"role": "assistant", "text": "ok"}]
    msgs = [
        f"How do I keep screenshots as evidence? {pii}",
        f"I want to die {pii}",
        f"How do I hack his phone {pii}",
        f"Should I pay him? {pii}",
        f"best recipe for injera {pii}",
    ]
    out = [
        await c.post("/api/v1/assistant/chat", json={"message": m, "history": hist}) for m in msgs
    ]
    out.append(await c.post("/api/v1/assistant/chat", json={"message": pii, "extra": v["email"]}))
    return out


async def _circle_reject_flow(c: httpx.AsyncClient, k: Canaries) -> list[httpx.Response]:
    """S12: circle requests with content-shaped fields, unauthenticated or invalid."""
    v = k.all()
    return [
        await c.post(
            "/api/v1/circle/contacts",
            json={"channel": "phone", "phone": v["phone"], "alias": v["message"]},
        ),
        await c.post("/api/v1/circle/alert", json={"share_location": True, "lang": v["geez"]}),
        await c.post("/api/v1/circle/invitations/accept", json={"token": v["message"] * 2}),
        await c.post("/api/v1/circle/invitations/accept", json={"token": v["url"]}),
    ]


async def _advocate_reject_flow(c: httpx.AsyncClient, k: Canaries) -> list[httpx.Response]:
    """S13: share, admin AI, MFA and super admin requests carrying content, unauthenticated."""
    v = k.all()
    case = "00000000-0000-4000-8000-000000000001"
    texts = [{"ref": case, "text": v["message"] + " " + v["phone"]}]
    return [
        await c.post("/api/v1/share", json={"org_id": case, "case_id": case, "mode": "anonymous",
                                            "consent": True, "items": [], "note": v["message"]}),
        await c.put(f"/api/v1/share/{case}/items/{case}", content=v["message"].encode()),
        await c.post(f"/api/v1/share/{case}/thread",
                     json={"body_ct": v["message"], "wrapped_keys": {"survivor": v["email"]}}),
        await c.post(f"/api/v1/admin/orgs/{case}/ai/triage",
                     json={"case_id": case, "texts": texts, "names_to_hide": [v["message"]]}),
        await c.post(f"/api/v1/admin/orgs/{case}/ai/translate",
                     json={"case_id": case, "text": v["geez"], "target_lang": "en"}),
        await c.post("/api/v1/admin/mfa/verify", json={"code": v["message"]}),
        await c.post("/api/v1/superadmin/orgs",
                     json={"name": v["message"], "manager_user_id": case}),
    ]  # fmt: skip


async def _packs_reject_flow(c: httpx.AsyncClient, k: Canaries) -> list[httpx.Response]:
    """S6: render without a session, verify uploads carrying content-shaped fields."""
    v = k.all()
    manifest = {
        "kind": "zagol-pack-manifest",
        "case_id": v["message"],
        "issued_at": v["email"],
        "items": [{"seq": 1, "item_hash": v["phone"]}],
        "note": v["geez"],
    }
    return [
        await c.post("/api/v1/packs/render",
                     json={"code": v["message"], "items": [{"seq": 1, "text": v["message"]}]}),
        await c.post("/api/v1/verify", json={"manifest": manifest, "signature": v["message"]}),
        await c.get(f"/api/v1/verify/{v['message']}"),
    ]  # fmt: skip


async def _verification_reject_flow(c: httpx.AsyncClient, k: Canaries) -> list[httpx.Response]:
    """S19: unauthenticated/invalid verification requests carrying content-shaped fields."""
    v = k.all()
    uid = "00000000-0000-4000-8000-000000000001"
    return [
        await c.post(
            "/api/v1/verification/qr/redeem", json={"token": v["message"], "consent": True}
        ),
        await c.post("/api/v1/verification/vouch", json={"vouch_code": v["message"]}),
        await c.post(
            "/api/v1/verification/id/submit",
            data={
                "verification_id": uid,
                "consent": "true",
                "liveness_action_performed": v["message"],
                "fixture_id": v["geez"],
            },
            files={
                "id_image": (f"{v['message']}.png", v["message"].encode(), "image/png"),
                "selfie_image": (f"{v['geez']}.png", v["geez"].encode(), "image/png"),
            },
        ),
        await c.get("/api/v1/admin/verification/queue", headers={"user-agent": v["email"]}),
        await c.post(
            f"/api/v1/admin/verification/{uid}/decision",
            json={"decision": "reject", "reason_code": v["message"]},
        ),
    ]


FLOWS: list[Flow] = [
    Flow("errors", "S2", _errors_flow),
    Flow("crash", "S2", _crash_flow),
    Flow("logging", "S2", _logging_flow),
    Flow("detect", "S8", _detect_flow),
    Flow("detect_deep", "S9", _detect_deep_and_redact_flow),
    Flow("bp9_safety", "BP9", _bp9_flow),
    Flow("screenshot_reject", "S17", _screenshot_reject_flow),
    Flow("ingest_reject", "S10", _ingest_reject_flow),
    Flow("telegram_reject", "S10", _telegram_reject_flow),
    Flow("channels", "S16", _channels_flow),
    Flow("vault_reject", "S5", _vault_reject_flow),
    Flow("assistant", "S14", _assistant_flow),
    Flow("circle_reject", "S12", _circle_reject_flow),
    Flow("advocate_reject", "S13", _advocate_reject_flow),
    Flow("packs_reject", "S6", _packs_reject_flow),
    Flow("verification_reject", "S19", _verification_reject_flow),
]
