from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from database.models import DnWebhookDelivery
from dn.webhook_deliveries import RETENTION, WebhookDeliveries


def _delivery(number: int) -> dict[str, str]:
    return {
        "delivery_id": f"msg_1_{number}_{number}",
        "timestamp": "1764680000",
        "signature": f"v1,signature{number}",
        "body": f'{{"events":[{{"sequence":{number}}}]}}',
    }


@pytest.fixture
def deliveries(db_session) -> WebhookDeliveries:
    return WebhookDeliveries()


class TestRecord:
    """Notifications enregistrées dans la table dn_webhook_deliveries réelle"""

    def test_keeps_headers_and_body_as_received(self, db_session, deliveries):
        deliveries.record(**_delivery(1))

        row = db_session.scalars(select(DnWebhookDelivery)).one()
        assert (row.delivery_id, row.timestamp, row.signature, row.body) == tuple(
            _delivery(1).values()
        )
        assert row.received_at is not None

    def test_keeps_repeated_delivery(self, db_session, deliveries):
        """Un renvoi de DN (même webhook-id) est une réception de plus"""
        deliveries.record(**_delivery(1))
        deliveries.record(**_delivery(1))

        assert db_session.scalar(select(func.count(DnWebhookDelivery.id))) == 2

    def test_removes_deliveries_past_retention(self, db_session, deliveries):
        db_session.add(
            DnWebhookDelivery(
                received_at=datetime.now(timezone.utc) - RETENTION - timedelta(hours=1),
                **_delivery(1),
            )
        )
        db_session.add(
            DnWebhookDelivery(
                received_at=datetime.now(timezone.utc) - RETENTION + timedelta(hours=1),
                **_delivery(2),
            )
        )
        db_session.commit()

        deliveries.record(**_delivery(3))

        remaining = db_session.scalars(
            select(DnWebhookDelivery.delivery_id).order_by(DnWebhookDelivery.id)
        ).all()
        assert remaining == ["msg_1_2_2", "msg_1_3_3"]


class TestLatest:
    """Relecture des notifications enregistrées"""

    def test_returns_oldest_first(self, deliveries):
        for number in (1, 2, 3):
            deliveries.record(**_delivery(number))

        result = deliveries.latest()

        assert [d["delivery_id"] for d in result] == [
            "msg_1_1_1",
            "msg_1_2_2",
            "msg_1_3_3",
        ]
        assert set(result[0]) == {
            "received_at",
            "delivery_id",
            "timestamp",
            "signature",
            "body",
        }

    def test_limit_keeps_most_recent(self, deliveries):
        for number in (1, 2, 3):
            deliveries.record(**_delivery(number))

        result = deliveries.latest(limit=2)

        assert [d["delivery_id"] for d in result] == ["msg_1_2_2", "msg_1_3_3"]

    def test_empty(self, deliveries):
        assert deliveries.latest() == []
