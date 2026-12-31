"""
Tests unitaires pour la classe SyncManager

Ces tests couvrent l'ensemble des fonctionnalités de la classe :
- Gestion des tâches asynchrones
- Configuration des variables d'environnement
- Exécution des scripts de synchronisation
- Callbacks de notification et progression
- Gestion des erreurs
"""

import json
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from io import StringIO
from unittest.mock import patch, MagicMock

import pytest

import sync.sync_manager as sync_manager_module
from database.models import SyncLog
from dn.exceptions import DemarcheNoAccessError, DnUnavailableError
from grist.exceptions import (
    GristKeyInsufficientAccessError,
    GristKeyNoAccessError,
    GristUnavailableError,
)
from sync.filters import build_filters_cache_key
from utils.constants import EXIT_CODE_EXTERNAL_API_ERROR
from utils.log import SYNC_ERRORS_PREFIX
from sync.exceptions import (
    DocumentSyncBusyError,
    SyncDurationExceededError,
    TooManySyncsError,
)
from sync.guard import SyncGuard
from sync.process_watch import SYNC_MAX_DURATION_MINUTES, ProcessWatch
from sync.sync_manager import (
    SyncManager,
    missing_sync_fields,
)


def create_mock_process(stdout_text, stderr_text="", returncode=0):
    """Crée un mock de processus avec comportement de pipe"""
    lines = list(stdout_text.split("\n"))

    class StdoutMock:
        def readline(self):
            if not lines:
                return ""
            return lines.pop(0) + "\n"

    mock_process = MagicMock()
    mock_process.returncode = returncode
    mock_process.stdout = StdoutMock()
    mock_process.stderr = StringIO(stderr_text)
    mock_process.wait = MagicMock(return_value=returncode)
    return mock_process


def _ignore_progress(_progress: float, _message: str) -> None:
    """Callback de progression sans effet, pour les tests qui ne l'observent pas."""


def _short_watch(seconds):
    """ProcessWatch à la limite raccourcie, quelle que soit celle configurée"""
    return lambda process, _max_minutes: ProcessWatch(process, seconds / 60)


class TestSyncManager:
    """Tests unitaires pour la classe SyncManager"""

    def setup_method(self):
        """Initialisation avant chaque test"""
        self.mock_callback = MagicMock()
        self.manager = SyncManager(notify_callback=self.mock_callback)
        # Par défaut, la clé Grist est propriétaire : le contrôle d'accès
        # préalable ne doit pas déclencher de vrai appel réseau.
        self._access_patcher = patch(
            "sync.sync_manager.require_owner_access", return_value={"access": "owners"}
        )
        self.grist_access_mock = self._access_patcher.start()
        # Idem pour le jeton DN, qui a accès à la démarche
        self._demarche_access_patcher = patch(
            "sync.sync_manager.require_demarche_access"
        )
        self.demarche_access_mock = self._demarche_access_patcher.start()

    def teardown_method(self):
        """Nettoyage après chaque test"""
        self._access_patcher.stop()
        self._demarche_access_patcher.stop()

    def test_initialization_without_callback(self):
        """Test l'initialisation sans callback de notification"""
        manager = SyncManager()
        assert manager.tasks == {}
        assert manager.task_counter == 0
        assert manager.notify_callback is None

    def test_initialization_with_callback(self):
        """Test l'initialisation avec callback de notification"""
        assert self.manager.tasks == {}
        assert self.manager.task_counter == 0
        assert self.manager.notify_callback == self.mock_callback

    def test_notify_with_callback(self):
        """Test la méthode notify avec callback configuré"""
        event_type = "test_event"
        data = {"key": "value"}

        self.manager.notify(event_type, data)

        self.mock_callback.assert_called_once_with(event_type, data)

    def test_notify_without_callback(self):
        """Test la méthode notify sans callback configuré"""
        manager = SyncManager()

        # Ne doit pas lever d'exception
        manager.notify("test_event", {"key": "value"})

    def test_start_task_creates_unique_id(self):
        """Test que start_task crée un ID unique"""
        task_func = MagicMock(return_value="result")

        task_id1 = self.manager.start_task(task_func)
        task_id2 = self.manager.start_task(task_func)

        assert task_id1 != task_id2
        assert task_id1.startswith("task_")
        assert task_id2.startswith("task_")
        assert self.manager.task_counter == 2

    @patch("threading.Thread")
    def test_start_task_initializes_task_state(self, mock_thread):
        """Test que start_task initialise correctement l'état de la tâche"""
        task_func = MagicMock(return_value="result")
        mock_thread_instance = MagicMock()
        mock_thread.return_value = mock_thread_instance

        task_id = self.manager.start_task(task_func, "arg1", kwarg1="value1")

        # Vérifier l'état initial de la tâche
        task = self.manager.tasks[task_id]
        assert task["status"] == "running"
        assert task["progress"] == 0
        assert task["message"] == "Initialisation..."
        assert "start_time" in task
        assert task["logs"] == []

        # Vérifier que le thread a été démarré
        mock_thread.assert_called_once()
        mock_thread_instance.start.assert_called_once()

    @patch("threading.Thread")
    def test_get_task_existing(self, mock_thread):
        """Test get_task avec une tâche existante"""
        task_func = MagicMock(return_value="result")
        mock_thread_instance = MagicMock()
        mock_thread.return_value = mock_thread_instance

        task_id = self.manager.start_task(task_func)

        task = self.manager.get_task(task_id)

        assert task is not None
        assert task["status"] == "running"
        assert task["progress"] == 0

    def test_get_task_nonexistent(self):
        """Test get_task avec une tâche inexistante"""
        task = self.manager.get_task("nonexistent_task")
        assert task is None

    @patch("threading.Thread")
    def test_update_progress_existing_task(self, mock_thread):
        """Test _update_progress pour une tâche existante"""
        mock_thread.return_value = MagicMock()
        task_func = MagicMock(return_value="result")
        task_id = self.manager.start_task(task_func)

        self.manager._update_progress(task_id, 50, "Test message")

        task = self.manager.tasks[task_id]
        assert task["progress"] == 50
        assert task["message"] == "Test message"

        # Vérifier que la notification a été envoyée
        self.mock_callback.assert_called_with(
            "task_update", {"task_id": task_id, "task": task}
        )

    def test_update_progress_nonexistent_task(self):
        """Test _update_progress pour une tâche inexistante"""
        # Ne doit pas lever d'exception
        self.manager._update_progress("nonexistent_task", 50, "Test message")

        # Aucune notification ne doit être envoyée
        self.mock_callback.assert_not_called()

    @patch("threading.Thread")
    def test_add_log_existing_task(self, mock_thread):
        """Test _add_log pour une tâche existante"""
        mock_thread.return_value = MagicMock()
        task_func = MagicMock(return_value="result")
        task_id = self.manager.start_task(task_func)

        self.manager._add_log(task_id, "Test log message")

        task = self.manager.tasks[task_id]
        assert len(task["logs"]) == 1
        assert task["logs"][0]["message"] == "Test log message"
        assert "timestamp" in task["logs"][0]

        # Vérifier que la notification a été envoyée
        self.mock_callback.assert_called_with(
            "task_update", {"task_id": task_id, "task": task}
        )

    def test_add_log_nonexistent_task(self):
        """Test _add_log pour une tâche inexistante"""
        # Ne doit pas lever d'exception
        self.manager._add_log("nonexistent_task", "Test log message")

        # Aucune notification ne doit être envoyée
        self.mock_callback.assert_not_called()

    @patch("threading.Thread")
    def test_emit_update(self, mock_thread):
        """Test _emit_update envoie la bonne notification"""
        mock_thread.return_value = MagicMock()
        task_func = MagicMock(return_value="result")
        task_id = self.manager.start_task(task_func)

        task = self.manager.tasks[task_id]

        self.manager._emit_update(task_id)

        self.mock_callback.assert_called_with(
            "task_update", {"task_id": task_id, "task": task}
        )

    @patch("threading.Thread")
    def test_emit_update_sends_only_new_logs(self, mock_thread):
        """Test que l'émission delta n'envoie que les logs nouveaux"""
        mock_thread.return_value = MagicMock()
        task_func = MagicMock(return_value="result")
        task_id = self.manager.start_task(task_func)

        self.manager._add_log(task_id, "ligne 1")
        self.mock_callback.reset_mock()
        self.manager._add_log(task_id, "ligne 2")

        last_call = self.mock_callback.call_args
        assert last_call.args[0] == "task_update"
        data = last_call.args[1]
        assert data["task_id"] == task_id
        emitted_logs = data["task"]["logs"]
        assert len(emitted_logs) == 1
        assert emitted_logs[0]["message"] == "ligne 2"
        assert "progress" in data["task"]

    @patch("threading.Thread")
    @patch("sync.sync_manager.MAX_LOGS_PER_TASK", 3)
    def test_add_log_caps_logs_at_max(self, mock_thread):
        """Test que les logs sont rognés à MAX_LOGS_PER_TASK"""
        mock_thread.return_value = MagicMock()
        task_func = MagicMock(return_value="result")
        task_id = self.manager.start_task(task_func)

        for i in range(5):
            self.manager._add_log(task_id, f"ligne {i}")

        task = self.manager.tasks[task_id]
        assert len(task["logs"]) == 3
        assert task["log_base"] == 2
        assert [log["message"] for log in task["logs"]] == [
            "ligne 2",
            "ligne 3",
            "ligne 4",
        ]

    @patch("threading.Thread")
    @patch("sync.sync_manager.MAX_LOGS_PER_TASK", 3)
    def test_add_log_records_absolute_index(self, mock_thread):
        """Chaque log porte sa position absolue, inchangée après rognage"""
        mock_thread.return_value = MagicMock()
        task_id = self.manager.start_task(MagicMock())

        for i in range(5):
            self.manager._add_log(task_id, f"ligne {i}")

        assert [log["index"] for log in self.manager.tasks[task_id]["logs"]] == [
            2,
            3,
            4,
        ]

    @patch("threading.Thread")
    def test_run_task_success(self, mock_thread):
        """Test _run_task avec exécution réussie"""
        mock_thread.return_value = MagicMock()

        # pyright: ignore[reportUnusedVariable]
        def mock_task_func(*_args, **_kwargs):
            return {"success": True, "message": "Task completed"}

        # Créer une tâche et l'exécuter directement
        task_id = self.manager.start_task(mock_task_func)

        # Exécuter manuellement la tâche en appelant _run_task directement
        self.manager._run_task(task_id, mock_task_func)

        # La tâche terminée est retirée de self.tasks
        assert self.manager.get_task(task_id) is None
        assert task_id not in self.manager.tasks
        assert task_id not in self.manager._broadcast_offset

        # L'état final a bien été émis avant la suppression
        last_call = self.mock_callback.call_args
        assert last_call.args[0] == "task_update"
        data = last_call.args[1]
        assert data["task_id"] == task_id
        task = data["task"]
        assert task["status"] == "completed"
        assert task["progress"] == 100
        assert "result" in task
        assert task["result"]["success"] is True

    def test_start_sync_calls_start_task(self):
        """
        Test que start_sync appelle bien start_task avec la synchro gardée,
        qui libère le document réservé à la fin
        """
        server_config = {"test": "config", "grist_doc_id": "docA"}

        with patch.object(self.manager, "start_task") as mock_start_task:
            self.manager.start_sync(server_config)

            mock_start_task.assert_called_once_with(
                self.manager._run_guarded_sync,
                "docA",
                server_config,
                auto=False,
                force_full_sync=False,
                config=server_config,
            )

    @patch("threading.Thread")
    def test_start_task_records_owner_from_config(self, mock_thread):
        """La tâche porte le propriétaire et la démarche de la config, émis avec elle"""
        mock_thread.return_value = MagicMock()
        config = {
            "grist_user_id": "user1",
            "grist_doc_id": "docA",
            "demarche_number": "123",
        }

        task_id = self.manager.start_task(MagicMock(), config=config)
        self.manager._emit_update(task_id)

        emitted = self.mock_callback.call_args.args[1]["task"]
        assert emitted["grist_user_id"] == "user1"
        assert emitted["grist_doc_id"] == "docA"
        assert emitted["demarche_number"] == "123"

    @patch("threading.Thread")
    def test_start_task_without_config_has_no_owner(self, mock_thread):
        """Sans config, la tâche n'a pas de propriétaire"""
        mock_thread.return_value = MagicMock()

        task_id = self.manager.start_task(MagicMock())

        task = self.manager.tasks[task_id]
        assert task["grist_user_id"] is None
        assert task["grist_doc_id"] is None
        assert task["demarche_number"] is None

    @patch("threading.Thread")
    def test_start_task_does_not_forward_config_to_task_function(self, mock_thread):
        """La config sert à la tâche, elle n'est pas transmise en plus à la fonction"""
        mock_thread.return_value = MagicMock()

        self.manager.start_task(MagicMock(), "arg1", config={}, kwarg1="value1")

        assert mock_thread.call_args.kwargs["kwargs"] == {"kwarg1": "value1"}

    @patch("sync.sync_manager.SessionLocal")
    @patch.dict(
        os.environ,
        {
            "DEMARCHES_API_TOKEN": "test_token",
            "DEMARCHE_NUMBER": "12345",
            "GRIST_BASE_URL": "https://test.grist.com",
            "GRIST_API_KEY": "test_key",
            "GRIST_DOC_ID": "test_doc",
            "GRIST_USER_ID": "test_user",
        },
    )
    @patch("subprocess.Popen")
    def test_run_synchronization_task_success(
        self, mock_subprocess, mock_session_local
    ):
        """Test run_synchronization_task avec succès"""
        mock_subprocess.return_value = create_mock_process("""Récupération de la démarche 12345
        Progression: 35 - Analyse de la démarche
        Nombre de dossiers trouvés: 10
        Types de colonnes détectés
        Progression: 50 - Création des tables
        Table dossiers
        Table champs
        Traitement du lot 1/5
        Progression: 95 - Finalisation
        Dossiers traités avec succès: 10
        Dossiers en échec: 0
        Total dossiers traités: 10
        """)

        # Configuration de test
        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_base_url": "https://test.grist.com",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
            "grist_user_id": "test_user",
        }

        # Callbacks de test
        progress_calls = []
        log_calls = []

        def progress_callback(progress, message):
            progress_calls.append((progress, message))

        def log_callback(message):
            log_calls.append(message)

        # Exécuter la tâche
        result = self.manager.run_synchronization_task(
            config,
            progress_callback=progress_callback,
            log_callback=log_callback,
        )

        # Vérifier le résultat
        assert result["success"] is True
        assert result["success_count"] == 10
        assert result["error_count"] == 0
        assert result["total_processed"] == 10
        assert "timestamp" in result

        # Vérifier que subprocess a été appelé
        mock_subprocess.assert_called_once()

        # Vérifier les appels de progression
        assert len(progress_calls) > 0
        assert progress_calls[-1][0] == 100  # Dernière progression à 100%

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_with_filters(
        self, mock_subprocess, mock_session_local
    ):
        """Test run_synchronization_task avec des filtres"""
        mock_subprocess.return_value = create_mock_process(
            "10 dossiers traités avec succès"
        )

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
            "filter_date_start": "2024-01-01",
            "filter_date_end": "2024-12-31",
            "filter_statuses": "en_construction,en_instruction",
            "filter_groups": "1,2,3",
        }

        log_calls = []

        def log_callback(message):
            log_calls.append(message)

        self.manager.run_synchronization_task(
            config,
            progress_callback=_ignore_progress,
            log_callback=log_callback,
        )

        # Vérifier que les filtres sont affichés dans les logs
        filter_logs = [log for log in log_calls if "Filtre" in log]
        assert len(filter_logs) > 0

        # Vérifier l'environnement passé à subprocess
        _, kwargs = mock_subprocess.call_args
        env = kwargs["env"]
        assert env.get("DATE_DEPOT_DEBUT") == "2024-01-01"
        assert env.get("DATE_DEPOT_FIN") == "2024-12-31"
        assert env.get("STATUTS_DOSSIERS") == "en_construction,en_instruction"
        assert env.get("GROUPES_INSTRUCTEURS") == "1,2,3"

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_subprocess_error(
        self, mock_subprocess, mock_session_local
    ):
        """Test run_synchronization_task avec erreur subprocess"""
        mock_subprocess.return_value = create_mock_process(
            "", "Script error occurred", returncode=1
        )

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
        }

        log_calls = []

        def log_callback(message):
            log_calls.append(message)

        result = self.manager.run_synchronization_task(
            config,
            progress_callback=_ignore_progress,
            log_callback=log_callback,
        )

        # Vérifier que l'erreur est bien gérée
        assert result["success"] is False
        assert "Erreur lors de la synchronisation" in result["message"]
        assert "Script error occurred" in result["message"]
        assert "traceback" in result

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_traceback_stderr_shows_short_message(
        self, mock_subprocess, mock_session_local
    ):
        """Un stderr de traceback Python ne déborde pas dans le message affiché"""
        stderr = (
            "Traceback (most recent call last):\n"
            '  File "/app/grist_processor_working_all.py", line 1600, in main\n'
            "    process_demarche(demarche)\n"
            '  File "/app/grist_processor_working_all.py", line 42, in run\n'
            "    raise GristReadError(detail)\n"
            "GristReadError: Grist a refusé l'écriture (403)\n"
        )
        mock_subprocess.return_value = create_mock_process("", stderr, returncode=1)

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
        }

        result = self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress
        )

        assert result["success"] is False
        assert "Traceback" not in result["message"]
        assert "GristReadError: Grist a refusé l'écriture (403)" in result["message"]
        assert len(result["message"]) < 200

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_long_error_is_truncated(
        self, mock_subprocess, mock_session_local
    ):
        """Un message d'erreur très long est tronqué pour rester affichable"""
        mock_subprocess.return_value = create_mock_process(
            "ERREUR: " + "x" * 2000, "", returncode=1
        )

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
        }

        result = self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress
        )

        assert result["success"] is False
        assert len(result["message"]) <= len("Erreur lors de la synchronisation: ") + 500
        assert result["message"].endswith("…")

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_error_code_api_error(
        self, mock_subprocess, mock_session_local
    ):
        """Test error_code=2 retourné pour erreur API externe"""
        mock_subprocess.return_value = create_mock_process(
            "", "API error: Token expiré", returncode=2
        )

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
        }

        result = self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress
        )

        assert result["error_code"] == 2

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_error_code_general_error(
        self, mock_subprocess, mock_session_local
    ):
        """Test error_code=1 retourné pour erreur générale"""
        mock_subprocess.return_value = create_mock_process(
            "", "General error", returncode=1
        )

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
        }

        result = self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress
        )

        assert result["error_code"] == 1

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_grist_read_error_message(
        self, mock_subprocess, mock_session_local
    ):
        """Lecture Grist en échec (code 3) : message affiché à l'utilisateur
        limité à l'erreur, sans trace d'appels"""
        mock_subprocess.return_value = create_mock_process(
            "Traitement de la démarche: 128651\n"
            "Préchargement des enregistrements existants (global)...\n"
            "ERREUR: Grist n'a pas pu lire la table Demarche_128651_dossiers "
            "(400 : [Sandbox] MemoryError). Synchronisation interrompue pour ne "
            "pas créer de doublons ; elle reprendra au prochain lancement.",
            returncode=3,
        )
        mock_session_local.return_value = MagicMock()

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "128651",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
        }

        result = self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress
        )

        assert result["success"] is False
        assert result["error_code"] == 3
        assert result["message"] == (
            "Erreur lors de la synchronisation: Grist n'a pas pu lire la table "
            "Demarche_128651_dossiers (400 : [Sandbox] MemoryError). "
            "Synchronisation interrompue pour ne pas créer de doublons ; "
            "elle reprendra au prochain lancement."
        )

    @patch("sync.sync_manager.ConfigManager")
    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_sync_log_session_fermee_si_le_commit_echoue(
        self, mock_subprocess, mock_session_local, mock_cm_class
    ):
        """La session d'écriture du SyncLog est fermée même si le commit échoue"""
        mock_subprocess.return_value = create_mock_process("Terminé", returncode=0)
        mock_db = MagicMock()
        mock_db.commit.side_effect = RuntimeError("base indisponible")
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
        }

        with pytest.raises(RuntimeError, match="base indisponible"):
            self.manager.run_synchronization_task(
                config, progress_callback=_ignore_progress
            )

        mock_db.close.assert_called_once()

    def test_run_synchronization_task_exception_handling(self):
        """Test run_synchronization_task avec exception générale"""
        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
        }

        log_calls = []

        def log_callback(message):
            log_calls.append(message)

        with (
            patch("sync.sync_manager.SessionLocal") as mock_session_local,
        ):
            mock_db = MagicMock()
            mock_session_local.return_value = mock_db

            with patch("subprocess.Popen", side_effect=Exception("Unexpected error")):
                result = self.manager.run_synchronization_task(
                    config,
                    progress_callback=_ignore_progress,
                    log_callback=log_callback,
                )

                assert result["success"] is False
                assert "Erreur lors de la synchronisation" in result["message"]
                assert "traceback" in result

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_progress_parsing(
        self, mock_subprocess, mock_session_local
    ):
        """Test le parsing de la progression depuis les logs"""
        mock_subprocess.return_value = create_mock_process("""Configuration Grist
        Progression: 34 - Vérification des connexions aux APIs
        Progression: 39 - Préparation du traitement
        100 dossiers traités avec succès""")

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
        }

        progress_calls = []

        def progress_callback(progress, message):
            progress_calls.append((progress, message))

        self.manager.run_synchronization_task(
            config, progress_callback=progress_callback
        )

        # Vérifier que la progression a été calculée correctement
        progress_values = [p[0] for p in progress_calls]
        matching_34 = [p for p in progress_values if 34 <= p <= 35]
        matching_39 = [p for p in progress_values if 39 <= p <= 40]
        assert matching_34, f"Progression attendue ~34, recue: {progress_values}"
        assert matching_39, f"Progression attendue ~40, recue: {progress_values}"

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_environment_variables_setup(
        self, mock_subprocess, mock_session_local
    ):
        """Test la configuration des variables d'environnement"""
        mock_subprocess.return_value = create_mock_process("Test output")

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "new_token",
            "demarche_number": "99999",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
            "grist_base_url": "https://new.grist.com",
        }

        self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress
        )

        # Vérifier l'environnement passé à subprocess
        _, kwargs = mock_subprocess.call_args
        env = kwargs["env"]
        assert env.get("DEMARCHES_API_TOKEN") == "new_token"
        assert env.get("DEMARCHE_NUMBER") == "99999"
        assert env.get("GRIST_BASE_URL") == "https://new.grist.com"

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_statistics_parsing(
        self, mock_subprocess, mock_session_local
    ):
        """Test le parsing des statistiques depuis la sortie"""
        mock_subprocess.return_value = create_mock_process("""Dossiers traités avec succès: 85
        Dossiers en échec: 15
        Total dossiers traités: 100
        """)

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
        }

        result = self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress
        )

        assert result["success_count"] == 85
        assert result["error_count"] == 15
        assert result["total_processed"] == 100
        assert result["dossier_count"] == 100
        assert result["success"] is False  # Parce qu'il y a des erreurs

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_sync_log_values_line_filtered_from_log_callback(
        self, mock_subprocess, mock_session_local
    ):
        """Les valeurs de fin de sync alimentent parse_output mais ne
        doivent pas être re-loguées à l'utilisateur via log_callback."""
        mock_subprocess.return_value = create_mock_process(
            "Dossiers traités avec succès: 10\n"
            'SYNC_LOG_VALUES: {"duration_seconds": 12.5, '
            '"modified_dossiers_since": "2024-02-01T00:00:00Z", '
            '"deleted_dossiers_since": null}\n'
        )
        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
        }
        log_calls = []

        result = self.manager.run_synchronization_task(
            config,
            progress_callback=_ignore_progress,
            log_callback=log_calls.append,
        )

        assert result["success"] is True
        assert result["duration_seconds"] == 12.5
        assert result["modified_dossiers_since"] == "2024-02-01T00:00:00Z"
        assert not any(message.startswith("SYNC_LOG_VALUES: ") for message in log_calls)

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_sync_log_values_malformee_alerte_sans_faire_echouer_la_sync(
        self, mock_subprocess, mock_session_local
    ):
        """Des valeurs de fin de sync illisibles sont signalées à
        l'utilisateur via log_callback, sans faire échouer une sync dont les
        dossiers sont synchronisés."""
        mock_subprocess.return_value = create_mock_process(
            "Dossiers traités avec succès: 10\nSYNC_LOG_VALUES: {pas-du-json\n"
        )
        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
        }
        log_calls = []

        result = self.manager.run_synchronization_task(
            config,
            progress_callback=_ignore_progress,
            log_callback=log_calls.append,
        )

        assert result["success"] is True
        assert result["duration_seconds"] is None
        assert any("SYNC_LOG_VALUES" in message for message in log_calls)

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_sync_errors_line_filtered_from_log_callback(
        self, mock_subprocess, mock_session_local
    ):
        """La ligne SYNC_ERRORS alimente les erreurs enregistrées dans
        sync_logs mais ne doit pas être re-loguée à l'utilisateur via
        log_callback (comme SYNC_LOG_VALUES)."""
        mock_subprocess.return_value = create_mock_process(
            "Dossiers traités avec succès: 10\n"
            f'{SYNC_ERRORS_PREFIX}{{"dossiers": [], "dossiers_total": 0, '
            '"general": []}\n'
        )
        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
        }
        log_calls = []

        result = self.manager.run_synchronization_task(
            config,
            progress_callback=_ignore_progress,
            log_callback=log_calls.append,
        )

        assert result["success"] is True
        assert not any(message.startswith(SYNC_ERRORS_PREFIX) for message in log_calls)
        # Les lignes ordinaires continuent d'être transmises au client
        assert any("Dossiers traités avec succès: 10" in m for m in log_calls)

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_filters_hash_calcule_sur_les_filtres_de_la_configuration(
        self, mock_subprocess, mock_session_local, monkeypatch
    ):
        """`filters_hash` enregistré dans `sync_logs` est l'empreinte des
        filtres de la configuration, transmis au sous-processus, et non de
        ceux de l'environnement du processus parent."""
        monkeypatch.setenv("GROUPES_INSTRUCTEURS", "99")
        mock_subprocess.return_value = create_mock_process("Terminé")
        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
            "filter_groups": "5",
        }

        self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress
        )

        filters_hash = json.loads(mock_db.add.call_args[0][0].filters_hash)
        assert filters_hash["groupes_instructeurs"] == ["5"]

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_persists_sync_log_values_on_success(
        self, mock_subprocess, mock_session_local
    ):
        """Durée et dates émises par le pipeline, et décision de synchro
        complète prise par le parent, sont persistées dans le SyncLog."""
        mock_subprocess.return_value = create_mock_process(
            "Dossiers traités avec succès: 10\n"
            'SYNC_LOG_VALUES: {"duration_seconds": 12.5, '
            '"modified_dossiers_since": "2024-02-01T00:00:00Z", '
            '"deleted_dossiers_since": "2024-01-01T00:00:00Z"}\n'
        )
        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
        }

        self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress
        )

        sync_log = mock_db.add.call_args[0][0]
        assert sync_log.duration_seconds == 12.5
        # Pas de synchro précédente : synchro complète
        assert sync_log.force_full_sync is True
        assert sync_log.filters_hash == build_filters_cache_key({})
        assert sync_log.modified_dossiers_since == datetime(
            2024, 2, 1, tzinfo=timezone.utc
        )
        assert sync_log.deleted_dossiers_since == datetime(
            2024, 1, 1, tzinfo=timezone.utc
        )

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_persists_null_sync_log_values_on_failure(
        self, mock_subprocess, mock_session_local
    ):
        """Échec du sous-processus : durée et dates restent NULL (le parsing
        n'a pas lieu) ; la synchro suivante repartira des dates précédentes."""
        mock_subprocess.return_value = create_mock_process("", returncode=1)
        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
        }

        result = self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress
        )

        assert result["success"] is False
        sync_log = mock_db.add.call_args[0][0]
        assert sync_log.duration_seconds is None
        assert sync_log.modified_dossiers_since is None
        assert sync_log.deleted_dossiers_since is None

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_dates_de_la_synchro_precedente_transmises_au_sous_processus(
        self, mock_subprocess, mock_session_local
    ):
        """Même démarche et mêmes filtres que la dernière synchro qui a laissé
        des dates : synchro incrémentale depuis ces dates."""
        mock_subprocess.return_value = create_mock_process("Terminé")
        mock_db = MagicMock()
        mock_db.__enter__.return_value.scalars.return_value.first.return_value = (
            SyncLog(
                demarche_number="12345",
                filters_hash=build_filters_cache_key({}),
                modified_dossiers_since=datetime(2024, 2, 1, tzinfo=timezone.utc),
                deleted_dossiers_since=datetime(2024, 1, 1, tzinfo=timezone.utc),
            )
        )
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
            "otp_config_id": 1,
        }

        self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress
        )

        env = mock_subprocess.call_args.kwargs["env"]
        assert env["MODIFIED_DOSSIERS_SINCE"] == "2024-02-01T00:00:00Z"
        assert env["DELETED_DOSSIERS_SINCE"] == "2024-01-01T00:00:00Z"
        assert mock_db.add.call_args[0][0].force_full_sync is False

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_filtres_modifies_synchro_complete_sans_dates(
        self, mock_subprocess, mock_session_local
    ):
        """Filtres modifiés depuis la dernière synchro : synchro complète, le
        sous-processus ne reçoit aucune date."""
        mock_subprocess.return_value = create_mock_process("Terminé")
        mock_db = MagicMock()
        mock_db.__enter__.return_value.scalars.return_value.first.return_value = (
            SyncLog(
                demarche_number="12345",
                filters_hash="anciens_filtres",
                modified_dossiers_since=datetime(2024, 2, 1, tzinfo=timezone.utc),
            )
        )
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
            "otp_config_id": 1,
        }

        self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress
        )

        env = mock_subprocess.call_args.kwargs["env"]
        assert env["MODIFIED_DOSSIERS_SINCE"] == ""
        assert env["DELETED_DOSSIERS_SINCE"] == ""
        assert mock_db.add.call_args[0][0].force_full_sync is True

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_synchro_forcee_complete_malgre_les_dates(
        self, mock_subprocess, mock_session_local
    ):
        """Synchro complète demandée par l'utilisateur : le sous-processus ne
        reçoit aucune date, même si la précédente en a laissé."""
        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
            "otp_config_id": 1,
        }
        mock_subprocess.return_value = create_mock_process("Terminé")
        mock_db = MagicMock()
        mock_db.__enter__.return_value.scalars.return_value.first.return_value = (
            SyncLog(
                demarche_number="12345",
                filters_hash=build_filters_cache_key({}),
                modified_dossiers_since=datetime(2024, 2, 1, tzinfo=timezone.utc),
            )
        )
        mock_session_local.return_value = mock_db

        self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress, force_full_sync=True
        )

        env = mock_subprocess.call_args.kwargs["env"]
        assert env["MODIFIED_DOSSIERS_SINCE"] == ""
        assert env["DELETED_DOSSIERS_SINCE"] == ""
        assert mock_db.add.call_args[0][0].force_full_sync is True

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_creates_sync_log_on_success(
        self, mock_subprocess, mock_session_local
    ):
        """Test que run_synchronization_task crée un SyncLog après succès"""
        mock_subprocess.return_value = create_mock_process("""Dossiers traités avec succès: 10
        Dossiers en échec: 0
        Total dossiers traités: 10
        """)

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
            "grist_user_id": "user123",
            "otp_config_id": 1,
        }

        result = self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress, auto=True
        )

        assert result["success"] is True
        mock_db.add.assert_called_once()
        mock_db.commit.assert_called_once()
        mock_db.close.assert_called_once()

        sync_log = mock_db.add.call_args[0][0]
        assert sync_log.grist_user_id == "user123"
        assert sync_log.grist_doc_id == "test_doc"
        assert sync_log.otp_config_id == 1
        assert sync_log.demarche_number == "12345"
        assert sync_log.status == "success"
        assert sync_log.auto is True
        assert sync_log.success_count == 10
        assert sync_log.error_count == 0

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_creates_sync_log_on_failure(
        self, mock_subprocess, mock_session_local
    ):
        """Test que run_synchronization_task crée un SyncLog après échec"""
        mock_subprocess.return_value = create_mock_process("", returncode=1)

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
            "grist_user_id": "user456",
            "otp_config_id": 2,
        }

        result = self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress, auto=False
        )

        assert result["success"] is False
        mock_db.add.assert_called_once()
        mock_db.commit.assert_called_once()
        mock_db.close.assert_called_once()

        sync_log = mock_db.add.call_args[0][0]
        assert sync_log.grist_user_id == "user456"
        assert sync_log.grist_doc_id == "test_doc"
        assert sync_log.otp_config_id == 2
        assert sync_log.demarche_number == "12345"
        assert sync_log.status == "error"
        assert sync_log.auto is False
        assert sync_log.success_count == 0
        assert sync_log.error_count == 0
        assert sync_log.message != ""
        assert "Erreur lors de la synchronisation" in sync_log.message

    def test_run_task_marks_error_when_result_failed(self):
        """Test que _run_task marque 'error' si result success=False"""

        def mock_sync_task(*args, **kwargs):
            return {"success": False, "message": "Erreur test", "sync_reason": "synced"}

        # Simuler start_task
        task_id = "test_task_1"
        self.manager.tasks[task_id] = {
            "status": "running",
            "progress": 0,
            "message": "Initialisation...",
            "start_time": time.time(),
            "logs": [],
            "log_base": 0,
        }

        self.manager._run_task(task_id, mock_sync_task)

        # La tâche terminée est retirée de self.tasks
        assert self.manager.get_task(task_id) is None
        assert task_id not in self.manager.tasks

        # L'état final a bien été émis avant la suppression
        last_call = self.mock_callback.call_args
        assert last_call.args[0] == "task_update"
        data = last_call.args[1]
        assert data["task_id"] == task_id
        task = data["task"]
        assert task["status"] == "error"
        assert "Erreur test" in task["message"]

    def test_run_task_removes_task_when_function_raises(self):
        """Test que la tâche est retirée même si task_function lève une exception"""

        def mock_failing_task(*_args, **_kwargs):
            raise RuntimeError("Erreur inattendue")

        task_id = "test_task_raise"
        self.manager.tasks[task_id] = {
            "status": "running",
            "progress": 0,
            "message": "Initialisation...",
            "start_time": time.time(),
            "logs": [],
            "log_base": 0,
        }

        self.manager._run_task(task_id, mock_failing_task)

        # La tâche est retirée malgré l'échec
        assert self.manager.get_task(task_id) is None
        assert task_id not in self.manager.tasks

        # L'état final a bien été émis avant la suppression
        last_call = self.mock_callback.call_args
        assert last_call.args[0] == "task_update"
        data = last_call.args[1]
        assert data["task_id"] == task_id
        assert data["task"]["status"] == "error"

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_with_auto_parameter(
        self, mock_subprocess, mock_session_local
    ):
        """Test que le paramètre auto est correctement passé au SyncLog"""
        mock_subprocess.return_value = create_mock_process("""Dossiers traités avec succès: 5
        Dossiers en échec: 2
        Total dossiers traités: 7
        """)

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
            "grist_user_id": "user789",
            "otp_config_id": 3,
        }

        self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress, auto=True
        )
        sync_log = mock_db.add.call_args[0][0]
        assert sync_log.otp_config_id == 3
        assert sync_log.demarche_number == "12345"
        assert sync_log.auto is True
        assert sync_log.success_count == 5
        assert sync_log.error_count == 2

        mock_db.reset_mock()

        self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress, auto=False
        )
        sync_log = mock_db.add.call_args[0][0]
        assert sync_log.auto is False

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_success_manual_sync(
        self, mock_subprocess, mock_session_local
    ):
        """Test que run_synchronization_task crée un SyncLog avec auto=False après succès"""
        mock_subprocess.return_value = create_mock_process("""Dossiers traités avec succès: 20
        Dossiers en échec: 0
        Total dossiers traités: 20
        """)

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
            "grist_user_id": "user_manual",
            "otp_config_id": 4,
        }

        result = self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress, auto=False
        )

        assert result["success"] is True
        mock_db.add.assert_called_once()

        sync_log = mock_db.add.call_args[0][0]
        assert sync_log.grist_user_id == "user_manual"
        assert sync_log.otp_config_id == 4
        assert sync_log.demarche_number == "12345"
        assert sync_log.status == "success"
        assert sync_log.auto is False
        assert sync_log.success_count == 20
        assert sync_log.error_count == 0

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_failure_auto_sync(
        self, mock_subprocess, mock_session_local
    ):
        """Test que run_synchronization_task crée un SyncLog avec auto=True après échec"""
        mock_subprocess.return_value = create_mock_process("", returncode=1)

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
            "grist_user_id": "user_auto_error",
        }

        result = self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress, auto=True
        )

        assert result["success"] is False
        mock_db.add.assert_called_once()

        sync_log = mock_db.add.call_args[0][0]
        assert sync_log.grist_user_id == "user_auto_error"
        assert sync_log.status == "error"
        assert sync_log.auto is True

    @patch("sync.sync_manager.ConfigManager")
    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_records_grist_user_email(
        self, mock_subprocess, mock_session_local, mock_cm_class
    ):
        """Test que la synchro enregistre l'email Grist via fetch_and_store_grist_user_email"""
        mock_subprocess.return_value = create_mock_process("""Dossiers traités avec succès: 3
        Dossiers en échec: 0
        Total dossiers traités: 3
        """)

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_base_url": "https://test.grist.com",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
            "grist_user_id": "user_email",
            "otp_config_id": 5,
        }

        self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress, auto=True
        )

        mock_cm_class.return_value.fetch_and_store_grist_user_email.assert_called_once_with(
            5, "https://test.grist.com", "test_key"
        )

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_refuses_read_only_key(
        self, mock_subprocess, mock_session_local
    ):
        """Une clé en lecture seule bloque la synchro avant le sous-processus"""
        self.grist_access_mock.side_effect = GristKeyInsufficientAccessError("viewers")
        # Sortie simulée : si la synchro passait quand même, le test échouerait
        # sur les assertions au lieu de bloquer sur la lecture du sous-processus
        mock_subprocess.return_value = create_mock_process(
            "Dossiers traités avec succès: 1\nTotal dossiers traités: 1\n"
        )

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_base_url": "https://test.grist.com",
            "grist_api_key": "viewer_key",
            "grist_doc_id": "test_doc",
            "grist_user_id": "user_viewer",
        }

        log_calls = []
        result = self.manager.run_synchronization_task(
            config,
            progress_callback=_ignore_progress,
            log_callback=log_calls.append,
        )

        assert result["success"] is False
        assert result["error_code"] == 2
        assert "droits de propriétaire" in result["message"]
        assert "viewers" in result["message"]
        mock_subprocess.assert_not_called()

        sync_log = mock_db.add.call_args[0][0]
        assert sync_log.status == "error"
        assert sync_log.message == result["message"]

        assert any("ERREUR" in line for line in log_calls)

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_refuses_editor_key(
        self, mock_subprocess, mock_session_local
    ):
        """Une clé éditeur (non propriétaire) bloque la synchro avant le sous-processus"""
        self.grist_access_mock.side_effect = GristKeyInsufficientAccessError("editors")
        # Sortie simulée : si la synchro passait quand même, le test échouerait
        # sur les assertions au lieu de bloquer sur la lecture du sous-processus
        mock_subprocess.return_value = create_mock_process(
            "Dossiers traités avec succès: 1\nTotal dossiers traités: 1\n"
        )

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "editor_key",
            "grist_doc_id": "test_doc",
        }

        result = self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress
        )

        assert result["success"] is False
        assert result["error_code"] == 2
        assert "droits de propriétaire" in result["message"]
        assert "editors" in result["message"]
        mock_subprocess.assert_not_called()

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_refuses_key_without_access(
        self, mock_subprocess, mock_session_local, capsys
    ):
        """Une clé sans accès au document bloque la synchro, message clair ;
        le détail brut (HTTP, corps Grist) part dans les logs serveur uniquement"""
        self.grist_access_mock.side_effect = GristKeyNoAccessError(
            404, '{"error":"document not found"}'
        )
        # Sortie simulée : si la synchro passait quand même, le test échouerait
        # sur les assertions au lieu de bloquer sur la lecture du sous-processus
        mock_subprocess.return_value = create_mock_process(
            "Dossiers traités avec succès: 1\nTotal dossiers traités: 1\n"
        )

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "foreign_key",
            "grist_doc_id": "test_doc",
        }

        result = self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress
        )

        assert result["success"] is False
        assert result["error_code"] == 2
        assert result["message"] == (
            "La clé API Grist enregistrée n'a pas accès au document Grist."
        )
        mock_subprocess.assert_not_called()

        # Le détail brut reste dans les logs serveur, pas dans le message utilisateur
        server_log = capsys.readouterr().out
        assert "HTTP 404" in server_log
        assert "document not found" in server_log

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_refuses_expired_service_account(
        self, mock_subprocess, mock_session_local
    ):
        """Un compte de service expiré (401) a son propre message explicite"""
        self.grist_access_mock.side_effect = GristKeyNoAccessError(
            401, '{"error":"Bad request: Service Account has expired"}'
        )
        mock_subprocess.return_value = create_mock_process(
            "Dossiers traités avec succès: 1\nTotal dossiers traités: 1\n"
        )
        mock_session_local.return_value = MagicMock()

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "expired_key",
            "grist_doc_id": "test_doc",
        }

        result = self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress
        )

        assert result["success"] is False
        assert result["error_code"] == 2
        assert "compte de service Grist a expiré" in result["message"]
        mock_subprocess.assert_not_called()

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_refuses_when_grist_unavailable(
        self, mock_subprocess, mock_session_local
    ):
        """Grist injoignable : la synchro est refusée, sans désactiver le planning"""
        self.grist_access_mock.side_effect = GristUnavailableError()
        # Sortie simulée : si la synchro passait quand même, le test échouerait
        # sur les assertions au lieu de bloquer sur la lecture du sous-processus
        mock_subprocess.return_value = create_mock_process(
            "Dossiers traités avec succès: 1\nTotal dossiers traités: 1\n"
        )

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
        }

        result = self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress
        )

        assert result["success"] is False
        assert result["error_code"] == 3
        assert "Grist indisponible" in result["message"]
        mock_subprocess.assert_not_called()

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_empty_key_skips_access_check(
        self, mock_subprocess, mock_session_local
    ):
        """Une clé vide n'appelle pas le contrôle d'accès (pas de faux appel Grist)"""
        mock_subprocess.return_value = create_mock_process(
            "Dossiers traités avec succès: 1\nTotal dossiers traités: 1\n"
        )

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "",
            "grist_doc_id": "test_doc",
        }

        result = self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress
        )

        assert result["success"] is True
        self.grist_access_mock.assert_not_called()
        mock_subprocess.assert_called_once()

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_logs_successful_access_check(
        self, mock_subprocess, mock_session_local
    ):
        """Accès vérifiés : la vérification et son succès sont dans les logs de la tâche"""
        mock_subprocess.return_value = create_mock_process(
            "Dossiers traités avec succès: 1\nTotal dossiers traités: 1\n"
        )
        mock_session_local.return_value = MagicMock()

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_base_url": "https://test.grist.com",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
        }

        log_calls = []
        self.manager.run_synchronization_task(
            config,
            progress_callback=_ignore_progress,
            log_callback=log_calls.append,
        )

        check = log_calls.index("Vérification des connexions aux APIs...")
        assert log_calls[check + 1] == "✓ Connexions aux APIs vérifiées avec succès"

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_shows_access_check_phase(
        self, mock_subprocess, mock_session_local
    ):
        """La vérification des accès est une phase affichée, avant le lancement du script"""
        mock_subprocess.return_value = create_mock_process(
            "Dossiers traités avec succès: 1\nTotal dossiers traités: 1\n"
        )
        mock_session_local.return_value = MagicMock()
        progress_callback = MagicMock()

        self.manager.run_synchronization_task(
            {
                "ds_api_token": "test_token",
                "demarche_number": "12345",
                "grist_api_key": "test_key",
                "grist_doc_id": "test_doc",
            },
            progress_callback=progress_callback,
        )

        phases = [call.args for call in progress_callback.call_args_list]
        assert phases[:2] == [
            (1, "Vérification des connexions aux APIs..."),
            (1, "Lancement du script de synchronisation..."),
        ]

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_logs_incomplete_access_check(
        self, mock_subprocess, mock_session_local
    ):
        """Champ manquant : le log signale que les connexions n'ont pas toutes été testées"""
        mock_subprocess.return_value = create_mock_process(
            "Dossiers traités avec succès: 1\nTotal dossiers traités: 1\n"
        )
        mock_session_local.return_value = MagicMock()

        config = {
            "ds_api_token": "",
            "demarche_number": "12345",
            "grist_base_url": "https://test.grist.com",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
        }

        log_calls = []
        self.manager.run_synchronization_task(
            config,
            progress_callback=_ignore_progress,
            log_callback=log_calls.append,
        )

        assert (
            "⚠ Configuration incomplète pour tester les connexions API "
            "(certaines variables sont manquantes)"
        ) in log_calls
        assert "✓ Connexions aux APIs vérifiées avec succès" not in log_calls

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_refuses_token_without_access(
        self, mock_subprocess, mock_session_local
    ):
        """Un jeton DN refusé bloque la synchro et désactive le planning"""
        self.demarche_access_mock.side_effect = DemarcheNoAccessError(
            "Le jeton API Démarches numériques est expiré"
        )
        # Sortie simulée : si la synchro passait quand même, le test échouerait
        # sur les assertions au lieu de bloquer sur la lecture du sous-processus
        mock_subprocess.return_value = create_mock_process(
            "Dossiers traités avec succès: 1\nTotal dossiers traités: 1\n"
        )

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        config = {
            "ds_api_token": "expired_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
        }

        log_calls = []
        result = self.manager.run_synchronization_task(
            config,
            progress_callback=_ignore_progress,
            log_callback=log_calls.append,
        )

        assert result["success"] is False
        assert result["error_code"] == 2
        assert "Le jeton API Démarches numériques est expiré" in result["message"]
        self.demarche_access_mock.assert_called_once_with("expired_token", "12345")
        mock_subprocess.assert_not_called()

        sync_log = mock_db.add.call_args[0][0]
        assert sync_log.status == "error"
        assert sync_log.message == result["message"]

        assert any("ERREUR" in line for line in log_calls)

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_refuses_when_dn_unavailable(
        self, mock_subprocess, mock_session_local
    ):
        """DN injoignable : la synchro est refusée, sans désactiver le planning"""
        self.demarche_access_mock.side_effect = DnUnavailableError(
            "Démarches numériques indisponible (HTTP 503)"
        )
        mock_subprocess.return_value = create_mock_process(
            "Dossiers traités avec succès: 1\nTotal dossiers traités: 1\n"
        )

        mock_session_local.return_value = MagicMock()

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
        }

        result = self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress
        )

        assert result["success"] is False
        assert result["error_code"] == 4
        assert "503" in result["message"]
        mock_subprocess.assert_not_called()

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_checks_grist_before_dn(
        self, mock_subprocess, mock_session_local
    ):
        """Clé Grist refusée : le jeton DN n'est pas interrogé"""
        self.grist_access_mock.side_effect = GristKeyNoAccessError()
        mock_session_local.return_value = MagicMock()
        # Sortie simulée : si la synchro passait quand même, le test échouerait
        # sur les assertions au lieu de bloquer sur la lecture du sous-processus
        mock_subprocess.return_value = create_mock_process(
            "Dossiers traités avec succès: 1\nTotal dossiers traités: 1\n"
        )

        config = {
            "ds_api_token": "test_token",
            "demarche_number": "12345",
            "grist_api_key": "foreign_key",
            "grist_doc_id": "test_doc",
        }

        result = self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress
        )

        assert result["error_code"] == 2
        self.demarche_access_mock.assert_not_called()
        mock_subprocess.assert_not_called()

    @patch("sync.sync_manager.SessionLocal")
    @patch("subprocess.Popen")
    def test_run_synchronization_task_empty_token_skips_dn_check(
        self, mock_subprocess, mock_session_local
    ):
        """Un jeton DN vide n'appelle pas le contrôle d'accès DN"""
        mock_subprocess.return_value = create_mock_process(
            "Dossiers traités avec succès: 1\nTotal dossiers traités: 1\n"
        )
        mock_session_local.return_value = MagicMock()

        config = {
            "ds_api_token": "",
            "demarche_number": "12345",
            "grist_api_key": "test_key",
            "grist_doc_id": "test_doc",
        }

        result = self.manager.run_synchronization_task(
            config, progress_callback=_ignore_progress
        )

        assert result["success"] is True
        self.demarche_access_mock.assert_not_called()
        mock_subprocess.assert_called_once()


_SERIES_TIMEOUT = 10.0
_SERIES_KEY = ("userA", "docA")


def _wait_until(predicate, timeout=_SERIES_TIMEOUT):
    """Attend qu'un prédicat soit vrai (borné pour éviter les tests bloqués)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("Condition non atteinte dans le délai imparti")


def _series_config(otp_config_id):
    return {"otp_config_id": otp_config_id, "grist_doc_id": "docA"}


class TestSyncProcessWatch:
    """Synchro dont le sous-process, réel ici, bloque ou écrit beaucoup d'erreurs"""

    CONFIG = {
        "ds_api_token": "test_token",
        "demarche_number": "12345",
        "grist_api_key": "test_key",
        "grist_doc_id": "docA",
    }

    @pytest.fixture(autouse=True)
    def _sync_context(self):
        self.manager = SyncManager(notify_callback=MagicMock())
        self.script = ""
        real_popen = subprocess.Popen

        def run_script(_command, **kwargs):
            return real_popen([sys.executable, "-c", self.script], **kwargs)

        with (
            patch("sync.sync_manager._access_refusal", return_value=None),
            patch("sync.sync_manager._last_sync_with_dates", return_value=None),
            patch("sync.sync_manager.ConfigManager"),
            patch("sync.sync_manager.SessionLocal") as mock_session_local,
            patch("subprocess.Popen", side_effect=run_script),
        ):
            self.mock_db = mock_session_local.return_value
            yield

    def _run(self):
        return self.manager.run_synchronization_task(
            self.CONFIG, progress_callback=_ignore_progress, auto=True
        )

    def test_stderr_volumineux_ne_bloque_pas(self):
        """Plus que la capacité du tube (64 Ko) : la synchro se termine quand même"""
        self.script = (
            "import sys; sys.stderr.write('x' * 300_000); sys.stderr.flush(); "
            "print('Dossiers traités avec succès: 3')"
        )

        # Limite courte : un blocage fait échouer le test au lieu de le figer
        with patch("sync.sync_manager.ProcessWatch", _short_watch(seconds=20)):
            result = self._run()

        assert result["success"] is True
        assert result["success_count"] == 3

    def test_duree_maximale_depassee(self):
        """Sous-process arrêté, échec enregistré, code qui garde le planning actif"""
        self.script = "import time; print('debut', flush=True); time.sleep(60)"

        with patch("sync.sync_manager.ProcessWatch", _short_watch(seconds=0.5)):
            started = time.monotonic()
            result = self._run()

        message = str(SyncDurationExceededError(SYNC_MAX_DURATION_MINUTES))
        assert time.monotonic() - started < 30
        assert result["success"] is False
        assert result["message"] == message
        assert result["error_code"] != EXIT_CODE_EXTERNAL_API_ERROR
        sync_log = self.mock_db.add.call_args.args[0]
        assert sync_log.status == "error"
        assert sync_log.message == message
        assert [e["message"] for e in sync_log.errors["general"]] == [message]

    def test_duree_maximale_depassee_libere_le_document(self):
        self.script = "import time; time.sleep(60)"

        with patch("sync.sync_manager.ProcessWatch", _short_watch(seconds=0.5)):
            task_id = self.manager.start_sync(self.CONFIG)
            with pytest.raises(DocumentSyncBusyError):
                self.manager.guard.acquire_manual("docA")
            _wait_until(lambda: task_id not in self.manager.tasks)

        self.manager.guard.acquire_manual("docA")


class TestStartSyncGuard:
    """start_sync et start_sync_series : réservation et libération du document"""

    def setup_method(self):
        self.guard = SyncGuard(max_manual_syncs=1)
        self.manager = SyncManager(notify_callback=MagicMock(), guard=self.guard)

    def _document_free(self, grist_doc_id):
        try:
            self.guard.acquire_manual(grist_doc_id)
        except (DocumentSyncBusyError, TooManySyncsError):
            return False
        self.guard.release(grist_doc_id)
        return True

    @pytest.mark.parametrize(
        "outcome", [{"success": True}, {"success": False}, RuntimeError("boom")]
    )
    def test_start_sync_libere_le_document_en_fin_de_synchro(self, outcome):
        """Succès, échec ou exception : le document est libéré"""
        release = threading.Event()

        def fake_sync(config, **_kwargs):
            release.wait(_SERIES_TIMEOUT)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        with patch.object(self.manager, "run_synchronization_task", fake_sync):
            task_id = self.manager.start_sync({"grist_doc_id": "docA"})
            assert not self._document_free("docA")

            release.set()
            _wait_until(lambda: task_id not in self.manager.tasks)

        _wait_until(lambda: self._document_free("docA"))

    def test_start_sync_refusee_sans_lancer_de_tache(self):
        self.guard.acquire_manual("docA")

        with patch.object(self.manager, "start_task") as mock_start_task:
            with pytest.raises(DocumentSyncBusyError):
                self.manager.start_sync({"grist_doc_id": "docA"})

        mock_start_task.assert_not_called()

    def test_start_sync_refusee_au_dela_du_plafond(self):
        self.guard.acquire_manual("docB")

        with patch.object(self.manager, "start_task") as mock_start_task:
            with pytest.raises(TooManySyncsError):
                self.manager.start_sync({"grist_doc_id": "docA"})

        mock_start_task.assert_not_called()

    def test_start_sync_libere_si_le_lancement_echoue(self):
        with patch.object(self.manager, "start_task", side_effect=RuntimeError()):
            with pytest.raises(RuntimeError):
                self.manager.start_sync({"grist_doc_id": "docA"})

        assert self._document_free("docA")

    def test_serie_reserve_le_document_jusqu_a_la_derniere_demarche(self):
        """Une série occupe une seule place, du début à la fin"""
        release_last = threading.Event()
        ran = []

        def fake_sync(config, **_kwargs):
            ran.append(config["otp_config_id"])
            if config["otp_config_id"] == 3:
                release_last.wait(_SERIES_TIMEOUT)
            return {"success": True}

        with patch.object(self.manager, "run_synchronization_task", fake_sync):
            task_ids = self.manager.start_sync_series(
                _SERIES_KEY, [_series_config(1), _series_config(2), _series_config(3)]
            )
            _wait_until(lambda: ran == [1, 2, 3])
            assert not self._document_free("docA")

            release_last.set()
            _wait_until(
                lambda: all(task_id not in self.manager.tasks for task_id in task_ids)
            )

        _wait_until(lambda: self._document_free("docA"))

    def test_serie_libere_si_la_mise_en_file_echoue(self):
        with patch.object(self.manager, "_enqueue_series", side_effect=RuntimeError()):
            with pytest.raises(RuntimeError):
                self.manager.start_sync_series(_SERIES_KEY, [_series_config(1)])

        assert self._document_free("docA")

    def test_serie_vide_ne_reserve_rien(self):
        assert self.manager.start_sync_series(_SERIES_KEY, []) == []
        assert self._document_free("docA")


class TestStartSyncSeries:
    """Série « Tout synchroniser » : une séquence propre, une démarche à la fois."""

    def setup_method(self):
        self.notify = MagicMock()
        self.manager = SyncManager(notify_callback=self.notify)

    def _all_tasks_finished(self, task_ids):
        return all(task_id not in self.manager.tasks for task_id in task_ids)

    def test_runs_configs_one_at_a_time_in_order(self):
        """Les démarches passent une par une, dans l'ordre de la liste"""
        events = []

        def fake_sync(config, **_kwargs):
            events.append(f"start:{config['otp_config_id']}")
            time.sleep(0.05)
            events.append(f"end:{config['otp_config_id']}")
            return {"success": True}

        with patch.object(self.manager, "run_synchronization_task", fake_sync):
            task_ids = self.manager.start_sync_series(
                _SERIES_KEY, [_series_config(1), _series_config(2), _series_config(3)]
            )
            _wait_until(lambda: self._all_tasks_finished(task_ids))

        assert len(task_ids) == 3
        assert events == ["start:1", "end:1", "start:2", "end:2", "start:3", "end:3"]

    def test_error_does_not_stop_following_configs(self):
        """Une démarche en erreur (ou qui lève) n'arrête pas les suivantes"""
        ran = []

        def fake_sync(config, **_kwargs):
            ran.append(config["otp_config_id"])
            if config["otp_config_id"] == 1:
                raise RuntimeError("boom")
            if config["otp_config_id"] == 2:
                return {"success": False, "message": "Token DN périmé"}
            return {"success": True}

        with patch.object(self.manager, "run_synchronization_task", fake_sync):
            task_ids = self.manager.start_sync_series(
                _SERIES_KEY, [_series_config(1), _series_config(2), _series_config(3)]
            )
            _wait_until(lambda: self._all_tasks_finished(task_ids))

        assert ran == [1, 2, 3]

    def test_emits_queued_then_running_then_final_status(self):
        """Chaque tâche est annoncée en attente, puis en cours, puis terminée"""
        release = threading.Event()

        def fake_sync(config, **_kwargs):
            release.wait(_SERIES_TIMEOUT)
            return {"success": True}

        with patch.object(self.manager, "run_synchronization_task", fake_sync):
            task_ids = self.manager.start_sync_series(
                _SERIES_KEY, [_series_config(1), _series_config(2)]
            )
            release.set()
            _wait_until(lambda: self._all_tasks_finished(task_ids))

        for task_id in task_ids:
            tasks = [
                call.args[1]["task"]
                for call in self.notify.call_args_list
                if call.args[0] == "task_update" and call.args[1]["task_id"] == task_id
            ]
            statuses = [task["status"] for task in tasks]
            assert statuses[0] == "queued"
            assert tasks[0]["message"] == "En attente…"
            assert "running" in statuses
            assert statuses[-1] == "completed"

    def test_second_series_refused_while_first_unfinished(self):
        """Une seconde série de la même clé est refusée tant que la première tourne"""
        release = threading.Event()

        def fake_sync(config, **_kwargs):
            release.wait(_SERIES_TIMEOUT)
            return {"success": True}

        def first_series_done():
            steps = self.manager._series[_SERIES_KEY].snapshot()
            return all(step["status"] in ("done", "error") for step in steps)

        with patch.object(self.manager, "run_synchronization_task", fake_sync):
            self.manager.start_sync_series(_SERIES_KEY, [_series_config(1)])

            with pytest.raises(DocumentSyncBusyError):
                self.manager.start_sync_series(_SERIES_KEY, [_series_config(2)])

            release.set()
            # La première série terminée, une nouvelle est acceptée
            _wait_until(first_series_done)
            new_task_ids = self.manager.start_sync_series(
                _SERIES_KEY, [_series_config(2)]
            )
            _wait_until(lambda: self._all_tasks_finished(new_task_ids))

    def test_series_of_other_document_is_independent(self):
        """Les séries de deux documents différents tournent en parallèle"""
        release = threading.Event()
        started = []

        def fake_sync(config, **_kwargs):
            started.append(config["otp_config_id"])
            release.wait(_SERIES_TIMEOUT)
            return {"success": True}

        with patch.object(self.manager, "run_synchronization_task", fake_sync):
            first = self.manager.start_sync_series(
                ("userA", "docA"), [_series_config(1)]
            )
            other_doc = self.manager.start_sync_series(
                ("userA", "docB"), [{"otp_config_id": 3, "grist_doc_id": "docB"}]
            )
            _wait_until(lambda: sorted(started) == [1, 3])
            release.set()
            _wait_until(lambda: self._all_tasks_finished(first + other_doc))

    def test_series_of_other_user_on_same_document_refused(self):
        """Un autre utilisateur ne peut pas lancer de série sur un document en
        cours de synchro : deux runs sur les mêmes tables créeraient des doublons"""
        release = threading.Event()

        def fake_sync(config, **_kwargs):
            release.wait(_SERIES_TIMEOUT)
            return {"success": True}

        with patch.object(self.manager, "run_synchronization_task", fake_sync):
            first = self.manager.start_sync_series(
                ("userA", "docA"), [_series_config(1)]
            )
            with pytest.raises(DocumentSyncBusyError):
                self.manager.start_sync_series(("userB", "docA"), [_series_config(2)])
            release.set()
            _wait_until(lambda: self._all_tasks_finished(first))

    def test_shutdown_series_cancels_pending_configs(self):
        """À l'arrêt, la synchro en cours est attendue, les suivantes sont annulées"""
        release = threading.Event()
        ran = []

        def fake_sync(config, **_kwargs):
            ran.append(config["otp_config_id"])
            release.wait(_SERIES_TIMEOUT)
            return {"success": True}

        with patch.object(self.manager, "run_synchronization_task", fake_sync):
            self.manager.start_sync_series(
                _SERIES_KEY, [_series_config(1), _series_config(2)]
            )
            _wait_until(lambda: ran == [1])

            stopper = threading.Thread(target=self.manager.shutdown_series)
            stopper.start()
            time.sleep(0.1)
            release.set()
            stopper.join(_SERIES_TIMEOUT)

        assert not stopper.is_alive()
        assert ran == [1]

    def test_finished_tasks_kept_until_series_ends(self):
        """
        Les démarches terminées d'une série restent dans l'état complet tant
        que la série tourne, puis toutes ses tâches sont retirées
        """
        release_second = threading.Event()
        configs = [
            {
                "otp_config_id": otp_config_id,
                "grist_user_id": "userA",
                "grist_doc_id": "docA",
                "demarche_number": str(otp_config_id),
            }
            for otp_config_id in (1, 2)
        ]

        def fake_sync(config, *, log_callback, **_kwargs):
            log_callback(f"log {config['otp_config_id']}")
            if config["otp_config_id"] == 2:
                release_second.wait(_SERIES_TIMEOUT)
            return {"success": True}

        def statuses():
            return [
                entry["task"]["status"]
                for entry in self.manager.sync_state("userA", "docA")
            ]

        with patch.object(self.manager, "run_synchronization_task", fake_sync):
            task_ids = self.manager.start_sync_series(_SERIES_KEY, configs)
            _wait_until(lambda: statuses() == ["completed", "running"])

            first_task = self.manager.sync_state("userA", "docA")[0]["task"]
            release_second.set()
            _wait_until(lambda: self._all_tasks_finished(task_ids))

        assert [log["message"] for log in first_task["logs"]] == ["log 1"]
        assert self.manager.sync_state("userA", "docA") == []
        assert all(
            task_id not in self.manager._broadcast_offset for task_id in task_ids
        )

    def test_auto_sync_waits_for_running_series(self):
        """
        Une synchro auto attend la fin de la série en cours sur le même
        document : deux runs sur les mêmes tables créeraient des doublons
        """
        from sync.scheduled_sync import scheduled_sync_job
        from sync.sequencer import SyncSequencer

        release_series = threading.Event()
        ran = []

        def fake_sync(config, *, auto=False, **_kwargs):
            ran.append(("auto" if auto else "series", config["otp_config_id"]))
            if not auto:
                release_series.wait(_SERIES_TIMEOUT)
            return {"success": True}

        # Signale que la synchro auto a trouvé le document occupé et attend
        auto_waiting = threading.Event()
        acquire_auto = self.manager.guard.acquire_auto

        def spy_acquire_auto(grist_doc_id, timeout):
            if timeout > 0:
                auto_waiting.set()
            return acquire_auto(grist_doc_id, timeout)

        # File auto réelle, mais propre au test (le singleton reste intact)
        auto_sequencer = SyncSequencer()
        with (
            patch.object(self.manager, "run_synchronization_task", fake_sync),
            patch.object(self.manager.guard, "acquire_auto", spy_acquire_auto),
            patch("sync.scheduled_sync.sequencer", auto_sequencer),
            patch("sync.scheduled_sync._is_schedule_enabled", return_value=True),
            patch("sync.scheduled_sync.config_manager") as mock_cm,
        ):
            mock_cm.load_config_by_id.return_value = _series_config(1)
            task_ids = self.manager.start_sync_series(
                _SERIES_KEY, [_series_config(1), _series_config(2)]
            )
            _wait_until(lambda: ran == [("series", 1)])

            scheduled_sync_job(1, self.manager)
            _wait_until(lambda: auto_waiting.is_set())
            assert ran == [("series", 1)]

            release_series.set()
            _wait_until(lambda: self._all_tasks_finished(task_ids))
            auto_sequencer.shutdown()

        assert ran == [("series", 1), ("series", 2), ("auto", 1)]


class TestSyncState:
    """État complet des synchros d'un utilisateur sur un document."""

    def setup_method(self):
        self.manager = SyncManager(notify_callback=MagicMock())
        self._thread_patcher = patch("threading.Thread")
        self._thread_patcher.start()

    def teardown_method(self):
        self._thread_patcher.stop()

    def _start(self, user, doc, demarche="123"):
        return self.manager.start_task(
            MagicMock(),
            config={
                "grist_user_id": user,
                "grist_doc_id": doc,
                "demarche_number": demarche,
            },
        )

    def test_returns_only_tasks_of_user_and_document(self):
        """Les synchros d'un autre utilisateur ou document sont exclues"""
        mine = self._start("user1", "docA", "111")
        self._start("user2", "docA")
        self._start("user1", "docB")
        self.manager.start_task(MagicMock())

        state = self.manager.sync_state("user1", "docA")

        assert [entry["task_id"] for entry in state] == [mine]
        assert state[0]["task"]["demarche_number"] == "111"

    def test_returns_tasks_in_creation_order(self):
        """Plusieurs synchros sont rendues dans leur ordre de création"""
        first = self._start("user1", "docA")
        second = self._start("user1", "docA")

        state = self.manager.sync_state("user1", "docA")

        assert [entry["task_id"] for entry in state] == [first, second]

    def test_returns_all_retained_logs_even_after_delta_emission(self):
        """Les logs déjà émis en delta restent dans l'état complet"""
        task_id = self._start("user1", "docA")
        self.manager._add_log(task_id, "ligne 1")
        self.manager._add_log(task_id, "ligne 2")

        logs = self.manager.sync_state("user1", "docA")[0]["task"]["logs"]

        assert [(log["index"], log["message"]) for log in logs] == [
            (0, "ligne 1"),
            (1, "ligne 2"),
        ]

    def test_returns_a_copy(self):
        """Modifier l'état rendu ne touche pas la tâche"""
        task_id = self._start("user1", "docA")
        self.manager._add_log(task_id, "ligne 1")

        state = self.manager.sync_state("user1", "docA")
        state[0]["task"]["logs"].clear()
        state[0]["task"]["status"] = "error"

        task = self.manager.tasks[task_id]
        assert len(task["logs"]) == 1
        assert task["status"] == "running"

    def test_empty_without_tasks(self):
        """Aucune synchro : état vide"""
        assert self.manager.sync_state("user1", "docA") == []


class TestMissingSyncFields:
    """Champs nécessaires à une synchronisation"""

    COMPLETE_CONFIG = {
        "ds_api_token": "token",
        "demarche_number": "123",
        "grist_api_key": "key",
        "grist_doc_id": "docA",
        "grist_user_id": "userA",
    }

    def test_complete_config(self):
        """Une configuration complète n'a aucun champ manquant"""
        assert missing_sync_fields(self.COMPLETE_CONFIG) == []

    def test_empty_or_absent_fields(self):
        """Un champ vide ou absent est signalé, dans l'ordre des champs requis"""
        config = {**self.COMPLETE_CONFIG, "ds_api_token": ""}
        del config["grist_user_id"]

        assert missing_sync_fields(config) == ["ds_api_token", "grist_user_id"]


class TestSyncErrors:
    """Erreurs d'une synchro en échec : recopiées dans les logs serveur et
    enregistrées dans sync_logs"""

    CONFIG = {
        "otp_config_id": 324,
        "ds_api_token": "token",
        "demarche_number": "149188",
        "grist_base_url": "https://grist.example",
        "grist_api_key": "key",
        "grist_doc_id": "docA",
        "grist_user_id": "userA",
    }

    # Contenu d'une ligne SYNC_ERRORS émise par le script
    SYNC_ERRORS = {
        "dossiers": [
            {
                "dossier": "7",
                "timestamp": "2026-11-16T23:05:27.100Z",
                "message": "Création dans T_champs : 400 - Valeur refusée",
            }
        ],
        "dossiers_total": 11,
        "general": [
            {
                "timestamp": "2026-11-16T23:05:28.000Z",
                "message": "Grist : 404 - document introuvable",
            }
        ],
    }

    # Horodatage UTC au format ISO 8601, à la milliseconde
    TIMESTAMP = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z"

    def setup_method(self):
        self.manager = SyncManager()
        self._patchers = [
            patch("sync.sync_manager.require_owner_access", return_value={"access": "owners"}),
            patch("sync.sync_manager.SessionLocal"),
            patch("sync.sync_manager.ConfigManager"),
            patch("sync.sync_manager.require_demarche_access"),
        ]
        self.grist_access_mock = self._patchers[0].start()
        self.session_local_mock = self._patchers[1].start()
        self._patchers[2].start()
        self._patchers[3].start()

    def teardown_method(self):
        for patcher in self._patchers:
            patcher.stop()

    def _run(self, capsys, stdout, stderr="", returncode=0, auto=True):
        """Lance une synchro sur un sous-processus simulé ; renvoie les messages
        d'erreur écrits dans les logs serveur (utils.log.log_error_report)."""
        with patch(
            "subprocess.Popen",
            return_value=create_mock_process(stdout, stderr, returncode=returncode),
        ):
            result = self.manager.run_synchronization_task(
                self.CONFIG, progress_callback=_ignore_progress, auto=auto
            )
        messages = [
            line.removeprefix("ERREUR: ")
            for line in capsys.readouterr().out.splitlines()
            if line.startswith("ERREUR: ")
        ]
        return result, messages

    def test_synchro_partielle_logue_ses_erreurs_dans_l_ordre(self, capsys):
        """Code retour 0 mais dossiers en échec : en-tête puis chaque erreur, dans l'ordre"""
        stdout = "\n".join(
            [
                "Traitement de la page 1 (11/11 dossiers)...",
                "ERREUR: Erreur lors de la création par lot de la table T_champs: 400",
                "Dossiers traités avec succès: 0",
                "Dossiers en échec: 11",
                "ERREUR: 11 dossier(s) en échec : le repère de reprise est conservé",
            ]
        )

        result, messages = self._run(capsys, stdout)

        assert result["success"] is False
        assert len(messages) == 3
        assert "config 324" in messages[0]
        assert "démarche 149188" in messages[0]
        assert "auto" in messages[0]
        assert result["message"] in messages[0]
        assert re.search(
            self.TIMESTAMP
            + r" Erreur lors de la création par lot de la table T_champs: 400$",
            messages[1],
        )
        assert re.search(
            self.TIMESTAMP + r" 11 dossier\(s\) en échec", messages[2]
        )

    def test_synchro_plantee_logue_stdout_puis_stderr(self, capsys):
        """Script planté : erreurs de stdout, puis message final du stderr sans traceback"""
        stderr = (
            "Traceback (most recent call last):\n"
            '  File "/app/grist_processor_working_all.py", line 42, in run\n'
            "GristReadError: Grist a refusé la lecture (500)\n"
        )

        result, messages = self._run(
            capsys, "ERREUR: Lecture de la table T_dossiers impossible", stderr, 3
        )

        assert result["success"] is False
        assert "manuelle" not in messages[0]
        assert messages[1].endswith("Lecture de la table T_dossiers impossible")
        assert messages[2].endswith("GristReadError: Grist a refusé la lecture (500)")
        assert not any("Traceback" in message for message in messages)
        assert len(messages) == 3

    def test_synchro_manuelle_indiquee_dans_l_en_tete(self, capsys):
        """L'en-tête distingue une synchro manuelle d'une synchro auto"""
        _, messages = self._run(
            capsys, "ERREUR: boom\nDossiers en échec: 1", auto=False
        )

        assert "manuelle" in messages[0]

    def test_synchro_reussie_ne_logue_aucune_erreur(self, capsys):
        """Synchro réussie : rien dans les logs d'erreur, même avec une ligne ERREUR:"""
        stdout = "\n".join(
            [
                "ERREUR: Erreur rafraîchissement des labels: timeout",
                "Dossiers traités avec succès: 5",
            ]
        )

        result, messages = self._run(capsys, stdout)

        assert result["success"] is True
        assert messages == []

    def test_cle_refusee_logue_le_refus(self, capsys):
        """Clé Grist sans droits propriétaire : le refus est logué comme erreur"""
        self.grist_access_mock.side_effect = GristKeyInsufficientAccessError("viewers")

        result, messages = self._run(capsys, "")

        assert result["success"] is False
        # messages[0] : log serveur avec le détail brut ; messages[2] : refus horodaté
        assert len(messages) == 3
        assert messages[0].startswith("Accès Grist insuffisant :")
        assert messages[2].endswith(result["message"])

    def test_longueur_des_erreurs_bornee(self, capsys):
        """Un message d'erreur trop long est tronqué"""
        _, messages = self._run(capsys, "ERREUR: " + "x" * 2000 + "\nDossiers en échec: 1")

        assert messages[1].endswith("…")
        assert "x" * sync_manager_module.MAX_ERROR_MESSAGE_LENGTH not in messages[1]

    def _sync_log(self):
        """Ligne sync_logs écrite par la dernière synchro."""
        return self.session_local_mock.return_value.add.call_args[0][0]

    def test_sync_log_enregistre_les_erreurs_emises_par_le_script(self, capsys):
        """Synchro partielle : sync_logs reçoit la ligne SYNC_ERRORS, pas les
        lignes ERREUR: déjà résumées par celle-ci"""
        stdout = "\n".join(
            [
                "ERREUR: Erreur lors de la création par lot de la table T_champs: 400",
                "Dossiers en échec: 11",
                SYNC_ERRORS_PREFIX + json.dumps(self.SYNC_ERRORS),
            ]
        )

        self._run(capsys, stdout)

        assert self._sync_log().errors == self.SYNC_ERRORS

    def test_sync_log_erreurs_du_script_en_echec(self, capsys):
        """Script sorti en erreur (connexion refusée) : la ligne SYNC_ERRORS est
        lue quand même, suivie dans general des erreurs de stderr"""
        stdout = SYNC_ERRORS_PREFIX + json.dumps(self.SYNC_ERRORS)
        stderr = "Traceback (most recent call last):\nRuntimeError: boom\n"

        self._run(capsys, stdout, stderr, returncode=2)

        errors = self._sync_log().errors
        assert errors["dossiers"] == self.SYNC_ERRORS["dossiers"]
        assert [error["message"] for error in errors["general"]] == [
            "Grist : 404 - document introuvable",
            "RuntimeError: boom",
        ]
        assert re.fullmatch(self.TIMESTAMP, errors["general"][1]["timestamp"])

    def test_sync_log_cle_refusee_dans_general(self, capsys):
        """Clé refusée, script non lancé : le refus est la seule erreur générale"""
        self.grist_access_mock.side_effect = GristKeyInsufficientAccessError("viewers")

        result, _ = self._run(capsys, "")

        errors = self._sync_log().errors
        assert errors["dossiers"] == []
        assert errors["dossiers_total"] == 0
        assert [error["message"] for error in errors["general"]] == [
            result["message"]
        ]

    def test_sync_log_sans_erreurs_si_synchro_reussie(self, capsys):
        """Synchro réussie : colonne errors à NULL, même avec une ligne ERREUR:"""
        self._run(
            capsys,
            "ERREUR: Erreur rafraîchissement des labels\n"
            "Dossiers traités avec succès: 5",
        )

        assert self._sync_log().errors is None

    def test_sync_log_longueur_des_messages_bornee(self, capsys):
        """Messages des dossiers et des erreurs générales tronqués"""
        long_message = "x" * 2000
        sync_errors = {
            "dossiers": [{"dossier": "7", "timestamp": "t", "message": long_message}],
            "dossiers_total": 1,
            "general": [{"timestamp": "t", "message": long_message}],
        }
        stdout = "\n".join(
            ["Dossiers en échec: 1", SYNC_ERRORS_PREFIX + json.dumps(sync_errors)]
        )

        self._run(capsys, stdout)

        errors = self._sync_log().errors
        for error in (errors["dossiers"][0], errors["general"][0]):
            assert error["message"].endswith("…")
            assert len(error["message"]) <= sync_manager_module.MAX_ERROR_MESSAGE_LENGTH

    def test_ligne_sync_errors_ni_affichee_ni_capturee(self, capsys):
        """La ligne technique SYNC_ERRORS n'est ni envoyée au client ni prise
        pour une erreur, même si un message qu'elle porte contient « Erreur: »"""
        stdout = "\n".join(
            [
                'SYNC_ERRORS: {"dossiers": [], "dossiers_total": 0, '
                '"general": [{"timestamp": "t", "message": "Erreur: labels"}]}',
                "Dossiers en échec: 1",
            ]
        )
        client_lines = []

        with patch(
            "subprocess.Popen", return_value=create_mock_process(stdout)
        ):
            self.manager.run_synchronization_task(
                self.CONFIG,
                progress_callback=_ignore_progress,
                log_callback=client_lines.append,
            )

        assert not any("SYNC_ERRORS" in line for line in client_lines)
        assert self._sync_log().errors == {
            "dossiers": [],
            "dossiers_total": 0,
            "general": [{"timestamp": "t", "message": "Erreur: labels"}],
        }
