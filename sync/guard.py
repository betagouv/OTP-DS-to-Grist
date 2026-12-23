"""
Garde des synchronisations : limite les synchros qui tournent en même temps.

Deux règles, communes à tous les chemins (manuelle, « Tout synchroniser »,
automatique) :
- une seule synchronisation à la fois par document Grist, toutes démarches
  confondues : Grist plafonne les requêtes concurrentes par document, et deux
  runs simultanés sur les mêmes tables créeraient des doublons (chacun classe
  en création un dossier absent de son cache) ;
- un plafond global de synchros lancées à la main en même temps, pour qu'une
  rafale de clics ne sature pas l'instance (issue #665). Une série « Tout
  synchroniser » compte pour une place : ses démarches passent une par une.

Les synchros manuelles sont refusées tout de suite si la place est prise ; la
synchro automatique, elle, attend que le document se libère (borné).

État en mémoire : valable pour un seul process (gunicorn -w 1, un conteneur).
Avec plusieurs conteneurs, il faudrait un verrou partagé (ex. advisory lock
PostgreSQL).
"""

import os
import threading
import time

from sync.exceptions import DocumentSyncBusyError, TooManySyncsError


def _read_max_manual_syncs(value: str) -> int:
    """Plafond lu depuis l'environnement : entier strictement positif."""
    max_syncs = int(value)
    if max_syncs < 1:
        raise ValueError(
            f"MAX_CONCURRENT_MANUAL_SYNCS invalide : {value!r} (attendu : entier >= 1)"
        )
    return max_syncs


MAX_CONCURRENT_MANUAL_SYNCS = _read_max_manual_syncs(
    os.getenv("MAX_CONCURRENT_MANUAL_SYNCS", "3")
)


class SyncGuard:
    """Verrou par document Grist et plafond global des synchros manuelles."""

    def __init__(self, max_manual_syncs: int = MAX_CONCURRENT_MANUAL_SYNCS) -> None:
        self._max_manual_syncs = max_manual_syncs
        self._condition = threading.Condition()
        # Document occupé -> True si la synchro qui l'occupe est manuelle
        self._busy_docs: dict[str, bool] = {}
        self._closed = False

    def acquire_manual(self, grist_doc_id: str) -> None:
        """
        Réserve le document pour une synchro manuelle, sans attendre.
        Lève DocumentSyncBusyError si une synchro tourne déjà sur le document,
        TooManySyncsError si le plafond de synchros manuelles est atteint.
        """
        with self._condition:
            if grist_doc_id in self._busy_docs:
                raise DocumentSyncBusyError()
            if self._manual_count() >= self._max_manual_syncs:
                raise TooManySyncsError()
            self._busy_docs[grist_doc_id] = True

    def acquire_auto(self, grist_doc_id: str, timeout: float) -> bool:
        """
        Réserve le document pour une synchro automatique, en attendant au plus
        timeout secondes qu'il se libère. Hors plafond : le séquenceur n'exécute
        qu'une synchro automatique à la fois. Retourne False si le délai est
        dépassé ou si le garde est fermé (arrêt de l'application).
        """
        deadline = time.monotonic() + timeout
        with self._condition:
            while grist_doc_id in self._busy_docs and not self._closed:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._condition.wait(remaining)
            if self._closed:
                return False
            self._busy_docs[grist_doc_id] = False
            return True

    def release(self, grist_doc_id: str) -> None:
        """Libère le document et réveille une synchro automatique en attente."""
        with self._condition:
            self._busy_docs.pop(grist_doc_id, None)
            self._condition.notify_all()

    def close(self) -> None:
        """Arrêt de l'application : les synchros automatiques en attente abandonnent."""
        with self._condition:
            self._closed = True
            self._condition.notify_all()

    def _manual_count(self) -> int:
        """Nombre de synchros manuelles en cours (appelé sous verrou)."""
        return sum(1 for manual in self._busy_docs.values() if manual)
