import pytest

from dn.exceptions import WebhookSecretInvalidError
from dn.webhook_signature import (
    TIMESTAMP_TOLERANCE_SECONDS,
    is_recent,
    matching_secret,
    sign,
)

# Vecteur de référence vérifié avec la bibliothèque officielle standardwebhooks
SECRET = "whsec_AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8="
OTHER_SECRET = "whsec_" + "B" * 44
DELIVERY_ID = "msg_42_1001_1003"
TIMESTAMP = "1764680000"
BODY = (
    b'{"webhook_id":"V2ViaG9vay00Mg==","procedure_number":12345,"events":['
    b'{"sequence":1001,"type":"application_submitted","application_number":987654,'
    b'"timestamp":"2026-12-02T16:40:00+01:00"},'
    b'{"sequence":1003,"type":"label_added","application_number":987654,'
    b'"timestamp":"2026-12-02T16:40:02+01:00"}]}'
)
SIGNATURE = "v1,j9vvGTGGAlp/eRcHWzPM6g6I+2anerBbZ9NnPZJdGvk="


class TestSign:
    def test_matches_reference_vector(self):
        assert sign(SECRET, DELIVERY_ID, TIMESTAMP, BODY) == SIGNATURE

    def test_accepts_secret_without_prefix(self):
        bare = SECRET.removeprefix("whsec_")
        assert sign(bare, DELIVERY_ID, TIMESTAMP, BODY) == SIGNATURE

    def test_rejects_unreadable_secret(self):
        with pytest.raises(WebhookSecretInvalidError, match="base64 invalide"):
            sign("whsec_pas du base64 !", DELIVERY_ID, TIMESTAMP, BODY)


class TestMatchingSecret:
    def test_returns_name_of_valid_secret(self):
        result = matching_secret(
            {"current": SECRET}, DELIVERY_ID, TIMESTAMP, BODY, SIGNATURE
        )
        assert result == "current"

    def test_accepts_one_of_several_signatures(self):
        header = f"v1,AAAA {SIGNATURE}"
        result = matching_secret(
            {"current": SECRET}, DELIVERY_ID, TIMESTAMP, BODY, header
        )
        assert result == "current"

    def test_accepts_previous_secret_during_rotation(self):
        secrets = {"current": OTHER_SECRET, "previous": SECRET}
        result = matching_secret(secrets, DELIVERY_ID, TIMESTAMP, BODY, SIGNATURE)
        assert result == "previous"

    def test_ignores_empty_secret(self):
        secrets = {"current": "", "previous": SECRET}
        result = matching_secret(secrets, DELIVERY_ID, TIMESTAMP, BODY, SIGNATURE)
        assert result == "previous"

    def test_rejects_modified_body(self):
        result = matching_secret(
            {"current": SECRET}, DELIVERY_ID, TIMESTAMP, BODY + b" ", SIGNATURE
        )
        assert result is None

    def test_rejects_other_delivery_id(self):
        result = matching_secret(
            {"current": SECRET}, "msg_autre", TIMESTAMP, BODY, SIGNATURE
        )
        assert result is None

    def test_rejects_wrong_secret(self):
        result = matching_secret(
            {"current": OTHER_SECRET}, DELIVERY_ID, TIMESTAMP, BODY, SIGNATURE
        )
        assert result is None

    @pytest.mark.parametrize("header", [None, "", "   "])
    def test_rejects_missing_signature(self, header):
        result = matching_secret(
            {"current": SECRET}, DELIVERY_ID, TIMESTAMP, BODY, header
        )
        assert result is None


class TestIsRecent:
    def test_accepts_timestamp_within_tolerance(self):
        now = int(TIMESTAMP) + TIMESTAMP_TOLERANCE_SECONDS
        assert is_recent(TIMESTAMP, now=now)

    def test_rejects_timestamp_too_old(self):
        now = int(TIMESTAMP) + TIMESTAMP_TOLERANCE_SECONDS + 1
        assert not is_recent(TIMESTAMP, now=now)

    def test_rejects_timestamp_too_far_in_future(self):
        now = int(TIMESTAMP) - TIMESTAMP_TOLERANCE_SECONDS - 1
        assert not is_recent(TIMESTAMP, now=now)

    @pytest.mark.parametrize("timestamp", [None, "", "abc"])
    def test_rejects_unreadable_timestamp(self, timestamp):
        assert not is_recent(timestamp, now=0)
