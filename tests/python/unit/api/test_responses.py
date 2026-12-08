from api.responses import missing_config_response


def test_missing_config_response_returns_404_when_id_requested(monkeypatch):
    """Un identifiant demandé mais introuvable produit un 404."""
    monkeypatch.setattr(
        "api.responses.config_not_found_response",
        lambda otp_config_id: ("not-found", 404),
    )

    assert missing_config_response(999, "otp_config_id is required") == ("not-found", 404)


def test_missing_config_response_returns_400_without_id(monkeypatch):
    """Aucun identifiant demandé produit le 400 de la route appelante."""
    monkeypatch.setattr(
        "api.responses.error_response", lambda message, status: (message, status)
    )

    assert missing_config_response(None, "otp_config_id is required") == (
        "otp_config_id is required",
        400,
    )
