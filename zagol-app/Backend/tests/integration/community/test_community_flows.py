"""Verified community access, room aliases, reports, moderation, and retention."""

from __future__ import annotations

import base64
import secrets
import uuid
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import update

from app.auth.rbac import Roles
from app.core.time import utcnow
from app.db.models import Session, User
from app.db.models.community import CommunityMessage
from app.workers.retention import sweep_community_messages
from tests.integration.auth.conftest import Api, csrf

pytestmark = pytest.mark.integration


def new_secret() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip("=")


async def register_tier2(api: Api, client: httpx.AsyncClient) -> tuple[uuid.UUID, str]:
    response = await client.post(
        "/api/v1/auth/code/register",
        json={"secret": new_secret(), "language": "en"},
    )
    assert response.status_code == 201, response.text
    me = response.json()
    user_id = uuid.UUID(me["id"])
    async with api.app.state.sessionmaker() as db:
        await db.execute(update(User).where(User.id == user_id).values(tier=2))
        await db.commit()
    return user_id, str(me["pseudonym"])


async def join(client: httpx.AsyncClient) -> None:
    access = await client.get("/api/v1/community/access")
    assert access.status_code == 200, access.text
    joined = await client.post(
        "/api/v1/community/join",
        headers=csrf(client),
        json={"rules_version": access.json()["rules_version"], "accepted": True},
    )
    assert joined.status_code == 200, joined.text


async def test_tier2_gate_and_rules_acceptance(api: Api) -> None:
    async with api.client() as client:
        registration = await client.post(
            "/api/v1/auth/code/register", json={"secret": new_secret(), "language": "en"}
        )
        assert registration.status_code == 201
        denied = await client.get("/api/v1/community/access")
        assert (denied.status_code, denied.json()["code"]) == (403, "verification_required")

        user_id = uuid.UUID(registration.json()["id"])
        async with api.app.state.sessionmaker() as db:
            await db.execute(update(User).where(User.id == user_id).values(tier=2))
            await db.commit()

        access = await client.get("/api/v1/community/access")
        assert access.status_code == 200
        assert access.json()["joined"] is False
        assert any("not end-to-end encrypted" in rule for rule in access.json()["rules"])
        assert any("30 days" in rule for rule in access.json()["rules"])
        assert [room["id"] for room in access.json()["rooms"]] == [
            "support",
            "legal_rights",
            "tech_safety",
        ]

        denied_messages = await client.get("/api/v1/community/rooms/support/messages")
        assert (denied_messages.status_code, denied_messages.json()["code"]) == (
            403,
            "community_join_required",
        )
        stale = await client.post(
            "/api/v1/community/join",
            headers=csrf(client),
            json={"rules_version": "old-version", "accepted": True},
        )
        assert stale.status_code == 409
        assert (
            await client.post(
                "/api/v1/community/join",
                headers=csrf(client),
                json={"rules_version": access.json()["rules_version"], "accepted": True},
            )
        ).status_code == 200


async def test_room_messages_actions_reports_and_review_retention(api: Api) -> None:
    async with api.client() as author, api.client() as member, api.client() as moderator:
        author_id, author_pseudonym = await register_tier2(api, author)
        member_id, _ = await register_tier2(api, member)
        await join(author)
        await join(member)

        support = await author.post(
            "/api/v1/community/rooms/support/messages",
            headers=csrf(author),
            json={"body": "A message that should not expose my account id."},
        )
        assert support.status_code == 200, support.text
        support_message = support.json()
        legal = await author.post(
            "/api/v1/community/rooms/legal_rights/messages",
            headers=csrf(author),
            json={"body": "A separate room alias."},
        )
        assert legal.status_code == 200
        assert support_message["author_alias"].startswith("Member ")
        assert support_message["author_alias"] != legal.json()["author_alias"]
        assert author_pseudonym not in support_message["author_alias"]
        assert "user_id" not in support_message
        assert str(author_id) not in support.text
        assert "A message that should not expose my account id." not in api.logs.getvalue()

        listed = await member.get("/api/v1/community/rooms/support/messages")
        assert listed.status_code == 200
        assert [item["id"] for item in listed.json()] == [support_message["id"]]
        assert listed.json()[0]["body"] == "A message that should not expose my account id."
        assert str(author_id) not in listed.text

        muted = await member.post(
            f"/api/v1/community/messages/{support_message['id']}/actions/mute",
            headers=csrf(member),
            json={"enabled": True},
        )
        assert muted.status_code == 200
        hidden_by_mute = await member.get("/api/v1/community/rooms/support/messages")
        assert hidden_by_mute.json() == []
        actions = await member.get("/api/v1/community/rooms/support/actions")
        assert actions.status_code == 200
        assert actions.json()[0]["member_alias"] == support_message["author_alias"]
        assert (
            await member.delete(
                f"/api/v1/community/actions/{actions.json()[0]['id']}",
                headers=csrf(member),
            )
        ).status_code == 200
        assert len((await member.get("/api/v1/community/rooms/support/messages")).json()) == 1
        assert (
            await member.post(
                f"/api/v1/community/messages/{support_message['id']}/actions/block",
                headers=csrf(member),
                json={"enabled": True},
            )
        ).status_code == 200
        assert (await member.get("/api/v1/community/rooms/support/messages")).json() == []
        block = (await member.get("/api/v1/community/rooms/support/actions")).json()[0]
        assert block["action"] == "block"
        assert (
            await member.delete(
                f"/api/v1/community/actions/{block['id']}",
                headers=csrf(member),
            )
        ).status_code == 200

        report_payload = {"reason": "privacy"}
        report = await member.post(
            f"/api/v1/community/messages/{support_message['id']}/reports",
            headers=csrf(member),
            json=report_payload,
        )
        assert report.status_code == 200
        duplicate = await member.post(
            f"/api/v1/community/messages/{support_message['id']}/reports",
            headers=csrf(member),
            json=report_payload,
        )
        assert duplicate.status_code == 409

        deleted = await author.delete(
            f"/api/v1/community/messages/{support_message['id']}",
            headers=csrf(author),
        )
        assert deleted.status_code == 200
        hidden = await member.get("/api/v1/community/rooms/support/messages")
        assert hidden.json()[0]["body"] is None
        assert hidden.json()[0]["status"] == "deleted"

        moderator_id, _ = await register_tier2(api, moderator)

        async def resolve_roles(_db: object, user_id: uuid.UUID) -> Roles:
            return Roles(super_admin=user_id == moderator_id)

        api.app.state.role_resolver = resolve_roles
        now = utcnow()
        async with api.app.state.sessionmaker() as db:
            await db.execute(
                update(Session).where(Session.user_id == moderator_id).values(mfa_verified_at=now)
            )
            await db.execute(
                update(CommunityMessage)
                .where(CommunityMessage.id == uuid.UUID(support_message["id"]))
                .values(expires_at=now - timedelta(seconds=1))
            )
            await db.commit()

        pending = await moderator.get("/api/v1/community/moderation/reports")
        assert pending.status_code == 200, pending.text
        assert len(pending.json()) == 1
        assert pending.json()[0]["message_body"] == (
            "A message that should not expose my account id."
        )
        assert str(author_id) not in pending.text
        assert str(member_id) not in pending.text
        report_id = pending.json()[0]["id"]
        resolved = await moderator.post(
            f"/api/v1/community/moderation/reports/{report_id}/resolve",
            headers=csrf(moderator),
            json={"action": "dismiss"},
        )
        assert resolved.status_code == 200, resolved.text

        deleted_count = await sweep_community_messages(
            {"sessionmaker": api.app.state.sessionmaker}, now=now
        )
        assert deleted_count == 1
        async with api.app.state.sessionmaker() as db:
            assert await db.get(CommunityMessage, uuid.UUID(support_message["id"])) is None
