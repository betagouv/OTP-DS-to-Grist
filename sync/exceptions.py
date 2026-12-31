"""Exceptions du domaine synchronisation."""

from utils.exceptions import OTPException, OTPRuntimeError, OTPValueError


class OTPSyncException(OTPException):
    """Racine des exceptions du domaine synchronisation."""


class SyncLogValuesParseError(OTPSyncException):
    """Valeurs de fin de sync présentes dans la sortie mais illisibles."""


class DocumentSyncBusyError(OTPSyncException):
    """Une synchronisation tourne déjà sur ce document Grist."""

    MESSAGE = (
        "Une synchronisation est déjà en cours sur ce document Grist. "
        "Réessayez quand elle sera terminée."
    )

    def __init__(self) -> None:
        super().__init__(self.MESSAGE)


class TooManySyncsError(OTPSyncException):
    """Plafond de synchronisations manuelles simultanées atteint."""

    MESSAGE = "Trop de synchronisations en cours. Réessayez dans quelques minutes."

    def __init__(self) -> None:
        super().__init__(self.MESSAGE)


class SyncDurationExceededError(OTPSyncException, OTPRuntimeError):
    """Synchronisation interrompue : durée maximale dépassée."""

    def __init__(self, max_minutes: int) -> None:
        hours, minutes = divmod(max_minutes, 60)
        if not hours:
            duration = f"{minutes} min"
        elif not minutes:
            duration = f"{hours} h"
        else:
            duration = f"{hours} h {minutes:02d}"

        super().__init__(
            f"Synchronisation interrompue : durée maximale de {duration} dépassée. "
            "Relancez-la ; si le problème persiste, contactez l'équipe OTP."
        )


class SyncTaskError(OTPSyncException, OTPRuntimeError):
    """Échec d'une tâche de niveau démarche (lecture ou écriture Grist)."""


class SyncEnvConfigError(OTPSyncException, OTPValueError):
    """Clés manquantes dans la configuration transmise au sous-processus."""
