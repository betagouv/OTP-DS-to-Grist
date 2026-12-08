from security.widget_auth import request_authorized_config


def test_request_authorized_config_reads_g(monkeypatch):
    """La config autorisée et l'identifiant demandé sont lus depuis flask.g."""
    config = {"otp_config_id": 7}
    monkeypatch.setattr(
        "security.widget_auth.g",
        {"authorized_config": config, "requested_config_id": 7},
    )

    assert request_authorized_config() == (config, 7)


def test_request_authorized_config_without_any_id(monkeypatch):
    """Aucun identifiant demandé : (None, None), la route répond 400."""
    monkeypatch.setattr(
        "security.widget_auth.g",
        {"authorized_config": None, "requested_config_id": None},
    )

    assert request_authorized_config() == (None, None)


def test_request_authorized_config_with_unknown_id(monkeypatch):
    """Identifiant demandé mais aucune config chargée : (None, id), pour le 404."""
    monkeypatch.setattr(
        "security.widget_auth.g",
        {"authorized_config": None, "requested_config_id": 999},
    )

    assert request_authorized_config() == (None, 999)
