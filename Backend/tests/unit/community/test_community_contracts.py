"""Content-free contracts for room aliases and message input validation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import SecretStr, ValidationError

from app.auth.rbac import Principal, Roles
from app.community.router import CommunityMessageIn, _member_alias, _message_out
from app.core.settings import Settings
from app.db.models.community import CommunityMessage


def test_alias_is_stable_inside_a_room_but_changes_between_rooms() -> None:
    settings = Settings.model_construct(hmac_pepper=SecretStr("test-only-pepper"))
    member_id = uuid.uuid4()

    support_alias = _member_alias(member_id, "support", settings)
    assert support_alias == _member_alias(member_id, "support", settings)
    assert support_alias != _member_alias(member_id, "legal_rights", settings)
    assert str(member_id) not in support_alias


def test_message_input_rejects_blank_and_trims_outer_whitespace() -> None:
    assert CommunityMessageIn(body="  I am here.  ").body == "I am here."
    with pytest.raises(ValidationError):
        CommunityMessageIn(body=" \n\t ")


def test_chat_response_does_not_expose_the_account_id() -> None:
    settings = Settings.model_construct(hmac_pepper=SecretStr("test-only-pepper"))
    member_id = uuid.uuid4()
    now = datetime.now(UTC)
    message = CommunityMessage(
        id=uuid.uuid4(),
        user_id=member_id,
        room_id="support",
        body="A private account id stays server-side.",
        status="visible",
        created_at=now,
        expires_at=now + timedelta(days=30),
    )
    principal = Principal(
        user_id=member_id,
        session_id=uuid.uuid4(),
        tier=2,
        language="en",
        mfa_verified_at=None,
        roles=Roles(),
    )

    result = _message_out(message, principal, settings).model_dump(mode="json")

    assert result["author_alias"].startswith("Member ")
    assert str(member_id) not in str(result)
    assert "user_id" not in result
