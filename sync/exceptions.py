"""Exceptions du domaine synchronisation."""

from utils.exceptions import OTPException, OTPRuntimeError, OTPValueError


class OTPSyncException(OTPException):
    """Racine des exceptions du domaine synchronisation."""


class SyncLogValuesParseError(OTPSyncException):
    """Valeurs de fin de sync présentes dans la sortie mais illisibles."""


class DocumentSyncBusyError(OTPSyncException):
    """Une synchronisation tourne déjà sur ce document Grist."""

    def __init__(self) -> None:
        super().__init__(
            "Une synchronisation est déjà en cours sur ce document Grist. "
            "Réessayez quand elle sera terminée."
        )


class TooManySyncsError(OTPSyncException):
    """Plafond de synchronisations manuelles simultanées atteint."""

    def __init__(self) -> None:
        super().__init__(
            "Trop de synchronisations en cours. Réessayez dans quelques minutes."
        )


class SyncTaskError(OTPSyncException, OTPRuntimeError):
    """Échec d'une tâche de niveau démarche (lecture ou écriture Grist)."""


class SyncEnvConfigError(OTPSyncException, OTPValueError):
    """Clés manquantes dans la configuration transmise au sous-processus."""
