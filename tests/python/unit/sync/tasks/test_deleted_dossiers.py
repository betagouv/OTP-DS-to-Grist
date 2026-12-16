from unittest.mock import MagicMock, patch

import pytest

from grist.client import GristReadError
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

    @staticmethod
    def _client(**deletion_fields):
        """Client Grist dont la table dossiers contient le seul dossier 123."""
        client = MagicMock()
        client.get_records.return_value = MagicMock(
            status_code=200,
            json=lambda: {
                "records": [
                    {"id": 45, "fields": {"dossier_number": 123, **deletion_fields}}
                ]
            },
        )
        client.patch_records.return_value = MagicMock(status_code=200)
        return client

    @pytest.mark.parametrize(
        "changed, newly_marked",
        [
            ({}, 0),
            ({DELETED_COLUMN_ID: False}, 1),
            ({DELETION_STATE_COLUMN_ID: DELETION_STATE_DEFINITIVE}, 1),
            ({DELETION_DATE_COLUMN_ID: 1704103200 - 60}, 1),
            ({DELETION_REASON_COLUMN_ID: "expired"}, 1),
        ],
        ids=["identique", "non marqué", "autre état", "autre date", "autre raison"],
    )
    @patch("sync.tasks.deleted_dossiers.get_deleted_dossiers")
    def test_only_changed_dossiers_are_written_and_counted(
        self, get_deleted, changed, newly_marked
    ):
        """DN renvoie la corbeille entière à chaque synchro : un dossier déjà
        marqué à l'identique n'est ni réécrit ni compté, sinon chaque synchro
        annoncerait de nouvelles suppressions. Grist renvoie les dates en
        secondes, DN en ISO 8601 avec fuseau."""
        get_deleted.return_value = [
            {
                "number": 123,
                "dateSupression": "2024-01-01T11:00:00+01:00",
                "reason": "user_request",
                "definitive": False,
            }
        ]
        already_marked = {
            DELETED_COLUMN_ID: True,
            DELETION_STATE_COLUMN_ID: DELETION_STATE_TRASH,
            DELETION_DATE_COLUMN_ID: 1704103200,
            DELETION_REASON_COLUMN_ID: "user_request",
        }
        client = self._client(**{**already_marked, **changed})

        result = check_deleted_dossiers(client, "dossiers", 7)

        assert result["newly_marked"] == newly_marked
        assert client.patch_records.call_count == newly_marked

    @patch(
        "sync.tasks.deleted_dossiers.get_deleted_dossiers",
        return_value=[{"number": 123}],
    )
    def test_unreadable_table_raises(self, _get_deleted):
        """Table dossiers illisible -> exception : le repère ne doit pas avancer."""
        client = MagicMock()
        client.get_records.return_value = MagicMock(status_code=500, text="err")

        with pytest.raises(GristReadError):
            check_deleted_dossiers(client, "dossiers", 7)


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
        existing_records = {"123": {"id": 45, "fields": {}}}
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
            existing_records,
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
        """numéro inconnu dans existing_records -> 0, pas de PATCH"""
        existing_records = {}
        deleted_dossiers = [{"number": 123}]
        result = _mark_deleted_in_grist(
            self.client,
            "dossiers",
            existing_records,
            deleted_dossiers,
        )
        assert result == 0
        self.client.patch_records.assert_not_called()

    def test_patch_error_raises(self):
        """PATCH en échec -> RuntimeError (et non 0, confondu avec « rien à
        marquer » : le repère deleted_since avancerait)"""
        self.client.patch_records.return_value = self._mock_patch(status=500)
        existing_records = {"123": {"id": 45, "fields": {}}}
        deleted_dossiers = [{"number": 123, "definitive": True}]
        with pytest.raises(RuntimeError, match="PATCH Grist en échec"):
            _mark_deleted_in_grist(
                self.client,
                "dossiers",
                existing_records,
                deleted_dossiers,
            )
