"""
Vérification des notifications webhook de Démarche Numérique.

DN suit la spécification Standard Webhooks : chaque notification porte les
en-têtes `webhook-id`, `webhook-timestamp` et `webhook-signature`. La signature
vaut `v1,` suivi du HMAC-SHA256, encodé en base64, de
`{webhook-id}.{webhook-timestamp}.{corps brut}`. La clé est le secret
`whsec_...` du webhook, décodé depuis le base64.

Pendant un renouvellement du secret, DN signe avec l'ancien et le nouveau :
l'en-tête porte alors plusieurs signatures séparées par une espace, et une
seule doit correspondre.
"""

import base64
import binascii
import hashlib
import hmac
import time

from dn.exceptions import WebhookSecretInvalidError

SECRET_PREFIX = "whsec_"
SIGNATURE_VERSION = "v1"
# Écart maximal accepté entre l'horodatage signé et l'heure de réception,
# contre le rejeu d'une notification interceptée (valeur de la spécification)
TIMESTAMP_TOLERANCE_SECONDS = 5 * 60


def sign(secret: str, delivery_id: str, timestamp: str, body: bytes) -> str:
    """Calcule la signature `v1,...` d'une notification."""
    content = f"{delivery_id}.{timestamp}.".encode() + body
    digest = hmac.new(_secret_key(secret), content, hashlib.sha256).digest()
    return f"{SIGNATURE_VERSION}," + base64.b64encode(digest).decode()


def matching_secret(
    secrets: dict[str, str],
    delivery_id: str,
    timestamp: str,
    body: bytes,
    signature_header: str | None,
) -> str | None:
    """
    Renvoie le nom du premier secret qui valide la notification, sinon None.

    `secrets` associe un nom à chaque secret accepté, par exemple l'actuel et
    le précédent pendant un renouvellement. Les secrets vides sont ignorés.
    La comparaison se fait en temps constant.
    """
    candidates = [s for s in (signature_header or "").split(" ") if s]
    for name, secret in secrets.items():
        if not secret:
            continue
        expected = sign(secret, delivery_id, timestamp, body)
        if any(hmac.compare_digest(expected, c) for c in candidates):
            return name
    return None


def is_recent(
    timestamp: str | None,
    now: float | None = None,
    tolerance: int = TIMESTAMP_TOLERANCE_SECONDS,
) -> bool:
    """Indique si l'horodatage signé est assez proche de l'heure courante."""
    try:
        sent_at = int(timestamp or "")
    except ValueError:
        return False
    current = time.time() if now is None else now
    return abs(current - sent_at) <= tolerance


# --- Helpers privés (module) ---


def _secret_key(secret: str) -> bytes:
    """Décode la clé HMAC d'un secret `whsec_...`."""
    encoded = secret.removeprefix(SECRET_PREFIX)
    try:
        return base64.b64decode(encoded, validate=True)
    except binascii.Error as e:
        raise WebhookSecretInvalidError(
            "Secret de webhook DN illisible : base64 invalide"
        ) from e
