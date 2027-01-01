"""
Tests unitaires pour app.py — fonctions vite_asset et _version_info
"""

import json
from unittest.mock import patch
from pathlib import Path

import pytest
from app import _version_info, vite_asset


class TestViteAsset:
    """Tests pour la fonction vite_asset"""

    def test_debug_mode_default_entry(self, monkeypatch):
        """Mode DEBUG (FLASK_DEBUG=True) : entry par défaut, serveur Vite"""
        monkeypatch.setenv("FLASK_DEBUG", "True")
        result = vite_asset()
        assert result == {
            "js": "http://localhost:5173/src/main.js",
            "css": None
        }

    def test_debug_mode_custom_entry(self, monkeypatch):
        """Mode DEBUG : entry personnalisée"""
        monkeypatch.setenv("FLASK_DEBUG", "True")
        result = vite_asset("src/other.js")
        assert result == {
            "js": "http://localhost:5173/src/other.js",
            "css": None,
        }

    def test_debug_mode_custom_origin(self, monkeypatch):
        """Mode DEBUG : origine du serveur de dev lue dans VITE_DEV_ORIGIN"""
        monkeypatch.setenv("FLASK_DEBUG", "True")
        with patch("app.VITE_DEV_ORIGIN", "http://vite.test:4242"):
            result = vite_asset()
        assert result == {
            "js": "http://vite.test:4242/src/main.js",
            "css": None,
        }

    @patch("app.url_for")
    def test_production_with_css(self, mock_url_for, monkeypatch):
        """Mode production (FLASK_DEBUG absent) avec CSS dans le manifest"""
        monkeypatch.delenv("FLASK_DEBUG", raising=False)
        mock_url_for.side_effect = lambda _, filename: f"/{filename}"
        manifest = {
            "src/main.js": {
                "file": "assets/main-DAw_rkyR.js",
                "css": ["assets/main-Cc52_ki1.css"],
            }
        }
        with patch.object(
            Path,
            "read_text",
            return_value=json.dumps(manifest)
        ):
            result = vite_asset()

        assert result == {
            "js": "/dist/assets/main-DAw_rkyR.js",
            "css": "/dist/assets/main-Cc52_ki1.css",
        }

    @patch("app.url_for")
    def test_production_without_css(self, mock_url_for, monkeypatch):
        """Mode production (FLASK_DEBUG=False explicite) sans CSS dans le manifest"""
        monkeypatch.setenv("FLASK_DEBUG", "False")
        mock_url_for.side_effect = lambda _, filename: f"/{filename}"
        manifest = {
            "src/main.js": {
                "file": "assets/main-DAw_rkyR.js",
                "css": [],
            }
        }
        with patch.object(
            Path,
            "read_text",
            return_value=json.dumps(manifest)
        ):
            result = vite_asset()

        assert result == {
            "js": "/dist/assets/main-DAw_rkyR.js",
            "css": None,
        }

    @patch("app.url_for")
    def test_production_missing_entry(self, _, monkeypatch):
        """Mode production : entry absente du manifest → KeyError"""
        monkeypatch.delenv("FLASK_DEBUG", raising=False)
        manifest = {"src/main.js": {"file": "assets/main.js"}}
        with patch.object(
            Path,
            "read_text",
            return_value=json.dumps(manifest)
        ):
            with pytest.raises(KeyError):
                vite_asset("src/nonexistent.js")


class TestVersionInfo:
    def test_release_url_pointe_sur_l_entree_du_changelog(self, monkeypatch):
        # Sans mock du fichier : vérifie aussi que CHANGELOG_PATH est correct
        monkeypatch.setenv("APP_VERSION", "0.8")

        release_url = _version_info()["release_url"]

        assert release_url.endswith("CHANGELOG.md#080-2026-07-10")
