"""Mode bouchon (tests/python/stub_api.py) : le routage réel de l'application
doit répondre 200 sur chaque route /api/, et 404 sur un chemin inconnu."""

import pytest
from flask import Flask

from api.config import config_routes
from api.sync import sync_routes
from tests.python.stub_api import register_stub


def _api_routes(app) -> set[tuple[str, str]]:
    """Couples (verbe, chemin) exposés sous /api/ par l'application."""
    return {
        (method, rule.rule)
        for rule in app.url_map.iter_rules()
        if rule.rule.startswith("/api/")
        for method in rule.methods - {"HEAD", "OPTIONS"}
    }


@pytest.fixture
def stub_client():
    """Application réelle (blueprints enregistrés), avec les vues bouchonnées."""
    app = Flask(__name__)
    app.register_blueprint(config_routes)
    app.register_blueprint(sync_routes)
    register_stub(app)
    app.config["TESTING"] = True

    return app.test_client()


class TestStubApi:
    def test_every_api_route_answers_200_without_token(self, stub_client):
        """Chaque route /api/ de l'url_map répond 200 (vues bouchonnées, auth coupée)."""
        for method, path in _api_routes(stub_client.application):
            response = stub_client.open(path, method=method)

            assert response.status_code == 200, f"{method} {path}"
            assert response.get_json() == {"success": True, "stub": True}

    def test_unknown_api_path_is_404_from_real_routing(self, stub_client):
        """Un chemin /api/ inconnu est un vrai 404 du routage Flask."""
        assert stub_client.get("/api/inexistant").status_code == 404
