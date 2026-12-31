"""
Surveillance du sous-process de synchronisation.

Deux protections, pour qu'une synchro finisse toujours par rendre la main (elle
garde sinon son document réservé, voir `sync/guard.py`) :
- la sortie d'erreur est lue en continu : lue seulement à la fin, un script qui
  y écrit beaucoup remplit le tube et attend, sans fin, qu'on le vide ;
- le sous-process est arrêté au bout d'une durée maximale.
"""

import os
import subprocess
import threading
from types import TracebackType

from utils.exceptions import OTPValueError

# Délai laissé au sous-process pour s'arrêter de lui-même (SIGTERM) avant
# d'être tué (SIGKILL)
STOP_GRACE_SECONDS = 10


def parse_max_duration(value: str) -> int:
    """
    Durée maximale d'une synchro en minutes, lue depuis
    SYNC_MAX_DURATION_MINUTES ; lève OTPValueError si ce n'est pas un entier
    strictement positif.
    """
    try:
        minutes = int(value)
    except ValueError:
        minutes = 0

    if minutes < 1:
        raise OTPValueError(
            f"SYNC_MAX_DURATION_MINUTES invalide : {value!r} "
            "(attendu : nombre entier de minutes, au moins 1)"
        )

    return minutes


# Doit rester très supérieure à la plus longue synchro observée : une démarche
# plus longue serait interrompue à chaque passage, sans jamais aboutir
SYNC_MAX_DURATION_MINUTES = parse_max_duration(
    os.getenv("SYNC_MAX_DURATION_MINUTES", "120")
)


class ProcessWatch:
    """
    Surveille un sous-process pendant la durée du bloc `with`.

    À la sortie du bloc, le sous-process ne tourne plus : si le bloc est
    interrompu par une exception, il est arrêté au lieu de continuer à écrire
    dans Grist sans surveillance.
    """

    def __init__(self, process: subprocess.Popen, max_minutes: float) -> None:
        self.timed_out = False
        self._process = process
        self._stderr = ""
        self._stderr_reader = threading.Thread(target=self._read_stderr, daemon=True)
        self._timer = threading.Timer(max_minutes * 60, self._stop_overdue)
        self._timer.daemon = True

    def __enter__(self) -> "ProcessWatch":
        self._stderr_reader.start()
        self._timer.start()

        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._timer.cancel()
        if exc_type is not None:
            self._stop()

    def wait(self) -> str:
        """Attend la fin du sous-process ; renvoie toute sa sortie d'erreur."""
        self._stderr_reader.join()
        self._process.wait()

        return self._stderr

    # --- Méthodes privées ---

    def _read_stderr(self) -> None:
        self._stderr = self._process.stderr.read()

    def _stop_overdue(self) -> None:
        """Durée maximale atteinte : arrête le sous-process s'il tourne encore."""
        if self._process.poll() is None:
            self.timed_out = True
            self._stop()

    def _stop(self) -> None:
        if self._process.poll() is not None:
            return

        self._process.terminate()
        try:
            self._process.wait(timeout=STOP_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
