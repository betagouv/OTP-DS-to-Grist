from unittest.mock import MagicMock, patch

import sync.pipeline as pipeline


class TestRunDemarcheLevelTasks:
    """Tests unitaires de run_demarche_level_tasks"""

    def test_instructeurs_failure_does_not_stop_next_tasks(self, capsys):
        """Un échec des instructeurs est loggé, les tâches suivantes s'exécutent."""
        table_ids = {"instructeurs": "Instructeurs", "dossiers": "Dossiers"}

        with (
            patch.object(
                pipeline, "sync_instructeurs", side_effect=RuntimeError("DN indisponible")
            ),
            patch.object(
                pipeline, "check_deleted_dossiers", return_value={"newly_marked": 0}
            ) as check_deleted,
        ):
            deletions_checked = pipeline.run_demarche_level_tasks(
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
        data = pipeline.extract_demandeur_data(
            self._dossier({"siren": "123456789", "raisonSociale": "ACME"}),
            "PersonneMorale",
        )

        assert data["siren"] == "123456789"
        assert data["raison_sociale"] == "ACME"

    def test_personne_morale_entreprise_null(self):
        """Une entreprise nulle côté DN laisse ses colonnes vides, sans erreur."""
        data = pipeline.extract_demandeur_data(self._dossier(None), "PersonneMorale")

        assert data["siret"] == "12345678900011"
        assert data["siren"] is None
        assert data["raison_sociale"] is None
        assert data["capital_social"] is None
        assert data["ville"] == "Toulouse"
