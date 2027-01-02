import pytest

from dn.webhook_reception import forced_status, refusal_reason
from dn.webhook_signature import sign

SECRET = "whsec_AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8="
OTHER_SECRET = "whsec_" + "B" * 44
DELIVERY_ID = "msg_1_10_12"
TIMESTAMP = "1764680000"
NOW = float(TIMESTAMP) + 30
BODY = b'{"webhook_id":"V2ViaG9vay0x","procedure_number":161125,"events":[]}'


def _headers(secret: str = SECRET, timestamp: str = TIMESTAMP) -> dict[str, str]:
    return {
        "webhook-id": DELIVERY_ID,
        "webhook-timestamp": timestamp,
        "webhook-signature": sign(secret, DELIVERY_ID, timestamp, BODY),
    }


class TestRefusalReason:
    def test_accepts_authentic_notification(self):
        reason = refusal_reason(_headers(), BODY, {"actuel": SECRET}, now=NOW)
        assert reason is None

    def test_accepts_previous_secret_during_rotation(self):
        secrets = {"actuel": OTHER_SECRET, "précédent": SECRET}
        assert refusal_reason(_headers(), BODY, secrets, now=NOW) is None

    @pytest.mark.parametrize(
        "missing", ["webhook-id", "webhook-timestamp", "webhook-signature"]
    )
    def test_refuses_missing_header(self, missing):
        headers = {k: v for k, v in _headers().items() if k != missing}

        reason = refusal_reason(headers, BODY, {"actuel": SECRET}, now=NOW)

        assert reason == f"en-têtes absents : {missing}"

    def test_refuses_old_timestamp(self):
        reason = refusal_reason(_headers(), BODY, {"actuel": SECRET}, now=NOW + 3600)
        assert reason == "horodatage hors délai"

    def test_refuses_wrong_secret(self):
        headers = _headers(secret=OTHER_SECRET)

        reason = refusal_reason(headers, BODY, {"actuel": SECRET}, now=NOW)

        assert reason == "signature invalide"

    def test_refuses_modified_body(self):
        reason = refusal_reason(_headers(), BODY + b" ", {"actuel": SECRET}, now=NOW)
        assert reason == "signature invalide"


class TestForcedStatus:
    @pytest.mark.parametrize(
        "raw, expected", [("500", 500), ("410", 410), ("429", 429)]
    )
    def test_error_codes(self, raw, expected):
        assert forced_status(raw) == expected

    @pytest.mark.parametrize("raw", ["", "abc", "200", "204", "302", "600"])
    def test_ignores_other_values(self, raw):
        assert forced_status(raw) is None
