"""
Notifications webhook reçues de DN, gardées brutes (table `dn_webhook_deliveries`).

Elles servent aux tests de réception : relire ce que DN a envoyé (en-têtes
Standard Webhooks et corps tel quel), pour vérifier la signature, les renvois et
le contenu des lots. Elles sont effacées au bout de quelques jours.
"""

from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from database.models import DnWebhookDelivery
from database.session import SessionLocal

# Durée de conservation : celle des évènements chez DN, qui ne les renvoie
# plus au-delà
RETENTION = timedelta(days=7)
# Nombre maximal de notifications relues en une fois
MAX_LISTED = 500


class WebhookDeliveries:
    """Enregistre et relit les notifications webhook reçues de DN."""

    def __init__(self, session_factory: Callable[[], Session] = SessionLocal):
        self._session_factory = session_factory

    def record(
        self, delivery_id: str, timestamp: str, signature: str, body: str
    ) -> None:
        """
        Enregistre une notification reçue, et efface celles qui ont dépassé la
        durée de conservation.
        """
        now = datetime.now(timezone.utc)
        with self._session_factory() as db:
            db.execute(
                delete(DnWebhookDelivery).where(
                    DnWebhookDelivery.received_at < now - RETENTION
                )
            )
            db.add(
                DnWebhookDelivery(
                    received_at=now,
                    delivery_id=delivery_id,
                    timestamp=timestamp,
                    signature=signature,
                    body=body,
                )
            )
            db.commit()

    def latest(self, limit: int = MAX_LISTED) -> list[dict[str, str]]:
        """
        Notifications les plus récentes (au plus `limit`), de la plus ancienne
        à la plus récente.
        """
        with self._session_factory() as db:
            rows = db.scalars(
                select(DnWebhookDelivery)
                .order_by(
                    DnWebhookDelivery.received_at.desc(), DnWebhookDelivery.id.desc()
                )
                .limit(min(limit, MAX_LISTED))
            ).all()

        return [_as_dict(row) for row in reversed(rows)]


# --- Helpers privés (module) ---


def _as_dict(row: DnWebhookDelivery) -> dict[str, str]:
    """Notification sous forme sérialisable en JSON."""
    return {
        "received_at": row.received_at.isoformat(),
        "delivery_id": row.delivery_id,
        "timestamp": row.timestamp,
        "signature": row.signature,
        "body": row.body,
    }
