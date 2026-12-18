from unittest.mock import MagicMock, patch

from grist.exceptions import GristReadError
import grist_processor_working_all as gpa


class TestMainGristReadError:
    """Tests unitaires de main() quand une lecture Grist échoue"""

    def _response(self):
        response = MagicMock()
        response.status_code = 400
        response.json.return_value = {"error": "[Sandbox] MemoryError"}
        return response

    def test_returns_dedicated_exit_code_and_user_message(self, monkeypatch, capsys):
        """GristReadError -> code EXIT_CODE_GRIST_READ_ERROR, une seule ligne
        d'erreur explicite, aucune trace d'appels"""
        from utils.constants import EXIT_CODE_GRIST_READ_ERROR

        monkeypatch.setenv("DEMARCHES_API_TOKEN", "token")
        monkeypatch.setenv("DEMARCHE_NUMBER", "128651")
        monkeypatch.setenv("GRIST_BASE_URL", "https://grist.example.com")
        monkeypatch.setenv("GRIST_API_KEY", "key-123456789")
        monkeypatch.setenv("GRIST_DOC_ID", "doc123")
        error = GristReadError("Demarche_128651_dossiers", self._response())

        with patch.object(
            gpa, "process_demarche_for_grist_optimized", side_effect=error
        ):
            exit_code = gpa.main()

        captured = capsys.readouterr()
        assert exit_code == EXIT_CODE_GRIST_READ_ERROR
        error_lines = [
            line for line in captured.out.splitlines() if line.startswith("ERREUR:")
        ]
        assert error_lines == [
            "ERREUR: Grist n'a pas pu lire la table Demarche_128651_dossiers. "
            "Synchronisation interrompue pour ne pas créer de doublons ; "
            "elle reprendra au prochain lancement."
        ]
        # Le détail brut (corps de la réponse Grist) ne fuite pas côté utilisateur
        assert "[Sandbox] MemoryError" not in captured.out
        assert "Traceback" not in captured.err

