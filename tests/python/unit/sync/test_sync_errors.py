"""Tests du collecteur d'erreurs de synchro (`sync/sync_errors.py`)."""

import json
from unittest.mock import Mock, patch

from sync.output_parser import read_sync_errors
from sync.sync_errors import SyncErrorCollector
from utils.log import SYNC_ERRORS_PREFIX


def _upsert(ok=True, failed_dossiers=None):
    result = Mock()
    result.ok = ok
    result.failed_dossiers = failed_dossiers or {}
    return result


class TestFailDossier:
    """Seule la première erreur d'un dossier est retenue."""

    def test_keeps_first_error_only(self):
        collector = SyncErrorCollector()
        collector.fail_dossier(123, "première")
        collector.fail_dossier("123", "seconde")
        assert list(collector.failed_dossiers) == ["123"]
        assert collector.failed_dossiers["123"]["message"] == "première"
        assert "timestamp" in collector.failed_dossiers["123"]


class TestFailUpsert:
    """Traduction d'un résultat d'upsert en échecs de dossiers."""

    def test_ok_upsert_marks_nothing(self):
        collector = SyncErrorCollector()
        collector.fail_upsert(_upsert(ok=True), "Dossiers", [{"dossier_number": 1}])
        assert collector.failed_dossiers == {}

    def test_failed_dossiers_are_marked_with_source_message(self):
        collector = SyncErrorCollector()
        collector.fail_upsert(
            _upsert(ok=False, failed_dossiers={"7": "champ refusé"}),
            "Champs",
            [{"dossier_number": 7}],
        )
        assert collector.failed_dossiers["7"]["message"] == "champ refusé"

    def test_empty_write_marks_whole_batch(self):
        collector = SyncErrorCollector()
        records = [{"dossier_number": 1}, {"dossier_number": 2}]
        collector.fail_upsert(_upsert(ok=False), "Dossiers", records)
        assert set(collector.failed_dossiers) == {"1", "2"}
        assert "Dossiers" in collector.failed_dossiers["1"]["message"]


class TestReportError:
    """Erreur générale : loguée et retenue."""

    def test_logs_and_retains(self):
        collector = SyncErrorCollector()
        with patch("sync.sync_errors.log_error") as mock_log:
            collector.report_error("instructeurs en échec")
        mock_log.assert_called_once_with("instructeurs en échec")
        assert len(collector.general_errors) == 1
        assert collector.general_errors[0]["message"] == "instructeurs en échec"


class TestEmit:
    """Émission de la ligne SYNC_ERRORS, contrat parsé par output_parser."""

    def test_no_error_no_emission(self, capsys):
        SyncErrorCollector().emit()
        assert capsys.readouterr().out == ""

    def test_emit_produces_parseable_sync_errors_line(self, capsys):
        collector = SyncErrorCollector()
        collector.fail_dossier(42, "upsert refusé")
        collector.report_error("page perdue")
        with patch("sync.sync_errors.log_error"):
            collector.emit()
        out = capsys.readouterr().out
        line = next(l for l in out.splitlines() if l.startswith(SYNC_ERRORS_PREFIX))
        payload = json.loads(line[len(SYNC_ERRORS_PREFIX):])
        assert payload["dossiers_total"] == 1
        assert payload["dossiers"][0]["dossier"] == "42"
        assert payload["dossiers"][0]["message"] == "upsert refusé"
        assert payload["general"][0]["message"] == "page perdue"
        # Le contrat est bien relu par le parseur du processus parent
        parsed = read_sync_errors(out.splitlines())
        assert parsed["dossiers_total"] == 1
        assert parsed["dossiers"][0]["dossier"] == "42"
