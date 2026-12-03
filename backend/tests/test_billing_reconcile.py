"""BUG-025 p6: reconcile our spend estimates with the provider snapshot."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.models.chat import Conversation, Message, MessageRole
from app.models.image_usage import ImageUsage
from app.models.provider_billing import ProviderBilling
from app.models.user import User
from app.services.billing_reconcile import reconcile_billing


async def test_reconcile_compares_our_spend_with_provider(app, owner) -> None:
    user_id = uuid.UUID(owner["user"]["id"])
    start = datetime.now(UTC) - timedelta(days=2)
    # A hair in the future so rows inserted just after this line (whose created_at
    # defaults to "now") still fall inside the snapshot window; otherwise a slow
    # machine can cross a second boundary and the window excludes them.
    end = datetime.now(UTC) + timedelta(minutes=1)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        conversation = Conversation(user_id=user_id, title="C", model="m1")
        session.add(conversation)
        await session.flush()
        session.add_all(
            [
                Message(
                    conversation_id=conversation.id,
                    sequence=1,
                    role=MessageRole.assistant,
                    content="x",
                    model="m1",
                    input_tokens=1,
                    output_tokens=1,
                    cost_rub=Decimal("2.0"),
                ),
                Message(
                    conversation_id=conversation.id,
                    sequence=2,
                    role=MessageRole.assistant,
                    content="y",
                    model="m2",
                    input_tokens=1,
                    output_tokens=1,
                    cost_rub=Decimal("1.0"),
                ),
                ImageUsage(
                    user_id=user_id,
                    provider="aitunnel",
                    model="img",
                    images=1,
                    cost_rub=Decimal("0.5"),
                ),
                ProviderBilling(
                    user_id=user_id,
                    provider_profile_id=None,
                    period_preset=None,
                    group_by="model",
                    timezone="UTC",
                    from_date=start,
                    to_date=end,
                    cost_rub=Decimal("4.0"),
                    data=[
                        {"model": "m1", "cost_rub": 2.5},
                        {"model": "m2", "cost_rub": 1.0},
                    ],
                ),
            ]
        )
        await session.commit()
        result = await reconcile_billing(session, user)

    assert result.provider_total_rub == pytest.approx(4.0)
    assert result.our_total_rub == pytest.approx(3.5)  # 2.0 + 1.0 + 0.5
    assert result.diff_rub == pytest.approx(0.5)
    by = {row.model: row for row in result.by_model}
    assert by["m1"].provider_rub == pytest.approx(2.5)
    assert by["m1"].ours_rub == pytest.approx(2.0)
    assert by["m1"].diff_rub == pytest.approx(0.5)
    assert by["other"].ours_rub == pytest.approx(0.5)


async def test_reconcile_endpoint_404_without_snapshot(client, owner) -> None:
    response = await client.get(
        "/api/v1/admin/provider-billing/reconcile", headers=owner["headers"]
    )
    assert response.status_code == 404
