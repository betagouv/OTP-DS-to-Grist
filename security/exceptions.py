"""Exceptions du domaine sécurité (jetons widget, blocage IP)."""

from utils.exceptions import OTPException


class OTPSecurityException(OTPException):
    """Racine des exceptions du domaine sécurité."""


class WidgetTokenError(OTPSecurityException):
    """Erreur de base liée au jeton widget."""


class WidgetTokenInvalidError(WidgetTokenError):
    """Jeton absent, illisible, refusé par Grist, expiré ou d'un autre document."""


class WidgetTokenUnavailableError(WidgetTokenError):
    """Grist n'a pas pu vérifier le jeton (réseau, timeout, erreur serveur)."""
