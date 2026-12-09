import pytest

import json
import re
import subprocess
from unittest.mock import MagicMock

from sync.exceptions import SyncLogValuesParseError
from sync.output_parser import (
    _parse_success_count,
    _parse_error_count,
    _parse_sync_log_values,
    error_message,
    extract_errors,
    parse_output,
    read_sync_errors,
    extract_stderr_errors,
)
from utils.log import (
    MAX_SYNC_ERRORS,
    SYNC_ERRORS_PREFIX,
    log_sync_error,
    log_next_sync_date,
    timestamped_error,
)


class TestParseSuccessCount:
    def test_format_simple_returns_count(self):
        result = _parse_success_count("Dossiers traités avec succès: 10")
        assert result == (10, None)

    def test_format_with_total(self):
        result = _parse_success_count("Dossiers traités avec succès: 8/15")
        assert result == (8, 15)

    def test_no_match_returns_none(self):
        result = _parse_success_count("Progression: 50 - Finalisation")
        assert result == (None, None)

    def test_invalid_format_returns_none(self):
        result = _parse_success_count("Dossiers traités avec succès:")
        assert result == (None, None)


class TestParseErrorCount:
    def test_valid_format_returns_count(self):
        result = _parse_error_count("Dossiers en échec: 3")
        assert result == 3

    def test_no_match_returns_none(self):
        result = _parse_error_count("Progression: 50 - Finalisation")
        assert result is None

    def test_empty_value_returns_none(self):
        result = _parse_error_count("Dossiers en échec:")
        assert result is None

    def test_invalid_format_returns_none(self):
        result = _parse_error_count("Dossiers en échec: abc")
        assert result is None


class TestParseOutput:
    def test_success_with_errors(self):
        lines = [
            "Dossiers traités avec succès: 85",
            "Dossiers en échec: 15",
            "Total dossiers traités: 100",
        ]
        result = parse_output(lines)
        assert result["success"] is False
        assert result["success_count"] == 85
        assert result["error_count"] == 15
        assert result["total_processed"] == 100
        assert result["dossier_count"] == 100
        assert "timestamp" in result

    def test_success_only(self):
        lines = ["Dossiers traités avec succès: 10"]
        result = parse_output(lines)
        assert result["success"] is True
        assert result["success_count"] == 10
        assert result["error_count"] == 0

    def test_already_up_to_date(self):
        lines = ["La base Grist est déjà à jour", "Aucun dossier modifié"]
        result = parse_output(lines)
        assert result["sync_reason"] == "already_up_to_date"
        assert result["success_count"] == 0
        assert result["error_count"] == 0

    def test_deletion_alone_is_not_already_up_to_date(self):
        """Régression : une synchro qui ne marque que des suppressions annonçait
        « Grist déjà à jour »."""
        result = parse_output(
            [
                "Aucun dossier modifié ou ajouté depuis la dernière sync",
                "Nombre de dossiers marqués supprimés dans Grist : 1",
            ]
        )
        assert result["sync_reason"] == "synced"
        assert result["deleted_dossiers_count"] == 1
        assert "1 dossier(s) à la corbeille ou supprimé(s)" in result["message"]

    def test_calcul_total_auto(self):
        lines = [
            "Dossiers traités avec succès: 5",
            "Dossiers en échec: 3",
        ]
        result = parse_output(lines)
        assert result["total_processed"] == 8

    def test_lignes_vides(self):
        lines = []
        result = parse_output(lines)
        assert result["success"] is True
        assert result["success_count"] == 0
        assert result["error_count"] == 0
        assert result["total_processed"] == 0


class TestParseSyncLogValues:
    """`_parse_sync_log_values` est le contrat : pas mon préfixe → None ; mon
    préfixe mais illisible → SyncLogValuesParseError (signal interne, attrapé
    par parse_output)."""

    def test_ligne_sans_prefixe_retourne_none(self):
        assert _parse_sync_log_values("Dossiers traités avec succès: 10") is None

    def test_ligne_valide_retourne_le_dict(self):
        values = _parse_sync_log_values('SYNC_LOG_VALUES: {"duration_seconds": 1.0}')
        assert values == {"duration_seconds": 1.0}

    def test_json_illisible_leve(self):
        with pytest.raises(SyncLogValuesParseError):
            _parse_sync_log_values("SYNC_LOG_VALUES: {pas-du-json")

    def test_contenu_non_dict_leve(self):
        with pytest.raises(SyncLogValuesParseError):
            _parse_sync_log_values("SYNC_LOG_VALUES: [1, 2]")


class TestParseOutputWithDetailedErrorLogs:
    """Les logs d'erreur détaillés (table, dossier) ne doivent pas fausser les
    compteurs, que `output_parser` extrait de phrases précises."""

    def test_logs_detailles_laissent_intacts_les_compteurs(self):
        lignes = [
            "ERREUR: [DOSSIERS] 2 dossier(s) masqué(s) par les permissions : "
            "Dossier 2 hidden due to permissions",
            "ERREUR: Erreur lors de la création par lot de la table champs "
            "(20 dossiers): 413 - Request body too large",
            "ERREUR: Échec individuel pour le dossier 1001 (ligne Grist 5)",
            "ERREUR: Dossier 7 trop volumineux pour Grist (2000000 octets "
            "pour une limite de 1048576) : envoi tenté, il sera refusé",
            "ERREUR: Erreur préparation dossier 1002: champ illisible",
            "ERREUR: dossier_number ou number manquant dans les données "
            "(table champs, champs ['name']): l'enregistrement est ignoré",
            "Dossiers traités avec succès: 18",
            "Dossiers en échec: 2",
        ]
        result = parse_output(lignes)
        assert result["success_count"] == 18
        assert result["error_count"] == 2
        assert result["total_processed"] == 20
        assert result["success"] is False

    def test_phrase_reservee_avec_dossiers_ne_trompe_pas_le_parser(self):
        """Documente la contrainte : les phrases de bilan ne doivent porter que
        le nombre, sinon `parse_output` renverrait None et l'UI afficherait 0."""
        lignes = [
            "ERREUR: Dossiers en échec: 3 (dossiers 5, 7, 9)",
            "Dossiers traités avec succès: 18",
        ]
        result = parse_output(lignes)
        assert result["error_count"] == 0


class TestReadSyncErrors:
    """Lecture de la ligne SYNC_ERRORS dans la sortie du sous-processus"""

    def test_relit_ce_qui_est_emis(self, capsys):
        dossier_errors = {"7": {"timestamp": "t1", "message": "Création : 400"}}
        general = [{"timestamp": "t2", "message": "Labels"}]
        log_sync_error(dossier_errors, general)
        lines = ["Dossiers en échec: 1"] + capsys.readouterr().out.splitlines()

        assert read_sync_errors(lines) == {
            "dossiers": [{"dossier": "7", "timestamp": "t1", "message": "Création : 400"}],
            "dossiers_total": 1,
            "general": general,
        }

    def test_ligne_absente_aucune_erreur(self):
        assert read_sync_errors(["Dossiers en échec: 1"]) == {
            "dossiers": [],
            "dossiers_total": 0,
            "general": [],
        }

    @pytest.mark.parametrize("payload", ["{pas du json", "[]"])
    def test_ligne_illisible_signalee_dans_general(self, payload):
        errors = read_sync_errors([SYNC_ERRORS_PREFIX + payload])

        assert errors["dossiers"] == []
        (error,) = errors["general"]
        assert "SYNC_ERRORS illisible" in error["message"]
        assert re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z", error["timestamp"]
        )


class TestExtractErrors:
    def test_stderr_extraction(self):
        """Erreurs extraites depuis stderr"""
        e = MagicMock(spec=subprocess.CalledProcessError)
        e.stderr = "Erreur de connexion\nToken invalide"

        output_lines = []
        result = extract_errors(e, output_lines)

        assert len(result) == 2
        assert "Erreur de connexion" in result
        assert "Token invalide" in result

    def test_stdout_erreur_extraction(self):
        """Lignes ERREUR: extraites depuis stdout"""
        e = MagicMock()
        e.stderr = None

        output_lines = [
            "Progression: 50 - Traitement",
            "ERREUR: Token invalide",
            "ERREUR:  Connexion échouée",
        ]
        result = extract_errors(e, output_lines)

        assert len(result) == 2
        assert "Token invalide" in result
        assert "Connexion échouée" in result

    def test_combined_stderr_stdout(self):
        """Combinaison stderr + stdout"""
        e = MagicMock(spec=subprocess.CalledProcessError)
        e.stderr = "Erreur système"

        output_lines = ["ERREUR: Token expiré"]
        result = extract_errors(e, output_lines)

        assert len(result) == 2
        assert "Erreur système" in result
        assert "Token expiré" in result

    def test_case_insensitive(self):
        """ERREUR:, Erreur:, erreur: tous capturés"""
        e = MagicMock()
        e.stderr = None

        output_lines = [
            "ERREUR: Erreur majuscules",
            "Erreur: Erreur capitalisé",
            "erreur: Erreur minuscule",
        ]
        result = extract_errors(e, output_lines)

        assert len(result) == 3
        assert "Erreur majuscules" in result
        assert "Erreur capitalisé" in result
        assert "Erreur minuscule" in result

    def test_empty_returns_empty_list(self):
        """Pas d'erreurs → liste vide"""
        e = MagicMock()
        e.stderr = None

        output_lines = ["Progression: 50", "Synchronisation terminée"]
        result = extract_errors(e, output_lines)

        assert result == []

    def test_prefix_removed(self):
        """Préfixe ERREUR: retiré du message"""
        e = MagicMock()
        e.stderr = None

        output_lines = ["ERREUR: Message d'erreur"]
        result = extract_errors(e, output_lines)

        assert result[0] == "Message d'erreur"
        assert "ERREUR:" not in result[0]

    def test_empty_lines_ignored(self):
        """Lignes vides ignorées"""
        e = MagicMock(spec=subprocess.CalledProcessError)
        e.stderr = "Erreur 1\n\nErreur 2\n\n"

        output_lines = ["ERREUR: Erreur 3", "", "ERREUR: Erreur 4"]
        result = extract_errors(e, output_lines)

        assert len(result) == 4
        assert "" not in result

    def test_python_traceback_stderr_is_filtered(self):
        """Le stderr d'un traceback Python se réduit à son message d'exception"""
        e = MagicMock(spec=subprocess.CalledProcessError)
        e.stderr = (
            "Traceback (most recent call last):\n"
            '  File "/app/grist_processor_working_all.py", line 1600, in main\n'
            "    process_demarche(demarche)\n"
            '  File "/app/grist_processor_working_all.py", line 42, in run\n'
            "    raise GristReadError(detail)\n"
            "GristReadError: Grist a refusé l'écriture (403)\n"
        )

        result = extract_errors(e, [])

        assert result == ["GristReadError: Grist a refusé l'écriture (403)"]


class TestErrorMessage:
    def test_ligne_erreur_renvoie_le_message_sans_prefixe(self):
        """Ligne ERREUR: → message sans le préfixe ni les espaces qui le suivent"""
        assert error_message("ERREUR:  Connexion échouée") == "Connexion échouée"

    def test_casse_ignoree(self):
        """Erreur: et erreur: sont aussi des lignes d'erreur"""
        assert error_message("Erreur: capitalisé") == "capitalisé"
        assert error_message("erreur: minuscule") == "minuscule"

    def test_ligne_ordinaire_renvoie_none(self):
        """Une ligne sans ERREUR: n'est pas une erreur"""
        assert error_message("Progression: 50 - Traitement") is None
        assert error_message("Dossiers en échec: 11") is None


class TestExtractStderrErrors:
    def test_lignes_vides_ecartees(self):
        """Chaque ligne non vide du stderr est un message"""
        assert extract_stderr_errors("Erreur 1\n\n  \nErreur 2\n") == [
            "Erreur 1",
            "Erreur 2",
        ]

    def test_traceback_reduit_au_message_final(self):
        """Les en-têtes et frames d'un traceback Python sont écartés"""
        stderr = (
            "Traceback (most recent call last):\n"
            '  File "/app/grist_processor_working_all.py", line 42, in run\n'
            "    raise GristReadError(detail)\n"
            "GristReadError: Grist a refusé l'écriture (403)\n"
        )

        assert extract_stderr_errors(stderr) == [
            "GristReadError: Grist a refusé l'écriture (403)"
        ]

    def test_stderr_vide(self):
        """Stderr vide → aucun message"""
        assert extract_stderr_errors("") == []
