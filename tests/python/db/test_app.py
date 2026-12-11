import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from flask import g

from database.models import OtpConfiguration, SyncLog

PARIS = ZoneInfo("Europe/Paris")


@pytest.fixture
def app_module():
    """
    Application, importée au moment du test (et non à la collecte) : elle
    initialise alors le schéma sur la base de test.
    """
    import app

    return app


def _add_config(db_session) -> int:
    otp_config = OtpConfiguration(grist_user_id="userA", grist_doc_id="docA")
    db_session.add(otp_config)
    db_session.flush()
    return otp_config.id


class TestApiSyncLogLatestByDemarche:
    """GET /api/sync/latest/by-demarche : requête sur la table sync_logs réelle"""

    def _latest_syncs(self, app_module, monkeypatch, otp_config_ids):
        monkeypatch.setattr(
            app_module.config_manager,
            "load_config",
            lambda grist_user_id, grist_doc_id: [
                {"otp_config_id": otp_config_id, "demarche_number": str(otp_config_id)}
                for otp_config_id in otp_config_ids
            ],
        )
        from api.sync import latest_by_demarche

        with app_module.app.test_request_context("/api/sync/latest/by-demarche"):
            g.widget_identity = {"userId": "userA", "docId": "docA"}
            response = latest_by_demarche()

        return {
            sync["otp_config_id"]: sync for sync in json.loads(response.data)["syncs"]
        }

    def test_returns_the_latest_sync_of_each_config(
        self, app_module, monkeypatch, db_session
    ):
        first_id = _add_config(db_session)
        second_id = _add_config(db_session)
        db_session.add_all(
            [
                SyncLog(otp_config_id=first_id, status="error", auto=True),
                SyncLog(
                    otp_config_id=first_id,
                    status="success",
                    auto=False,
                    success_count=14,
                    error_count=0,
                    message="Synchronisation terminée",
                    timestamp=datetime(2026, 11, 2, 13, 41, tzinfo=timezone.utc),
                ),
                SyncLog(otp_config_id=second_id, status="error", auto=True),
            ]
        )
        db_session.commit()

        latest = self._latest_syncs(app_module, monkeypatch, [first_id, second_id])

        assert latest[first_id] == {
            "otp_config_id": first_id,
            "demarche_number": str(first_id),
            "timestamp": "2026-11-02T14:41:00",
            "status": "success",
            "success_count": 14,
            "error_count": 0,
            "message": "Synchronisation terminée",
            "auto": False,
        }
        assert latest[second_id]["status"] == "error"
        assert latest[second_id]["auto"] is True

    def test_returns_paris_time_of_sync_finished_after_midnight(
        self, app_module, monkeypatch, db_session
    ):
        # Synchro programmée à 00:00 (Paris), finie à 00:00:10 : 23:00:10 UTC la veille
        otp_config_id = _add_config(db_session)
        db_session.add(
            SyncLog(
                otp_config_id=otp_config_id,
                status="success",
                auto=True,
                timestamp=datetime(2026, 11, 17, 23, 0, 10, tzinfo=timezone.utc),
            )
        )
        db_session.commit()

        latest = self._latest_syncs(app_module, monkeypatch, [otp_config_id])

        assert latest[otp_config_id]["timestamp"] == "2026-11-18T00:00:10"

    def test_sync_without_explicit_time_is_dated_now(
        self, app_module, monkeypatch, db_session
    ):
        otp_config_id = _add_config(db_session)
        db_session.add(SyncLog(otp_config_id=otp_config_id, status="success"))
        db_session.commit()

        latest = self._latest_syncs(app_module, monkeypatch, [otp_config_id])

        timestamp = datetime.fromisoformat(latest[otp_config_id]["timestamp"])
        now = datetime.now(PARIS).replace(tzinfo=None)
        assert abs(now - timestamp) < timedelta(minutes=1)

    def test_ignores_configs_never_synced_or_of_others(
        self, app_module, monkeypatch, db_session
    ):
        synced_id = _add_config(db_session)
        never_synced_id = _add_config(db_session)
        other_id = _add_config(db_session)
        db_session.add_all(
            [
                SyncLog(otp_config_id=synced_id, status="success"),
                SyncLog(otp_config_id=other_id, status="success"),
            ]
        )
        db_session.commit()

        latest = self._latest_syncs(
            app_module, monkeypatch, [synced_id, never_synced_id]
        )

        assert set(latest) == {synced_id}

    def test_returns_nothing_without_saved_config(
        self, app_module, monkeypatch, db_session
    ):
        assert self._latest_syncs(app_module, monkeypatch, []) == {}


class TestApiSyncLatestByDocument:
    """GET /api/sync/latest/by-document : dernière synchro de chaque démarche du
    document, requête sur la table sync_logs réelle, sans configuration sauvegardée."""

    def _latest_by_document(self, app_module):
        from api.sync import latest_by_document

        with app_module.app.test_request_context("/api/sync/latest/by-document"):
            g.widget_identity = {"userId": "userA", "docId": "docA"}
            response = latest_by_document()

        return json.loads(response.data)["syncs"]

    def test_returns_the_latest_sync_of_each_demarche_of_the_document(
        self, app_module, db_session
    ):
        db_session.add_all(
            [
                SyncLog(
                    grist_doc_id="docA",
                    grist_user_id="userA",
                    demarche_number="111",
                    status="error",
                    auto=True,
                ),
                SyncLog(
                    grist_doc_id="docA",
                    grist_user_id="userA",
                    demarche_number="111",
                    status="success",
                    auto=False,
                    success_count=14,
                    error_count=0,
                    message="Synchronisation terminée",
                    timestamp=datetime(2026, 11, 2, 13, 41, tzinfo=timezone.utc),
                ),
                # Synchro d'un autre utilisateur du même document, sans config
                SyncLog(
                    grist_doc_id="docA",
                    grist_user_id="userB",
                    demarche_number="222",
                    status="success",
                    auto=True,
                ),
                # Synchro d'un autre document : ignorée
                SyncLog(
                    grist_doc_id="docB",
                    grist_user_id="userA",
                    demarche_number="999",
                    status="success",
                ),
            ]
        )
        db_session.commit()

        syncs = self._latest_by_document(app_module)

        assert [sync["demarche_number"] for sync in syncs] == ["111", "222"]
        assert syncs[0] == {
            "demarche_number": "111",
            "timestamp": "2026-11-02T14:41:00",
            "status": "success",
            "success_count": 14,
            "error_count": 0,
            "message": "Synchronisation terminée",
            "auto": False,
        }
        assert syncs[1]["status"] == "success"
        assert syncs[1]["auto"] is True

    def test_ignores_syncs_of_other_documents(self, app_module, db_session):
        db_session.add(
            SyncLog(
                grist_doc_id="docB",
                grist_user_id="userA",
                demarche_number="999",
                status="success",
            )
        )
        db_session.commit()

        assert self._latest_by_document(app_module) == []

    def test_returns_paris_time_of_sync_finished_after_midnight(
        self, app_module, db_session
    ):
        # Synchro finie à 00:00:10 (Paris) : 23:00:10 UTC la veille
        db_session.add(
            SyncLog(
                grist_doc_id="docA",
                grist_user_id="userA",
                demarche_number="111",
                status="success",
                timestamp=datetime(2026, 11, 17, 23, 0, 10, tzinfo=timezone.utc),
            )
        )
        db_session.commit()

        syncs = self._latest_by_document(app_module)

        assert syncs[0]["timestamp"] == "2026-11-18T00:00:10"
