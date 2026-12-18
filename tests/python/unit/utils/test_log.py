import json
import re

import pytest

import utils.log
from sync.output_parser import parse_output
from utils.timing import clear_timings, timed
from utils.exceptions import OTPException
from utils.log import (
    MAX_SYNC_ERRORS,
    SYNC_ERRORS_PREFIX,
    full_message_of,
    log,
    log_api_timings,
    log_verbose,
    log_error,
    log_error_report,
    log_next_sync_date,
    log_sync_error,
    timestamped_error,
)


class TestLoggingFunctions:
    """Tests unitaires pour les fonctions de logging"""

    def test_log_with_level_1(self, capsys):
        """Test log avec niveau 1 (défaut)"""
        original_level = utils.log.LOG_LEVEL
        utils.log.LOG_LEVEL = 1
        try:
            log("Test message", 1)
            captured = capsys.readouterr()
            assert captured.out.strip() == "Test message"
        finally:
            utils.log.LOG_LEVEL = original_level

    def test_log_with_level_above_threshold(self, capsys):
        """Test log avec niveau supérieur au seuil"""
        original_level = utils.log.LOG_LEVEL
        utils.log.LOG_LEVEL = 1
        try:
            log("Test message", 2)
            captured = capsys.readouterr()
            assert captured.out == ""  # Ne devrait pas afficher
        finally:
            utils.log.LOG_LEVEL = original_level

    def test_log_verbose(self, capsys):
        """Test log_verbose"""
        original_level = utils.log.LOG_LEVEL
        utils.log.LOG_LEVEL = 2
        try:
            log_verbose("Verbose message")
            captured = capsys.readouterr()
            assert captured.out.strip() == "Verbose message"
        finally:
            utils.log.LOG_LEVEL = original_level

    def test_log_error(self, capsys):
        """Test log_error (toujours affiché)"""
        log_error("Error message")
        captured = capsys.readouterr()
        assert captured.out.strip() == "ERREUR: Error message"

    def test_log_error_sur_stdout_jamais_stderr(self, capsys):
        """log_error alimente le canal parsé ligne à ligne (stdout) ;
        stderr reste vide, réservé aux tracebacks du sous-processus."""
        log_error("Error message")
        captured = capsys.readouterr()
        assert captured.out.strip() == "ERREUR: Error message"
        assert captured.err == ""

    def test_log_niveau_0_toujours_affiche(self, capsys):
        """Le niveau 0 est toujours affiché, quel que soit LOG_LEVEL :
        c'est le canal du protocole SYNC_LOG_VALUES / SYNC_ERRORS."""
        original_level = utils.log.LOG_LEVEL
        utils.log.LOG_LEVEL = 0
        try:
            log("Message protocole", 0)
            captured = capsys.readouterr()
            assert captured.out.strip() == "Message protocole"
        finally:
            utils.log.LOG_LEVEL = original_level


class TestTimestampedError:
    """Erreur horodatée à l'instant présent"""

    def test_horodatage_utc_a_la_milliseconde(self):
        error = timestamped_error("boom")

        assert error["message"] == "boom"
        assert re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z", error["timestamp"]
        )


class TestLogErrorReport:
    """Tests unitaires pour log_error_report"""

    @staticmethod
    def _errors(count: int) -> list[dict[str, str]]:
        return [
            {"timestamp": f"2026-11-16T23:05:{second:02d}.000Z", "message": f"erreur {second}"}
            for second in range(count)
        ]

    def test_en_tete_puis_erreurs_horodatees_dans_l_ordre(self, capsys):
        log_error_report("Synchro auto en échec", self._errors(2))

        assert capsys.readouterr().out.splitlines() == [
            "ERREUR: Synchro auto en échec",
            "ERREUR:   2026-11-16T23:05:00.000Z erreur 0",
            "ERREUR:   2026-11-16T23:05:01.000Z erreur 1",
        ]

    def test_sans_erreur_seul_l_en_tete(self, capsys):
        log_error_report("Synchro auto en échec", [])

        assert capsys.readouterr().out.splitlines() == ["ERREUR: Synchro auto en échec"]

    def test_a_la_limite_non_tronque(self, capsys):
        log_error_report("En-tête", self._errors(3), limit=3)

        lines = capsys.readouterr().out.splitlines()
        assert len(lines) == 4
        assert lines[-1].endswith("erreur 2")

    def test_au_dela_de_la_limite_premieres_gardees_et_reste_compte(self, capsys):
        log_error_report("En-tête", self._errors(5), limit=3)

        lines = capsys.readouterr().out.splitlines()
        assert lines[1:4] == [
            f"ERREUR:   2026-11-16T23:05:0{second}.000Z erreur {second}"
            for second in range(3)
        ]
        assert lines[-1] == "ERREUR:   … (+2)"

    def test_limite_par_defaut_20(self, capsys):
        log_error_report("En-tête", self._errors(25))

        lines = capsys.readouterr().out.splitlines()
        assert len(lines) == 1 + 20 + 1
        assert lines[-1] == "ERREUR:   … (+5)"


class TestLogNextSyncDate:
    """Contrat d'émission/parsing de la ligne SYNC_LOG_VALUES entre le pipeline
    (sous-processus) et le parent : durée et dates de la synchronisation
    suivante. Absente → valeurs None. Présente mais illisible → signalée par le
    flag sync_log_values_error sans impacter les compteurs."""

    def test_emit_est_parsee_par_parse_output(self, capsys):
        log_next_sync_date(12.5, "2024-02-01T00:00:00Z", "2024-01-01T00:00:00Z")
        captured = capsys.readouterr()
        assert captured.out.startswith("SYNC_LOG_VALUES: ")
        result = parse_output(captured.out.splitlines())
        assert result["duration_seconds"] == 12.5
        assert result["modified_dossiers_since"] == "2024-02-01T00:00:00Z"
        assert result["deleted_dossiers_since"] == "2024-01-01T00:00:00Z"
        assert result["sync_log_values_error"] is False

    def test_emit_sans_dates(self, capsys):
        log_next_sync_date(3.0, None, None)
        result = parse_output(capsys.readouterr().out.splitlines())
        assert result["modified_dossiers_since"] is None
        assert result["deleted_dossiers_since"] is None

    def test_valeurs_absentes_sont_none(self):
        result = parse_output(["Dossiers traités avec succès: 10"])
        assert result["duration_seconds"] is None
        assert result["modified_dossiers_since"] is None
        assert result["deleted_dossiers_since"] is None
        assert result["sync_log_values_error"] is False

    def test_valeurs_malformees_signalees_sans_casser_les_compteurs(self):
        lines = [
            "SYNC_LOG_VALUES: {pas-du-json",
            "Dossiers traités avec succès: 10",
            "Dossiers en échec: 2",
        ]
        result = parse_output(lines)
        assert result["duration_seconds"] is None
        assert result["modified_dossiers_since"] is None
        assert result["deleted_dossiers_since"] is None
        assert result["sync_log_values_error"] is True
        assert result["success_count"] == 10
        assert result["error_count"] == 2

    def test_valeurs_non_dict_signalees(self):
        result = parse_output(["SYNC_LOG_VALUES: 42"])
        assert result["duration_seconds"] is None
        assert result["sync_log_values_error"] is True


class TestLogSyncError:
    """Émission de la ligne SYNC_ERRORS par le sous-processus : première erreur
    de chaque dossier en échec et erreurs générales, ignorée par parse_output."""

    @staticmethod
    def _emitted(capsys) -> dict:
        line = capsys.readouterr().out.strip()
        assert line.startswith(SYNC_ERRORS_PREFIX)
        return json.loads(line[len(SYNC_ERRORS_PREFIX):])

    def test_dossiers_dans_l_ordre_des_echecs_et_erreurs_generales(self, capsys):
        dossier_errors = {
            "7": {"timestamp": "2026-11-16T23:05:27.100Z", "message": "Création : 400"},
            "3": {"timestamp": "2026-11-16T23:05:27.200Z", "message": "Préparation"},
        }
        general = [{"timestamp": "2026-11-16T23:05:28.000Z", "message": "Labels"}]

        log_sync_error(dossier_errors, general)

        assert self._emitted(capsys) == {
            "dossiers": [
                {
                    "dossier": "7",
                    "timestamp": "2026-11-16T23:05:27.100Z",
                    "message": "Création : 400",
                },
                {
                    "dossier": "3",
                    "timestamp": "2026-11-16T23:05:27.200Z",
                    "message": "Préparation",
                },
            ],
            "dossiers_total": 2,
            "general": general,
        }

    def test_dossiers_bornes_erreurs_generales_non_bornees(self, capsys):
        """Au plus MAX_SYNC_ERRORS dossiers, les premiers en échec ; total conservé"""
        count = MAX_SYNC_ERRORS + 5
        dossier_errors = {
            str(number): {"timestamp": "t", "message": "m"} for number in range(count)
        }
        general = [{"timestamp": "t", "message": f"g{n}"} for n in range(count)]

        log_sync_error(dossier_errors, general)

        emitted = self._emitted(capsys)
        assert [d["dossier"] for d in emitted["dossiers"]] == [
            str(number) for number in range(MAX_SYNC_ERRORS)
        ]
        assert emitted["dossiers_total"] == count
        assert len(emitted["general"]) == count

    def test_accents_conserves(self, capsys):
        log_sync_error({}, [{"timestamp": "t", "message": "Échec réseau"}])

        assert "Échec réseau" in capsys.readouterr().out

    def test_ignoree_par_parse_output(self, capsys):
        """Une phrase de bilan dans un message ne modifie pas les compteurs"""
        log_sync_error(
            {"1": {"timestamp": "t", "message": "Dossiers en échec: 99"}},
            [{"timestamp": "t", "message": "Grist déjà à jour"}],
        )
        lines = capsys.readouterr().out.splitlines()

        result = parse_output(lines + ["Dossiers traités avec succès: 0"])

        assert result["error_count"] == 0
        assert result["sync_reason"] == "synced"


class TestLogApiTimings:
    """Résumé [API] des requêtes timées, en verbose uniquement"""

    def test_rien_sans_timings(self, capsys, monkeypatch):
        monkeypatch.setattr(utils.log, "LOG_LEVEL", 2)
        clear_timings()
        try:
            log_api_timings()
            assert capsys.readouterr().out == ""
        finally:
            clear_timings()

    def test_total_affiche_en_verbose(self, capsys, monkeypatch):
        monkeypatch.setattr(utils.log, "LOG_LEVEL", 2)
        clear_timings()
        try:

            @timed("ma_requete", service="grist")
            def requete():
                return 42

            requete()
            log_api_timings()
            assert capsys.readouterr().out.startswith("[API] Total: 1 requêtes en ")
        finally:
            clear_timings()

    def test_invisible_au_niveau_par_defaut(self, capsys, monkeypatch):
        monkeypatch.setattr(utils.log, "LOG_LEVEL", 1)
        clear_timings()
        try:

            @timed("ma_requete", service="grist")
            def requete():
                return 42

            requete()
            log_api_timings()
            assert capsys.readouterr().out == ""
        finally:
            clear_timings()


class TestFullMessageOf:
    """Les logs serveur gardent le détail brut des exceptions du projet."""

    def test_otp_exception_ajoute_le_detail(self):
        error = OTPException("message clair", detail="raw english detail")

        assert full_message_of(error) == "message clair — détail : raw english detail"

    def test_otp_exception_sans_detail(self):
        assert full_message_of(OTPException("boom")) == "boom"

    def test_autre_exception_rendue_telle_quelle(self):
        assert full_message_of(ValueError("boom")) == "boom"
