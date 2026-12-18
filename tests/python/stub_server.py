"""Serveur bouchonné de l'API, pour les tests e2e du front (front/e2e).

Lance l'application Flask avec le bouchon de tests/python/stub_api.py :
les vues des routes /api/ répondent 200 (routage réel, sans base ni API externes).

    STUB_PORT=5055 python tests/python/stub_server.py
"""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

# .env local s'il existe, puis valeurs bidons pour les environnements sans .env
# (CI) : l'import de `app` exige ces variables (voir utils/constants.py).
# Mêmes valeurs bidons que tests/python/conftest.py.
load_dotenv(ROOT / ".env")
for _key, _value in {
    "DATABASE_URL": "postgresql://invalid-url-used-only-for-mocks-tests",
    "ENCRYPTION_KEY": "test-encryption-key-for-tests-32bytes",
    "HELP_LINK_FAQ": "#",
    "HELP_LINK_DN_TOKEN_API": "#",
    "HELP_LINK_GRIST_API_KEY": "#",
    "GRIST_BASE_URL_WHITELIST": "localhost,127.0.0.1",
}.items():
    os.environ.setdefault(_key, _value)

from app import app  # noqa: E402  (après sys.path et l'env)
from tests.python.stub_api import register_stub  # noqa: E402

register_stub(app)

if __name__ == "__main__":
    port = int(os.getenv("STUB_PORT", "5055"))
    print(f"Serveur bouchonné sur http://127.0.0.1:{port}")
    app.run(host="127.0.0.1", port=port)
