"""Blueprint des webhooks (préfixe /api/webhooks).

Contrairement aux autres blueprints, ces routes ne portent pas de jeton
widget (`security/widget_auth.py`) :

- la réception est appelée par les serveurs de DN, authentifiés par la
  signature de leur notification ; ses refus ne comptent pas pour le
  bannissement d'IP (`security/ip_blocklist.py`) ;
- la lecture des livraisons sert aux tests de réception, avec un jeton
  d'admin ; ses refus comptent, contre la recherche du jeton par essais.
"""

import hmac

from flask import Blueprint, Response, jsonify, request
from sqlalchemy.exc import SQLAlchemyError

from api.responses import error_response
from dn.exceptions import WebhookSecretInvalidError
from dn.webhook_deliveries import MAX_LISTED, WebhookDeliveries
from dn.webhook_reception import MAX_BODY_BYTES, forced_status, refusal_reason
from utils.constants import (
    DN_WEBHOOK_FORCED_STATUS,
    DN_WEBHOOK_PREVIOUS_SECRET,
    DN_WEBHOOK_READ_TOKEN,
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


@webhook_routes.get("/dn/deliveries")
def dn_deliveries():
    """
    Notifications webhook DN gardées, de la plus ancienne à la plus récente,
    pour les tests de réception (`?limit=` : au plus 500).

    Jeton d'admin attendu dans `Authorization: Bearer <jeton>`. Désactivée
    (404) tant que DN_WEBHOOK_READ_TOKEN n'est pas définie.
    """
    if not DN_WEBHOOK_READ_TOKEN:
        return error_response("Lecture des webhooks DN désactivée", 404)

    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(
        token.strip().encode(), DN_WEBHOOK_READ_TOKEN.encode()
    ):
        return error_response("Jeton d'admin requis", 401)

    raw_limit = request.args.get("limit", str(MAX_LISTED))
    if not raw_limit.isdigit() or int(raw_limit) < 1:
        return error_response("Paramètre limit invalide", 400)
    limit = int(raw_limit)

    try:
        deliveries = webhook_deliveries.latest(limit=limit)
    except SQLAlchemyError as e:
        log_error(
            f"Lecture des notifications webhook DN impossible : {full_message_of(e)}"
        )
        return error_response("Lecture des notifications impossible", 500)

    return jsonify({"success": True, "deliveries": deliveries})
