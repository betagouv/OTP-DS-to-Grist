"""Blueprint de réception des webhooks (préfixe /api/webhooks).

Contrairement aux autres blueprints, ces routes ne portent pas de jeton
widget : l'appelant est un serveur externe, authentifié par la signature de
sa notification. Elles sont exemptées du jeton (`security/widget_auth.py`)
et du comptage des 4xx pour le bannissement d'IP (`security/ip_blocklist.py`).
"""

from flask import Blueprint, Response, request
from sqlalchemy.exc import SQLAlchemyError

from api.responses import error_response
from dn.exceptions import WebhookSecretInvalidError
from dn.webhook_deliveries import WebhookDeliveries
from dn.webhook_reception import MAX_BODY_BYTES, forced_status, refusal_reason
from utils.constants import (
    DN_WEBHOOK_FORCED_STATUS,
    DN_WEBHOOK_PREVIOUS_SECRET,
    DN_WEBHOOK_SECRET,
)
from utils.log import full_message_of, log, log_error

webhook_routes = Blueprint("webhooks", __name__, url_prefix="/api/webhooks")

# Notifications webhook reçues de DN, gardées pour les tests de réception
webhook_deliveries = WebhookDeliveries()


@webhook_routes.post("/dn")
def dn():
    """
    Réception des notifications webhook de DN : authentifiées par leur
    signature, gardées brutes, puis acquittées par un 204.

    Désactivée (404) tant que DN_WEBHOOK_SECRET n'est pas définie.
    """
    if not DN_WEBHOOK_SECRET:
        return error_response("Réception des webhooks DN désactivée", 404)

    if (request.content_length or 0) > MAX_BODY_BYTES:
        return error_response("Notification trop volumineuse", 413)
    body = request.stream.read(MAX_BODY_BYTES + 1)
    if len(body) > MAX_BODY_BYTES:
        return error_response("Notification trop volumineuse", 413)

    secrets = {"actuel": DN_WEBHOOK_SECRET, "précédent": DN_WEBHOOK_PREVIOUS_SECRET}
    try:
        refusal = refusal_reason(request.headers, body, secrets)
    except WebhookSecretInvalidError as e:
        # Configuration à corriger : 500, DN renverra la notification plus tard
        log_error(f"Notification webhook DN non vérifiable : {full_message_of(e)}")
        return error_response("Réception des webhooks DN mal configurée", 500)

    if refusal is not None:
        log(f"Notification webhook DN refusée : {refusal}")
        return error_response("Notification non authentifiée", 401)

    delivery_id = request.headers["webhook-id"]
    try:
        webhook_deliveries.record(
            delivery_id=delivery_id,
            timestamp=request.headers["webhook-timestamp"],
            signature=request.headers["webhook-signature"],
            body=body.decode("utf-8", errors="replace"),
        )
    except SQLAlchemyError as e:
        # 500 : DN renverra la notification plus tard
        log_error(
            f"Notification webhook DN {delivery_id} non enregistrée : {full_message_of(e)}"
        )
        return error_response("Notification non enregistrée", 500)

    log(f"Notification webhook DN reçue : {delivery_id}")
    status = forced_status(DN_WEBHOOK_FORCED_STATUS)
    if status is not None:
        return error_response("Code imposé par DN_WEBHOOK_FORCED_STATUS", status)

    return Response(status=204)
