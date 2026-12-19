"""Exceptions du domaine Démarches numériques (DN).

Toute exception de ce domaine hérite d'`OTPDNException` ; les erreurs reçues
du service DN héritent aussi d'`OTPExternalAPIError`.
"""

from utils.exceptions import OTPException, OTPExternalAPIError, OTPValueError


class OTPDNException(OTPException):
    """Racine des exceptions du domaine DN."""


class DemarcheAccessError(OTPDNException, OTPExternalAPIError):
    """Le jeton DN ne permet pas de lire la démarche."""


class DemarcheNoAccessError(DemarcheAccessError):
    """DN refuse l'accès : jeton invalide ou expiré, démarche introuvable."""


class DnUnavailableError(DemarcheAccessError):
    """DN sans réponse exploitable : délai dépassé, connexion impossible, 5xx, 429."""


class DnGraphQLError(OTPDNException, OTPExternalAPIError):
    """Réponse de DN porteuse d'erreurs GraphQL."""

    def __init__(self, messages: list[str]):
        self.messages = messages
        super().__init__(
            "Démarches numériques a renvoyé une erreur",
            detail="; ".join(messages),
        )


class DnTokenNotConfiguredError(OTPDNException, OTPValueError):
    """Le token d'API DN n'est pas configuré."""


class WebhookSecretInvalidError(OTPDNException, OTPValueError):
    """Le secret de webhook DN configuré n'est pas un secret `whsec_...` lisible."""
