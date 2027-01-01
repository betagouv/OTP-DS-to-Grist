"""Exceptions du domaine Grist.

Toute exception de ce domaine hérite d'`OTPGristException` ; les erreurs reçues
du service Grist héritent aussi d'`OTPExternalAPIError`, et les règles internes
de validation de l'URL de base d'`OTPValueError` (donc de `ValueError`).
"""

import json

import requests

from utils.exceptions import (
    OTPException,
    OTPExternalAPIError,
    OTPRuntimeError,
    OTPValueError,
)


class OTPGristException(OTPException):
    """Racine des exceptions du domaine Grist."""


class GristReadError(OTPGristException, OTPExternalAPIError):
    """
    Lecture d'une table Grist en échec.

    Une lecture en échec ne doit jamais être confondue avec une table vide :
    l'appelant créerait alors en doublon tout ce qui existe déjà.
    """

    def __init__(self, table_id: str, response: requests.Response) -> None:
        self.table_id: str = table_id
        self.status_code: int = response.status_code
        super().__init__(
            f"Grist n'a pas pu lire la table {table_id}",
            detail=f"{response.status_code} : {_error_detail(response)}",
        )


class GristWriteError(OTPGristException, OTPExternalAPIError):
    """Écriture dans une table Grist refusée ou non confirmée."""

    def __init__(self, table_id: str, response: requests.Response) -> None:
        self.table_id: str = table_id
        self.status_code: int = response.status_code
        super().__init__(
            f"Grist n'a pas pu écrire dans la table {table_id}",
            detail=f"{response.status_code} : {_error_detail(response)}",
        )


class GristKeyAccessError(OTPGristException, OTPExternalAPIError):
    """La clé API Grist ne permet pas de synchroniser le document."""


class GristKeyNoAccessError(GristKeyAccessError):
    """La clé API ne voit pas le document (401, 403 ou 404)."""

    def __init__(self, status_code: int | None = None, response_text: str = "") -> None:
        self.status_code = status_code
        self.response_text = response_text
        super().__init__(
            "Clé API sans accès au document Grist",
            # Détail de l'erreur renvoyée par Grist (champ `error` du corps JSON)
            detail=_error_detail_from_text(response_text),
        )


class GristKeyInsufficientAccessError(GristKeyAccessError):
    """La clé API voit le document sans en être propriétaire."""

    def __init__(self, access_level: str | None) -> None:
        super().__init__("Accès propriétaire requis sur le document Grist")
        self.access_level = access_level


class GristUnavailableError(GristKeyAccessError):
    """Grist n'a pas donné de réponse exploitable : l'accès n'est pas vérifié."""

    def __init__(self) -> None:
        super().__init__("Grist indisponible")


class ServiceAccountsNotEnabledError(OTPGristException, OTPExternalAPIError):
    """L'instance Grist cible n'a pas activé les comptes de service."""


class GristBaseUrlNotAllowedError(OTPGristException, OTPValueError):
    """L'URL de base Grist ne désigne pas une instance autorisée."""


class GristBaseUrlImmutableError(OTPGristException, OTPValueError):
    """Tentative de modification de l'URL de base d'une configuration."""


class GristBaseUrlWhitelistError(OTPGristException, OTPValueError):
    """Entrée invalide dans la liste blanche des URL de base Grist."""


class GristDocumentIdMissingError(OTPGristException, OTPValueError):
    """Appel d'une méthode du client sans identifiant de document."""

    def __init__(
        self, message: str = "Identifiant du document Grist manquant", detail: str | None = None
    ) -> None:
        super().__init__(message, detail=detail)


class GristInvalidColumnError(OTPGristException, OTPValueError):
    """Définition de colonne Grist sans id ou sans type."""

    def __init__(
        self, message: str = "Définition de colonne Grist invalide", detail: str | None = None
    ) -> None:
        super().__init__(message, detail=detail)


class GristPageNotFoundError(OTPGristException, OTPRuntimeError):
    """Page ou section attendue après création de table, absente du document."""


class GristApplyRefusedError(OTPGristException, OTPExternalAPIError):
    """Grist a refusé un /apply (écriture d'actions utilisateur)."""


# --- Helpers privés (module) ---


def _error_detail(response: requests.Response) -> str:
    """Message d'erreur renvoyé par Grist (champ `error`), sinon début du corps."""
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict) and body.get("error"):
        return str(body["error"])

    return str(response.text)[:200]


def _error_detail_from_text(text: str) -> str:
    """Champ `error` d'un corps JSON d'erreur Grist, sinon début du corps."""
    try:
        body = json.loads(text)
    except (TypeError, ValueError):
        body = None
    if isinstance(body, dict) and body.get("error"):
        return str(body["error"])

    return text[:200]
