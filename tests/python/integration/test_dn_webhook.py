import time

import pytest
from sqlalchemy.exc import OperationalError

import api.webhooks as webhooks_module
import app as app_module
from dn.webhook_reception import MAX_BODY_BYTES
from dn.webhook_signature import sign

SECRET = "whsec_AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8="
OTHER_SECRET = "whsec_" + "B" * 44
URL = "/api/webhooks/dn"
DELIVERY_ID = "msg_1_10_12"
BODY = b'{"webhook_id":"V2ViaG9vay0x","procedure_number":161125,"events":[]}'
DN_IP = "198.51.100.20"


class FakeDeliveries:
    """Remplace l'enregistrement en base des notifications."""

    def __init__(self):
        self.recorded = []
        self.error = None

    def record(self, **delivery):
        if self.error is not None:
            raise self.error
        self.recorded.append(delivery)


class FakeBlocklistStore:
    """Bannissements en mémoire : aucun accès à la base."""

    def __init__(self):
        self.banned = set()

    def is_banned(self, ip):
        return ip in self.banned

    def apply_ban(self, ip):
        self.banned.add(ip)


@pytest.fixture
def deliveries(monkeypatch):
    fake = FakeDeliveries()
    monkeypatch.setattr(webhooks_module, "webhook_deliveries", fake)
    monkeypatch.setattr(webhooks_module, "DN_WEBHOOK_SECRET", SECRET)
    monkeypatch.setattr(webhooks_module, "DN_WEBHOOK_PREVIOUS_SECRET", "")
    monkeypatch.setattr(webhooks_module, "DN_WEBHOOK_FORCED_STATUS", "")

    return fake


@pytest.fixture
def blocklist(monkeypatch):
    store = FakeBlocklistStore()
    monkeypatch.setattr(app_module, "ip_blocklist_store", store)
    monkeypatch.setattr(app_module, "ip_blocklist_whitelist", ())
    monkeypatch.setattr(app_module, "ip_blocklist_hits", {})

    return store


@pytest.fixture
def dn(client, blocklist):
    """Client sans jeton widget, comme les serveurs de DN."""
    client.anonymous = True

    return client


def _post(client, body=BODY, secret=SECRET, timestamp=None, headers=None):
    timestamp = timestamp or str(int(time.time()))
    all_headers = {
        "Content-Type": "application/json",
        "X-Real-IP": DN_IP,
        "webhook-id": DELIVERY_ID,
        "webhook-timestamp": timestamp,
        "webhook-signature": sign(secret, DELIVERY_ID, timestamp, body),
        **(headers or {}),
    }

    return client.post(URL, data=body, headers=all_headers)


class TestApiDnWebhook:
    def test_disabled_without_secret(self, dn, deliveries, monkeypatch):
        monkeypatch.setattr(webhooks_module, "DN_WEBHOOK_SECRET", "")

        response = _post(dn)

        assert response.status_code == 404
        assert deliveries.recorded == []

    def test_records_authentic_notification_without_widget_token(self, dn, deliveries):
        timestamp = str(int(time.time()))

        response = _post(dn, timestamp=timestamp)

        assert response.status_code == 204
        assert deliveries.recorded == [
            {
                "delivery_id": DELIVERY_ID,
                "timestamp": timestamp,
                "signature": sign(SECRET, DELIVERY_ID, timestamp, BODY),
                "body": BODY.decode(),
            }
        ]

    def test_accepts_previous_secret(self, dn, deliveries, monkeypatch):
        monkeypatch.setattr(webhooks_module, "DN_WEBHOOK_SECRET", OTHER_SECRET)
        monkeypatch.setattr(webhooks_module, "DN_WEBHOOK_PREVIOUS_SECRET", SECRET)

        assert _post(dn).status_code == 204

    def test_refuses_invalid_signature(self, dn, deliveries):
        response = _post(dn, secret=OTHER_SECRET)

        assert response.status_code == 401
        assert deliveries.recorded == []

    def test_refuses_old_timestamp(self, dn, deliveries):
        response = _post(dn, timestamp=str(int(time.time()) - 3600))

        assert response.status_code == 401
        assert deliveries.recorded == []

    def test_refuses_too_large_body(self, dn, deliveries):
        response = _post(dn, body=b"x" * (MAX_BODY_BYTES + 1))

        assert response.status_code == 413
        assert deliveries.recorded == []

    def test_forced_status_after_recording(self, dn, deliveries, monkeypatch):
        """Les tests de renvoi gardent la trace de chaque tentative de DN"""
        monkeypatch.setattr(webhooks_module, "DN_WEBHOOK_FORCED_STATUS", "500")

        response = _post(dn)

        assert response.status_code == 500
        assert len(deliveries.recorded) == 1

    def test_database_error_returns_500(self, dn, deliveries):
        """DN renverra la notification : rien n'est perdu"""
        deliveries.error = OperationalError("INSERT", {}, Exception("base absente"))

        assert _post(dn).status_code == 500

    def test_unreadable_secret_returns_500(self, dn, deliveries, monkeypatch):
        """Secret mal configuré : DN renverra la notification une fois corrigé"""
        monkeypatch.setattr(
            webhooks_module, "DN_WEBHOOK_SECRET", "whsec_pas du base64 !"
        )

        assert _post(dn).status_code == 500
        assert deliveries.recorded == []

    def test_refusals_never_ban_dn(self, dn, deliveries, blocklist):
        for _ in range(5):
            assert _post(dn, secret=OTHER_SECRET).status_code == 401

        assert blocklist.banned == set()
        assert _post(dn).status_code == 204
