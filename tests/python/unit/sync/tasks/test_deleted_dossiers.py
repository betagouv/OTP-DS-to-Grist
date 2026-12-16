from unittest.mock import MagicMock, patch

import pytest

from grist.tables import (
    DELETED_COLUMN_ID,
    DELETION_DATE_COLUMN_ID,
    DELETION_REASON_COLUMN_ID,
    DELETION_STATE_COLUMN_ID,
    DELETION_STATE_DEFINITIVE,
    DELETION_STATE_TRASH,
)
from sync.tasks.deleted_dossiers import _mark_deleted_in_grist, check_deleted_dossiers


class TestCheckDeletedDossiers:
    """Tests unitaires pour check_deleted_dossiers"""

    @pytest.mark.parametrize(
        "deleted_since, requested",
        [("2024-03-31T10:00:00Z", "2024-03-01T10:00:00Z"), (None, None), ("", None)],
    )
    @patch("sync.tasks.deleted_dossiers.get_deleted_dossiers", return_value=[])
    def test_lookback_on_deleted_since(self, get_deleted, deleted_since, requested):
        """DN date la purge du jour de mise à la corbeille : la date demandée
        recule de 30 jours, sans quoi une synchro incrémentale ne la verrait
        pas. Sans date, toutes les suppressions sont demandées."""
        check_deleted_dossiers(MagicMock(), "dossiers", 7, deleted_since=deleted_since)

        get_deleted.assert_called_once_with(7, deleted_since=requested)


class TestMarkDeletedInGrist:
    """Tests unitaires pour _mark_deleted_in_grist"""

    def setup_method(self):
        self.client = MagicMock()

    def _mock_patch(self, status=200):
        response = MagicMock()
        response.status_code = status
        response.text = "err"
        return response

    @pytest.mark.parametrize(
        "definitive, state",
        [(False, DELETION_STATE_TRASH), (True, DELETION_STATE_DEFINITIVE)],
    )
    def test_patches_matching_records(self, definitive, state):
        """PATCH des records correspondants avec état, date et raison"""
        self.client.patch_records.return_value = self._mock_patch()
        grist_dict = {"123": 45}
        deleted_dossiers = [
            {
                "number": 123,
                "dateSupression": "2024-01-01",
                "reason": "supprimé",
                "definitive": definitive,
            }
        ]
        result = _mark_deleted_in_grist(
            self.client,
            "dossiers",
            grist_dict,
            deleted_dossiers,
        )
        assert result == 1
        assert self.client.patch_records.call_args.args[0] == "dossiers"
        assert self.client.patch_records.call_args.args[1] == [
            {
                "id": 45,
                "fields": {
                    DELETED_COLUMN_ID: True,
                    DELETION_STATE_COLUMN_ID: state,
                    DELETION_DATE_COLUMN_ID: "2024-01-01",
                    DELETION_REASON_COLUMN_ID: "supprimé",
                },
            }
        ]

    def test_skips_unknown_numbers(self):
        """numéro inconnu dans grist_dict -> 0, pas de PATCH"""
        grist_dict = {}
        deleted_dossiers = [{"number": 123}]
        result = _mark_deleted_in_grist(
            self.client,
            "dossiers",
            grist_dict,
            deleted_dossiers,
        )
        assert result == 0
        self.client.patch_records.assert_not_called()

    def test_patch_error_raises(self):
        """PATCH en échec -> RuntimeError (et non 0, confondu avec « rien à
        marquer » : le repère deleted_since avancerait)"""
        self.client.patch_records.return_value = self._mock_patch(status=500)
        grist_dict = {"123": 45}
        deleted_dossiers = [{"number": 123, "definitive": True}]
        with pytest.raises(RuntimeError, match="PATCH Grist en échec"):
            _mark_deleted_in_grist(
                self.client,
                "dossiers",
                grist_dict,
                deleted_dossiers,
            )
