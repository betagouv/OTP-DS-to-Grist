"""Exceptions du domaine synchronisation."""

from utils.exceptions import OTPException, OTPRuntimeError, OTPValueError


class OTPSyncException(OTPException):
    """Racine des exceptions du domaine synchronisation."""


class SyncLogValuesParseError(OTPSyncException):
    """Valeurs de fin de sync présentes dans la sortie mais illisibles."""


class SyncSeriesAlreadyRunningError(OTPSyncException):
    """Une série de synchronisations est déjà en cours pour cet utilisateur et ce document."""


class SyncTaskError(OTPSyncException, OTPRuntimeError):
    """Échec d'une tâche de niveau démarche (lecture ou écriture Grist)."""


class SyncEnvConfigError(OTPSyncException, OTPValueError):
    """Clés manquantes dans la configuration transmise au sous-processus."""
