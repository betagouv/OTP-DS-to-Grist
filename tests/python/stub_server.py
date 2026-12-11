"""Serveur bouchonné de l'API, pour les tests e2e du front (front/e2e).

Lance l'application Flask avec le bouchon de tests/python/stub_api.py :
les vues des routes /api/ répondent 200 (routage réel, sans base ni API externes).

    STUB_PORT=5055 python tests/python/stub_server.py
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app import app  # noqa: E402  (après sys.path)
from tests.python.stub_api import register_stub  # noqa: E402

register_stub(app)

if __name__ == "__main__":
    port = int(os.getenv("STUB_PORT", "5055"))
    print(f"Serveur bouchonné sur http://127.0.0.1:{port}")
    app.run(host="127.0.0.1", port=port)
