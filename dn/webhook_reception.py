"""
Contrôle d'une notification webhook reçue de DN, avant de l'accepter.

Une notification n'est acceptée que si elle porte les trois en-têtes Standard
Webhooks, un horodatage récent (contre le rejeu) et une signature valide avec
le secret du webhook, ou l'ancien pendant un renouvellement.
"""

from collections.abc import Mapping

from dn.webhook_signature import is_recent, matching_secret

# Taille maximale du corps accepté : un lot de DN compte au plus 100
# évènements de quelques centaines d'octets
MAX_BODY_BYTES = 256 * 1024

REQUIRED_HEADERS = ("webhook-id", "webhook-timestamp", "webhook-signature")


def refusal_reason(
    headers: Mapping[str, str],
    body: bytes,
    secrets: dict[str, str],
    now: float | None = None,
) -> str | None:
    """Raison du refus de la notification, ou None si elle vient bien de DN."""
    missing = [name for name in REQUIRED_HEADERS if not headers.get(name)]
    if missing:
        return f"en-têtes absents : {', '.join(missing)}"

    timestamp = headers["webhook-timestamp"]
    if not is_recent(timestamp, now=now):
        return "horodatage hors délai"

    secret_name = matching_secret(
        secrets, headers["webhook-id"], timestamp, body, headers["webhook-signature"]
    )
    if secret_name is None:
        return "signature invalide"

    return None


def forced_status(raw: str) -> int | None:
    """
    Code d'erreur imposé à la réception pour tester les renvois de DN
    (variable DN_WEBHOOK_FORCED_STATUS), ou None s'il est vide ou n'est pas
    un code 4xx ou 5xx.
    """
    try:
        status = int(raw)
    except ValueError:
        return None

    return status if 400 <= status <= 599 else None
