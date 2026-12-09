"""Collecte des erreurs d'une synchronisation et émission du bilan d'erreurs.

Le sous-processus de synchro (`grist_processor_working_all.py`) collecte ici les
échecs de dossiers et les erreurs générales, puis émet en fin de run la ligne
`SYNC_ERRORS` (contrat de ligne parsé par `sync/output_parser.py`).
"""

from typing import Any

from grist.client import UpsertResult, extract_dossier_numbers
from utils.log import log_error, log_sync_error, timestamped_error


class SyncErrorCollector:
    """Erreurs d'une synchro : première erreur de chaque dossier en échec
    (dans l'ordre des échecs) et erreurs sans lien avec un dossier."""

    def __init__(self) -> None:
        self.failed_dossiers: dict[str, dict[str, str]] = {}
        self.general_errors: list[dict[str, str]] = []

    def fail_dossier(self, number: Any, message: str) -> None:
        """Marque un dossier en échec ; seule sa première erreur est retenue."""
        self.failed_dossiers.setdefault(str(number), timestamped_error(message))

    def fail_upsert(
        self, upsert: UpsertResult, table_id: str, records: list[dict[str, Any]]
    ) -> None:
        """Marque en échec les dossiers refusés par une écriture par lot, avec
        leur erreur source ; tous ceux du lot si rien n'a été écrit."""
        if upsert.ok:
            return

        if upsert.failed_dossiers:
            for number, message in upsert.failed_dossiers.items():
                self.fail_dossier(number, message)
            return

        for number in extract_dossier_numbers(records):
            self.fail_dossier(number, f"Aucun enregistrement écrit dans {table_id}")

    def report_error(self, message: str) -> None:
        """Logue une erreur sans lien avec un dossier et la retient."""
        log_error(message)
        self.add_general_error(message)

    def add_general_error(self, message: str) -> None:
        """Retient une erreur générale sans la loguer (déjà loguée ailleurs)."""
        self.general_errors.append(timestamped_error(message))

    def emit(self) -> None:
        """Émet la ligne SYNC_ERRORS, seulement si des erreurs ont été collectées."""
        if self.failed_dossiers or self.general_errors:
            log_sync_error(self.failed_dossiers, self.general_errors)
