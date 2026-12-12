from unittest.mock import MagicMock

import pytest

from grist.tables import (
    DELETED_COLUMN_ID,
    DELETION_DATE_COLUMN_ID,
    DELETION_REASON_COLUMN_ID,
)
from sync.tasks.deleted_dossiers import _mark_deleted_in_grist


class TestMarkDeletedInGrist:
    """Tests unitaires pour _mark_deleted_in_grist"""

    def setup_method(self):
        self.client = MagicMock()

    def _mock_patch(self, status=200):
        response = MagicMock()
        response.status_code = status
        response.text = "err"
        return response

    def test_patches_matching_records(self):
        """PATCH des records correspondants avec date et raison"""
        self.client.patch_records.return_value = self._mock_patch()
        grist_dict = {"123": 45}
        deleted_dossiers = [
            {"number": 123, "dateSupression": "2024-01-01", "reason": "supprimé"}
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
        deleted_dossiers = [{"number": 123}]
        with pytest.raises(RuntimeError, match="PATCH Grist en échec"):
            _mark_deleted_in_grist(
                self.client,
                "dossiers",
                grist_dict,
                deleted_dossiers,
            )
