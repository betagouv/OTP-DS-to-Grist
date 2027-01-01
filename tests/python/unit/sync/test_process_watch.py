"""Tests de la surveillance du sous-process de synchro (`sync/process_watch.py`),
avec de vrais sous-process."""

import subprocess
import sys
import textwrap
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from sync.process_watch import ProcessWatch, parse_max_duration
from utils.exceptions import OTPValueError

_TIMEOUT = 20

_SLEEP = "import time; print('debut', flush=True); time.sleep(60)"

# Ignore SIGTERM : seul SIGKILL l'arrête
_SLEEP_IGNORING_SIGTERM = (
    "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
    "print('debut', flush=True); time.sleep(60)"
)


@pytest.fixture
def start():
    """Lance un script Python ; tue à la fin du test ceux qui tournent encore."""
    processes = []

    def _start(script):
        process = subprocess.Popen(
            [sys.executable, "-c", script],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        processes.append(process)
        return process

    yield _start

    for process in processes:
        process.kill()
        process.wait()
        process.stdout.close()
        process.stderr.close()


class TestProcessWatch:
    def test_script_normal(self, start):
        process = start("import sys; print('ok'); print('oups', file=sys.stderr)")

        with ProcessWatch(process, max_minutes=1) as watch:
            assert process.stdout.read() == "ok\n"
            assert watch.wait() == "oups\n"

        assert process.returncode == 0
        assert watch.timed_out is False

    def test_stderr_volumineux_lu_en_entier(self, start):
        process = start(
            "import sys; sys.stderr.write('x' * 300_000); print('fin', flush=True)"
        )

        with ProcessWatch(process, max_minutes=_TIMEOUT / 60) as watch:
            assert process.stdout.read() == "fin\n"
            assert len(watch.wait()) == 300_000

        assert watch.timed_out is False

    @pytest.mark.parametrize("script", [_SLEEP, _SLEEP_IGNORING_SIGTERM])
    @patch("sync.process_watch.STOP_GRACE_SECONDS", 0.5)
    def test_arrete_au_dela_de_la_duree_maximale(self, start, script):
        process = start(script)
        started = time.monotonic()

        with ProcessWatch(process, max_minutes=1 / 60) as watch:
            process.stdout.read()
            watch.wait()

        assert time.monotonic() - started < _TIMEOUT
        assert watch.timed_out is True
        assert process.returncode != 0

    def test_arrete_si_le_suivi_leve_une_exception(self, start):
        """Pas de sous-process orphelin qui écrirait encore dans Grist"""
        process = start(_SLEEP)

        with pytest.raises(RuntimeError):
            with ProcessWatch(process, max_minutes=1) as watch:
                process.stdout.readline()
                raise RuntimeError("boom")

        assert process.poll() is not None
        assert watch.timed_out is False

    def test_sous_gevent_comme_en_production(self):
        """Le worker gunicorn remplace threads et sous-process par ceux de gevent"""
        script = textwrap.dedent(
            """
            from gevent import monkey
            monkey.patch_all()
            import subprocess, sys
            from sync.process_watch import ProcessWatch

            def run(code, seconds):
                process = subprocess.Popen(
                    [sys.executable, "-c", code],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                )
                with ProcessWatch(process, seconds / 60) as watch:
                    for _ in iter(process.stdout.readline, ""):
                        pass
                    size = len(watch.wait())
                print(size, watch.timed_out, process.returncode == 0)

            run("import sys; sys.stderr.write('x' * 300_000)", 15)
            run("import time; print('a', flush=True); time.sleep(60)", 1)
            """
        )

        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=Path(__file__).resolve().parents[4],
            capture_output=True,
            text=True,
            timeout=_TIMEOUT * 2,
        )

        assert result.stdout.splitlines() == ["300000 False True", "0 True False"], (
            result.stderr
        )


class TestParseMaxDuration:
    def test_entier_positif(self):
        assert parse_max_duration("120") == 120

    @pytest.mark.parametrize("value", ["0", "-5", "deux", "", "1.5"])
    def test_valeur_invalide(self, value):
        with pytest.raises(OTPValueError, match="SYNC_MAX_DURATION_MINUTES"):
            parse_max_duration(value)
