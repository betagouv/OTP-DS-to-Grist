from unittest.mock import MagicMock

import pytest

from tests.python.db import runner
from tests.python.db.runner import build_test_database_url


class TestBuildTestDatabaseUrl:
    """Dérivation de l'URL de test depuis l'URL du service `db` (sans base réelle)"""

    def test_appends_test_suffix_to_database_name(self):
        url = build_test_database_url("postgresql://user:secret@db:5432/otp_ds")

        assert url == "postgresql://user:secret@db:5432/otp_ds_test"

    def test_keeps_url_already_targeting_test_database(self):
        url = build_test_database_url("postgresql://user@localhost:5433/otp_ds_test")

        assert url == "postgresql://user@localhost:5433/otp_ds_test"

    def test_raises_when_url_has_no_database_name(self):
        with pytest.raises(ValueError):
            build_test_database_url("postgresql://user@localhost:5433")


class TestMainExitCode:
    """`main()` doit terminer le processus avec le code de retour de pytest.

    Une tâche poe de type `script` ignore la valeur de retour de l'appelable :
    sans `sys.exit`, un simple `return` du code d'échec laisserait `poe test-db`
    (et donc la CI) en succès même quand des tests échouent.
    """

    @pytest.mark.parametrize("exit_code", [0, 1, 5])
    def test_system_exit_carries_pytest_exit_code(self, monkeypatch, exit_code):
        monkeypatch.setattr(runner, "load_dotenv", lambda: None)
        pytest_main = MagicMock(return_value=exit_code)
        monkeypatch.setattr(runner.pytest, "main", pytest_main)
        monkeypatch.setenv(
            runner.DOCKER_DATABASE_URL_ENV, "postgresql://user:secret@db:5432/otp_ds"
        )
        # Posée d'avance pour que monkeypatch restaure sa valeur d'avant-test
        # même si main() la réécrit via os.environ
        monkeypatch.setenv(
            runner.TEST_DATABASE_URL_ENV, "postgresql://user:secret@db:5432/otp_ds_test"
        )

        with pytest.raises(SystemExit) as excinfo:
            runner.main()

        assert excinfo.value.code == exit_code
        pytest_main.assert_called_once_with([runner.TESTS_DIR])
