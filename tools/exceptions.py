"""Exceptions des outils d'exploitation (dossier `tools/`)."""

from utils.exceptions import OTPException


class OTPToolsException(OTPException):
    """Racine des exceptions des outils d'exploitation."""


class ScalingoError(OTPToolsException):
    """Instance mal configurée ou commande Scalingo en échec."""
