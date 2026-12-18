"""Mode bouchon de l'API, pour les tests : les vues des routes /api/ de
l'application réelle sont enveloppées par le décorateur `stubbed`.

Le routage Flask (url_map) reste celui de l'application : une route renommée
ou supprimée côté back produit un vrai 404. Seuls les corps des vues sont
remplacés par une 200 JSON générique, sans base ni appels externes.

Utilisé par tests/python/stub_server.py (serveur bouchonné pour les tests e2e du
front, front/e2e) et par tests/python/integration/test_stub_api.py.
"""

from flask import Flask, jsonify


def stubbed(view):
    """Décorateur bouchon : conserve la route réelle, remplace le corps par une 200."""

    def wrapper(*args, **kwargs):
        return jsonify({"success": True, "stub": True}), 200

    wrapper.__name__ = getattr(view, "__name__", "stubbed")
    return wrapper


def register_stub(app: Flask) -> None:
    """Bouchonne toutes les vues /api/ de l'app (routage réel conservé) et
    supprime les hooks before_request (authentification court-circuitée)."""
    app.before_request_funcs[None] = []
    for rule in app.url_map.iter_rules():
        if rule.rule.startswith("/api/"):
            app.view_functions[rule.endpoint] = stubbed(app.view_functions[rule.endpoint])
