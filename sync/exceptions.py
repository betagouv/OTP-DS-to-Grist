"""Exceptions du domaine synchronisation."""

from utils.exceptions import OTPException


class OTPSyncException(OTPException):
    """Racine des exceptions du domaine synchronisation."""


class SyncLogValuesParseError(OTPSyncException):
    """Valeurs de fin de sync présentes dans la sortie mais illisibles."""


class SyncSeriesAlreadyRunningError(OTPSyncException):
    """Une série de synchronisations est déjà en cours pour cet utilisateur et ce document."""
