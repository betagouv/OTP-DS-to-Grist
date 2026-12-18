import json
import os
from datetime import datetime, timezone

from utils.exceptions import OTPException
from utils.timing import get_timings

PROGRESS_START = 2

# Nombre maximal d'erreurs d'une synchro reproduites (logs serveur, sync_logs)
MAX_SYNC_ERRORS = 20

# Préfixes des lignes techniques du contrat de sortie du sous-processus de synchro
# (parsées ligne à ligne par le processus parent)
SYNC_LOG_VALUES_PREFIX = "SYNC_LOG_VALUES: "
SYNC_ERRORS_PREFIX = "SYNC_ERRORS: "

# Configuration du niveau de log
LOG_LEVEL = int(os.getenv("LOG_LEVEL", "1"))


class LogProgress:
    def __init__(
        self,
        ceiling=5,
        increment=0.1,
        start=PROGRESS_START,
    ):
        self.ceiling = ceiling
        self.increment = increment
        self._value = start
        self.start = start

    def log(
        self,
        phase_name,
        *,
        reset=False,
    ):
        if reset:
            self._value = self.start
        self._value = min(self._value + self.increment, self.ceiling)
        print(f"Progression: {self._value} - {phase_name}...", flush=True)

    def reset(self):
        self._value = self.start


def log(message, level=1):
    """Fonction de log conditionnelle selon le niveau défini"""
    if level <= LOG_LEVEL:
        print(message)


def log_verbose(message):
    """Log uniquement en mode verbose"""
    log(message, 2)


def log_error(message):
    """Log d'erreur (toujours affiché)"""
    print(f"ERREUR: {message}")


def full_message_of(error: BaseException) -> str:
    """Message complet d'une erreur pour les logs serveur.

    Une exception du projet y ajoute son détail brut (`detail`) ; toute autre
    exception est rendue telle quelle.
    """
    if isinstance(error, OTPException):
        return error.full_message()

    return str(error)


def timestamped_error(message: str) -> dict[str, str]:
    """Erreur horodatée à l'instant présent (UTC, à la milliseconde)."""
    now = datetime.now(timezone.utc)
    timestamp = now.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return {"timestamp": timestamp, "message": message}


def log_next_sync_date(
    duration_seconds: float,
    modified_dossiers_since: str | None,
    deleted_dossiers_since: str | None,
) -> None:
    """Transmet au processus parent, sur la sortie standard, les valeurs de fin de
    sync qu'il enregistre dans sync_logs : durée, et dates depuis lesquelles
    la synchronisation suivante demandera à DN les dossiers modifiés et
    supprimés.

    Ces valeurs alimentent sync_logs ; la ligne technique n'est pas destinée
    à l'utilisateur.
    """
    log(
        SYNC_LOG_VALUES_PREFIX
        + json.dumps(
            {
                "duration_seconds": duration_seconds,
                "modified_dossiers_since": modified_dossiers_since,
                "deleted_dossiers_since": deleted_dossiers_since,
            },
            sort_keys=True,
        ),
        0,
    )


def log_sync_error(
    dossier_errors: dict[str, dict[str, str]], general_errors: list[dict[str, str]]
) -> None:
    """Émet les erreurs de fin de sync, s'il y en a : première erreur de chaque
    dossier en échec (au plus MAX_SYNC_ERRORS, dans l'ordre des échecs, avec
    leur nombre total) et erreurs générales, sans lien avec un dossier.

    Ligne technique, non destinée à l'utilisateur.
    """
    first_dossier_errors = list(dossier_errors.items())[:MAX_SYNC_ERRORS]
    log(
        SYNC_ERRORS_PREFIX
        + json.dumps(
            {
                "dossiers": [
                    {"dossier": number, **error}
                    for number, error in first_dossier_errors
                ],
                "dossiers_total": len(dossier_errors),
                "general": general_errors,
            },
            ensure_ascii=False,
        ),
        0,
    )


def log_api_timings() -> None:
    """Résumé des requêtes API timées (verbose) : total et durée cumulée."""
    timings = get_timings()
    if not timings:
        return

    total_duration = sum(t["duration"] for t in timings)
    log_verbose(f"[API] Total: {len(timings)} requêtes en {total_duration:.2f}s")


def log_error_report(
    header: str, errors: list[dict[str, str]], limit: int = MAX_SYNC_ERRORS
) -> None:
    """En-tête puis erreurs horodatées d'une synchro, tronquées au-delà de `limit`."""
    log_error(header)
    for error in errors[:limit]:
        log_error(f"  {error['timestamp']} {error['message']}")
    if len(errors) > limit:
        log_error(f"  … (+{len(errors) - limit})")


log_progress = LogProgress(ceiling=98)
