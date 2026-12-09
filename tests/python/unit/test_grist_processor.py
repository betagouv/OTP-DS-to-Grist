from unittest.mock import MagicMock, patch

from grist.exceptions import GristReadError
import grist_processor_working_all as gpa
from grist_processor_working_all import extract_demandeur_data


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
            "ERREUR: Grist n'a pas pu lire la table Demarche_128651_dossiers "
            "(400 : [Sandbox] MemoryError). Synchronisation interrompue pour ne "
            "pas créer de doublons ; elle reprendra au prochain lancement."
        ]
        assert "Traceback" not in captured.err


class TestRunDemarcheLevelTasks:
    """Tests unitaires de run_demarche_level_tasks"""

    def test_instructeurs_failure_does_not_stop_next_tasks(self, capsys):
        """Un échec des instructeurs est loggé, les tâches suivantes s'exécutent."""
        table_ids = {"instructeurs": "Instructeurs", "dossiers": "Dossiers"}

        with (
            patch.object(
                gpa, "sync_instructeurs", side_effect=RuntimeError("DN indisponible")
            ),
            patch.object(
                gpa, "check_deleted_dossiers", return_value={"newly_marked": 0}
            ) as check_deleted,
        ):
            deletions_checked = gpa.run_demarche_level_tasks(
                MagicMock(),
                table_ids,
                123,
            )

        check_deleted.assert_called_once()
        assert deletions_checked is True
        assert (
            "Erreur synchronisation instructeurs: DN indisponible"
            in capsys.readouterr().out
        )


class TestExtractDemandeurData:
    """Données du demandeur personne morale pour la table demandeurs."""

    def _dossier(self, entreprise):
        return {
            "number": 1,
            "usager": {"email": "usager@example.org"},
            "demandeur": {
                "__typename": "PersonneMorale",
                "siret": "12345678900011",
                "entreprise": entreprise,
                "address": {"cityName": "Toulouse"},
            },
        }

    def test_personne_morale_nominal(self):
        """Les informations de l'entreprise sont reprises."""
        data = extract_demandeur_data(
            self._dossier({"siren": "123456789", "raisonSociale": "ACME"}),
            "PersonneMorale",
        )

        assert data["siren"] == "123456789"
        assert data["raison_sociale"] == "ACME"

    def test_personne_morale_entreprise_null(self):
        """Une entreprise nulle côté DN laisse ses colonnes vides, sans erreur."""
        data = extract_demandeur_data(self._dossier(None), "PersonneMorale")

        assert data["siret"] == "12345678900011"
        assert data["siren"] is None
        assert data["raison_sociale"] is None
        assert data["capital_social"] is None
        assert data["ville"] == "Toulouse"
