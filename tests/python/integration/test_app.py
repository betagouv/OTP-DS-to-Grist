import json
import logging
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

import pytest
import requests

import app as app_module
from app import sync_manager
from configuration.config_manager import ConfigManager
from configuration.exceptions import ConfigIncompleteError, ConfigNotFoundError
from dn.exceptions import DemarcheNoAccessError, DnUnavailableError
from grist.client import GristClient
from grist.exceptions import (
    GristBaseUrlImmutableError,
    GristBaseUrlNotAllowedError,
    GristKeyInsufficientAccessError,
    GristKeyNoAccessError,
    GristUnavailableError,
    ServiceAccountsNotEnabledError,
)
from grist.service_account import ResolvedGristKey
from security.exceptions import WidgetTokenInvalidError, WidgetTokenUnavailableError
from utils.exceptions import OTPExternalAPIError
from sync.scheduled_sync import DAILY_SYNC_JOB_ID
from sync.exceptions import DocumentSyncBusyError, TooManySyncsError
from tests.python.integration.conftest import DEFAULT_IDENTITY, FAKE_VITE_JS


def _inline_enqueue(otp_config_id, grist_doc_id, fn):
    """Enfilement synchrone pour les tests : exécute l'étape immédiatement."""
    fn()
    return f"fake_step_config_{otp_config_id}"


class TestEndpoints:
    """Tests d'intégration pour les endpoints Flask"""

    def test_index_route(self, client):
        """Test de la route d'accueil"""
        response = client.get("/")
        assert response.status_code == 200
        assert b"One Trick Pony" in response.data

    def test_index_route_serves_vue_front(self, client):
        """L'accueil sert le front Vue : point de montage, bundle Vite et données injectées"""
        response = client.get("/")
        html = response.get_data(as_text=True)
        assert '<div id="app"></div>' in html
        assert FAKE_VITE_JS in html
        assert "window.HELP_LINKS" in html
        assert "window.APP_INFO" in html
        assert "window.ENV_NAME" in html

    def test_index_route_is_public(self, client):
        """L'accueil se charge sans jeton widget : le front Vue l'obtient ensuite"""
        client.anonymous = True
        response = client.get("/")
        assert response.status_code == 200

    def test_wip_route_redirects_to_index(self, client):
        """L'ancienne adresse du front Vue redirige temporairement vers l'accueil"""
        client.anonymous = True
        response = client.get("/wip")
        assert response.status_code == 302
        assert response.headers["Location"] == "/"

    def test_wip_route_logs_redirect(self, client, capsys):
        """Chaque passage par /wip laisse un log repérable en production"""
        client.get("/wip")
        assert "[REDIRECTION /wip]" in capsys.readouterr().out

    def test_execution_route_is_gone(self, client):
        """La route /execution n'existe plus : la page ne doit pas être visitable directement"""
        response = client.get("/execution")
        assert response.status_code == 404

    @patch.object(sync_manager, "start_sync")
    @patch.object(ConfigManager, "load_config_by_id")
    def test_api_start_sync_success(self, mock_load, mock_start, client):
        """Test de démarrage de synchronisation réussi"""
        mock_load.return_value = {
            "otp_config_id": 123,
            "ds_api_token": "token",
            "demarche_number": "123",
            "grist_api_key": "key",
            "grist_base_url": "https://grist.example.com/api",
            "grist_doc_id": "docA",
            "grist_user_id": "userA",
        }
        mock_start.return_value = "task_123"

        sync_data = {"filters": {}}

        response = client.post(
            "/api/sync?otp_config_id=123",
            data=json.dumps(sync_data),
            content_type="application/json",
        )

        assert response.status_code == 200
        data = json.loads(response.data)
        assert data["success"] is True
        assert data["task_id"] == "task_123"

    def test_api_config_post_missing_field(self, client):
        """Test de sauvegarde avec champ minimum manquant"""
        config_data = {
            "ds_api_token": "",  # Manquant
            "demarche_number": "123",
            # Champs manquants
        }

        response = client.post(
            "/api/config", data=json.dumps(config_data), content_type="application/json"
        )

        assert response.status_code == 400
        data = json.loads(response.data)
        assert data["success"] is False
        assert "requis" in data["message"]

    @patch.object(ConfigManager, "save_config")
    def test_api_config_post_without_grist_key_rejected(self, mock_save, client):
        """Création sans clé API Grist → 400 (la sauvegarde partielle est interdite)"""
        mock_save.side_effect = ConfigIncompleteError(["grist_api_key"])

        config_data = {
            "ds_api_token": "token123",
            "demarche_number": "12345",
            "grist_base_url": "https://grist.numerique.gouv.fr/api",
            "grist_doc_id": "doc123",
            "grist_user_id": "user456",
            # grist_api_key manquant
        }

        response = client.post(
            "/api/config", data=json.dumps(config_data), content_type="application/json"
        )

        assert response.status_code == 400
        data = json.loads(response.data)
        assert data["success"] is False
        assert data["message"] == "Le champ grist_api_key est requis"

    @patch.object(ConfigManager, "load_config_by_id")
    def test_api_config_update_config_not_found(self, mock_load, client):
        """Update avec un otp_config_id inexistant → 404"""
        mock_load.side_effect = ConfigNotFoundError("Configuration non trouvée (id=999)")

        response = client.post(
            "/api/config?otp_config_id=999",
            json={
                "grist_doc_id": "doc123",
                "grist_user_id": "user456",
            },
        )

        assert response.status_code == 404
        data = json.loads(response.data)
        assert data["success"] is False
        assert data["message"] == "Configuration non trouvée (id=999)"

    @patch.object(ConfigManager, "save_config")
    @patch.object(ConfigManager, "load_config_by_id")
    def test_api_config_update_row_missing_during_save(
        self, mock_load, mock_save, client
    ):
        """La config disparaît entre le load et le save → 404"""
        mock_load.return_value = {
            "grist_user_id": "userA",
            "grist_doc_id": "docA",
            "grist_base_url": "https://grist.test.com/api",
        }
        mock_save.side_effect = ConfigNotFoundError("Configuration non trouvée (id=7)")

        response = client.post(
            "/api/config?otp_config_id=7",
            json={
                "ds_api_token": "token123",
                "demarche_number": "12345",
                "grist_base_url": "https://grist.test.com/api",
                "grist_doc_id": "doc123",
                "grist_user_id": "user456",
                "grist_api_key": "key123",
            },
        )

        assert response.status_code == 404
        data = json.loads(response.data)
        assert data["success"] is False
        assert data["message"] == "Configuration non trouvée (id=7)"

    @patch.object(ConfigManager, "save_config")
    def test_api_config_post_normalizes_types(self, mock_save, client):
        """Vérifie que les types mixtes (int, bool) sont normalisés en str par le POST"""
        mock_save.return_value = 789

        config_data = {
            "ds_api_token": "token123",
            "demarche_number": 12345,
            "grist_base_url": "https://grist.test.com/api",
            "grist_doc_id": 67890,
            "grist_user_id": 999,
            "filter_date_start": 20230101,
            "filter_date_end": 20231231,
            "filter_statuses": 1,
            "filter_groups": 2,
        }

        response = client.post("/api/config", json=config_data)

        assert response.status_code == 200

        normalized = mock_save.call_args[0][0]
        assert isinstance(normalized["demarche_number"], str)
        assert normalized["demarche_number"] == "12345"
        assert isinstance(normalized["grist_doc_id"], str)
        assert normalized["grist_doc_id"] == "docA"
        assert isinstance(normalized["grist_user_id"], str)
        assert normalized["grist_user_id"] == "userA"
        assert isinstance(normalized["filter_date_start"], str)
        assert normalized["filter_date_start"] == "20230101"
        assert isinstance(normalized["filter_date_end"], str)
        assert normalized["filter_date_end"] == "20231231"
        assert isinstance(normalized["filter_statuses"], str)
        assert normalized["filter_statuses"] == "1"
        assert isinstance(normalized["filter_groups"], str)
        assert normalized["filter_groups"] == "2"
        assert isinstance(normalized["grist_base_url"], str)
        assert isinstance(normalized["ds_api_token"], str)
        assert isinstance(normalized["batch_size"], int)
        assert isinstance(normalized["max_workers"], int)
        assert isinstance(normalized["parallel"], bool)

    @patch.object(ConfigManager, "save_config")
    @patch("api.config.SessionLocal")
    def test_api_config_post_returns_id_from_save_config(
        self, mock_session, mock_save, client
    ):
        """La réponse porte l'id retourné par save_config, sans relecture SessionLocal"""
        mock_save.return_value = 789
        # Simule une autre config existante pour le même user/doc
        mock_otp = (
            mock_session.return_value.query.return_value.filter_by.return_value.first.return_value
        )
        mock_otp.id = 999

        config_data = {
            "ds_api_token": "token123",
            "demarche_number": "12345",
            "grist_base_url": "https://grist.numerique.gouv.fr/api",
            "grist_doc_id": "doc123",
            "grist_user_id": "user456",
            "grist_api_key": "key123",
        }

        response = client.post("/api/config", json=config_data)

        assert response.status_code == 200
        data = json.loads(response.data)
        assert data["otp_config_id"] == 789
        mock_session.assert_not_called()

    @patch.object(ConfigManager, "save_config")
    @patch.object(ConfigManager, "load_config_by_id")
    def test_api_config_update_base_url_unchanged_success(
        self, mock_load, mock_save, client
    ):
        """Update avec la même base URL → 200"""
        mock_load.return_value = {
            "grist_user_id": "userA",
            "grist_doc_id": "docA",
            "grist_base_url": "https://grist.test.com/api",
        }
        mock_save.return_value = 1

        response = client.post(
            "/api/config?otp_config_id=1",
            json={
                "ds_api_token": "token123",
                "demarche_number": "12345",
                "grist_base_url": "https://grist.test.com/api",
                "grist_doc_id": "doc123",
                "grist_user_id": "user456",
            },
        )

        assert response.status_code == 200
        data = json.loads(response.data)
        assert data["success"] is True

    @patch.object(ConfigManager, "save_config")
    @patch.object(ConfigManager, "load_config_by_id")
    def test_api_config_update_base_url_different_forbidden(
        self, mock_load, mock_save, client
    ):
        """Update avec une base URL différente → 403 immuable"""
        mock_load.return_value = {
            "grist_user_id": "userA",
            "grist_doc_id": "docA",
            "grist_base_url": "https://grist.test.com/api",
        }
        mock_save.side_effect = GristBaseUrlImmutableError(
            "L'URL de base Grist ne peut pas être modifiée"
        )

        response = client.post(
            "/api/config?otp_config_id=1",
            json={
                "ds_api_token": "token123",
                "demarche_number": "12345",
                "grist_base_url": "https://grist.numerique.gouv.fr/api",
                "grist_doc_id": "doc123",
                "grist_user_id": "user456",
            },
        )

        assert response.status_code == 403
        data = json.loads(response.data)
        assert data["success"] is False
        assert "ne peut pas être modifiée" in data["message"]

    @patch.object(ConfigManager, "save_config")
    @patch.object(ConfigManager, "load_config_by_id")
    def test_api_config_update_passes_query_id_to_save_config(
        self, mock_load, mock_save, client
    ):
        """L'identifiant de la query parvient à save_config : sans lui, une
        édition est traitée comme une création et exige les jetons."""
        mock_load.return_value = {
            "grist_user_id": "userA",
            "grist_doc_id": "docA",
            "grist_base_url": "https://grist.test.com/api",
        }
        mock_save.return_value = 1

        # Corps envoyé par le widget : les jetons déjà stockés restent vides
        response = client.post(
            "/api/config?otp_config_id=1",
            json={
                "ds_api_token": "",
                "demarche_number": "12345",
                "grist_base_url": "",
                "grist_api_key": "",
                "filter_statuses": "en_construction",
            },
        )

        assert response.status_code == 200
        assert mock_save.call_args[0][0]["otp_config_id"] == 1

    @patch.object(ConfigManager, "save_config")
    def test_api_config_insert_base_url_hors_liste_bad_request(
        self, mock_save, client
    ):
        """Création vers une instance hors liste blanche → 400"""
        mock_save.side_effect = GristBaseUrlNotAllowedError(
            "URL de base Grist non autorisée : grist.hors-liste.example"
        )

        response = client.post(
            "/api/config",
            json={
                "ds_api_token": "token123",
                "demarche_number": "12345",
                "grist_base_url": "https://grist.hors-liste.example/api",
                "grist_doc_id": "doc123",
                "grist_user_id": "user456",
            },
        )

        assert response.status_code == 400
        data = json.loads(response.data)
        assert data["success"] is False
        assert "grist.hors-liste.example" in data["message"]

    @patch("api.config.require_demarche_access")
    def test_api_test_connection_demarches(self, mock_test, client):
        """Test du endpoint de test de connexion Démarches"""
        mock_test.return_value = {"number": 123, "title": "Titre démarche"}

        test_data = {
            "type": "demarches",
            "api_token": "token",
            "demarche_number": "123",
        }

        response = client.post(
            "/api/config/test",
            data=json.dumps(test_data),
            content_type="application/json",
        )

        assert response.status_code == 200
        data = json.loads(response.data)
        assert data["success"] is True
        assert data["message"] == "Connexion réussie! Démarche trouvée: Titre démarche"
        assert data["title"] == "Titre démarche"

    @patch.object(ConfigManager, "load_config_by_id")
    @patch("api.config.require_demarche_access")
    def test_api_test_connection_demarches_with_otp_config_id(
        self, mock_test, mock_load, client
    ):
        """otp_config_id sans api_token → charge le token serveur"""
        mock_load.return_value = {
            "ds_api_token": "server-token",
            "grist_base_url": "https://grist.example.com/api",
            "grist_doc_id": "docA",
            "grist_user_id": "userA",
        }
        mock_test.return_value = {"number": 123, "title": "Titre démarche"}

        response = client.post(
            "/api/config/test?otp_config_id=42",
            data=json.dumps(
                {
                    "type": "demarches",
                    "demarche_number": "123",
                }
            ),
            content_type="application/json",
        )

        assert response.status_code == 200
        data = json.loads(response.data)
        assert data["success"] is True
        # Chargée une seule fois, par le hook d'authentification (la route
        # réutilise la configuration autorisée)
        assert mock_load.call_count == 1
        mock_load.assert_called_with(42)
        mock_test.assert_called_once_with("server-token", "123")

    @patch.object(ConfigManager, "load_config_by_id")
    @patch("api.config.require_demarche_access")
    def test_api_test_connection_demarches_with_both_token_and_otp_id(
        self, mock_test, mock_load, client
    ):
        """api_token présent → la route n'appelle pas load_config_by_id (seule l'authentification l'a fait)"""
        mock_load.return_value = {
            "ds_api_token": "server-token",
            "grist_base_url": "https://grist.example.com/api",
            "grist_doc_id": "docA",
            "grist_user_id": "userA",
        }
        mock_test.return_value = {"number": 123, "title": "Titre démarche"}

        response = client.post(
            "/api/config/test?otp_config_id=42",
            data=json.dumps(
                {
                    "type": "demarches",
                    "api_token": "explicit-token",
                    "demarche_number": "123",
                }
            ),
            content_type="application/json",
        )

        assert response.status_code == 200
        assert mock_load.call_count == 1
        mock_test.assert_called_once_with("explicit-token", "123")

    @patch.object(ConfigManager, "load_config_by_id")
    @patch("api.config.require_demarche_access")
    def test_api_test_connection_demarches_with_otp_config_id_empty_token(
        self, mock_test, mock_load, client
    ):
        """otp_config_id présent mais token vide en base → 400"""
        mock_load.return_value = {
            "ds_api_token": "",
            "grist_base_url": "https://grist.example.com/api",
            "grist_doc_id": "docA",
            "grist_user_id": "userA",
        }

        response = client.post(
            "/api/config/test?otp_config_id=42",
            data=json.dumps(
                {
                    "type": "demarches",
                    "demarche_number": "123",
                }
            ),
            content_type="application/json",
        )

        assert response.status_code == 400
        data = json.loads(response.data)
        assert data["success"] is False
        assert "non fourni" in data["message"]
        mock_test.assert_not_called()

    def test_api_test_connection_demarches_no_token_no_otp_id(self, client):
        """ni api_token ni otp_config_id → 400"""
        response = client.post(
            "/api/config/test",
            data=json.dumps(
                {
                    "type": "demarches",
                    "demarche_number": "123",
                }
            ),
            content_type="application/json",
        )

        assert response.status_code == 400
        data = json.loads(response.data)
        assert data["success"] is False
        assert "non fourni" in data["message"]

    @pytest.mark.parametrize(
        "doc_info, expected_message",
        [
            ({"name": "Mon Document", "access": "owners"},
             "Connexion à Grist réussie! Document: Mon Document"),
            ({"access": "owners"}, "Connexion à Grist réussie! Document: doc123"),
        ],
    )
    @patch("grist.service_account.require_owner_access")
    def test_api_test_connection_grist_success(
        self, mock_access, client, doc_info, expected_message
    ):
        """Clé propriétaire → succès, avec le nom du document ou à défaut son id"""
        mock_access.return_value = doc_info

        response = client.post(
            "/api/config/test",
            data=json.dumps(
                {
                    "type": "grist",
                    "base_url": "https://grist.test.com",
                    "api_key": "key",
                    "doc_id": "doc123",
                }
            ),
            content_type="application/json",
        )

        assert response.status_code == 200
        data = json.loads(response.data)
        assert data["success"] is True
        assert data["message"] == expected_message
        assert data["title"] is None
        mock_access.assert_called_once_with("https://grist.test.com", "key", "doc123")

    @patch("grist.service_account.require_owner_access")
    def test_api_test_connection_grist(self, mock_access, client):
        """Clé non propriétaire → 200 success:false avec le message de la règle"""
        mock_access.side_effect = GristKeyInsufficientAccessError("editors")

        test_data = {
            "type": "grist",
            "base_url": "https://grist.test.com",
            "api_key": "key",
            "doc_id": "doc123",
        }

        response = client.post(
            "/api/config/test",
            data=json.dumps(test_data),
            content_type="application/json",
        )

        assert response.status_code == 200
        data = json.loads(response.data)
        assert data["success"] is False
        assert data["message"] == "Accès propriétaire requis sur le document Grist"
        assert data["title"] is None

    def test_api_test_connection_grist_user_key_without_service_accounts(
        self, client, monkeypatch
    ):
        """Clé utilisateur + instance sans comptes de service -> échec explicite au test"""
        monkeypatch.setattr(
            "grist.service_account.service_accounts_usable", lambda base_url, api_key: False
        )

        response = client.post(
            "/api/config/test",
            json={
                "type": "grist",
                "base_url": "https://grist.example.com/api",
                "api_key": "user-key",
                "doc_id": "docA",
            },
        )

        assert response.status_code == 200
        data = json.loads(response.data)
        assert data["success"] is False
        assert "GRIST_ENABLE_SERVICE_ACCOUNTS" in data["message"]

    def test_api_test_connection_grist_expired_service_account(
        self, client, monkeypatch
    ):
        """Clé de SA expirée (401 « Service Account has expired ») -> message de péremption explicite"""
        response = requests.Response()
        response.status_code = 401
        response._content = b'{"message": "Service Account has expired"}'
        grist_client = MagicMock()
        grist_client.return_value.get_document_info.side_effect = (
            requests.exceptions.HTTPError(response=response)
        )
        monkeypatch.setattr("grist.utils.GristClient", grist_client)

        response = client.post(
            "/api/config/test",
            json={
                "type": "grist",
                "base_url": "https://grist.example.com/api",
                "api_key": "sa-key",
                "doc_id": "docA",
            },
        )

        assert response.status_code == 200
        data = json.loads(response.data)
        assert data["success"] is False
        assert "expiré" in data["message"]

    @pytest.mark.parametrize("body", [{}, {"type": "autre"}])
    @patch.object(ConfigManager, "load_config_by_id")
    def test_api_test_connection_unknown_type(self, mock_load, client, body):
        """Sans type, ou avec un type inconnu → 400, sans charger de configuration"""
        response = client.post(
            "/api/config/test",
            data=json.dumps(body),
            content_type="application/json",
        )

        assert response.status_code == 400
        data = json.loads(response.data)
        assert data["success"] is False
        assert data["message"] == "Type de connexion inconnu"
        mock_load.assert_not_called()

    @patch.object(ConfigManager, "load_config_by_id")
    @patch("api.config.get_groups")
    def test_api_groups_otp_config_id_mode(self, mock_groups, mock_load, client):
        """Test de récupération des groupes en mode otp_config_id"""
        mock_load.return_value = {
            "ds_api_token": "token789",
            "demarche_number": "456",
            "grist_base_url": "https://grist.example.com/api",
            "grist_doc_id": "docA",
            "grist_user_id": "userA",
        }
        mock_groups.return_value = [
            (1, "Groupe Instructeur A"),
            (2, "Groupe Instructeur B"),
        ]

        response = client.get("/api/config/groups?otp_config_id=789")
        assert response.status_code == 200

        data = json.loads(response.data)
        assert isinstance(data, list)
        assert len(data) == 2
        assert data[0] == [1, "Groupe Instructeur A"]
        assert data[1] == [2, "Groupe Instructeur B"]

        # Chargée une seule fois, par le hook d'authentification (la route
        # réutilise la configuration autorisée)
        assert mock_load.call_count == 1
        assert mock_load.call_args_list[0].args == (789,)

    @patch.object(ConfigManager, "load_config_by_id")
    def test_api_groups_otp_config_id_not_found(self, mock_load, client):
        """Test de récupération des groupes avec otp_config_id inexistant"""
        mock_load.side_effect = ConfigNotFoundError("Configuration non trouvée (id=999)")

        response = client.get("/api/config/groups?otp_config_id=999")
        assert response.status_code == 404

        data = json.loads(response.data)
        assert data["success"] is False
        assert data["message"] == "Configuration non trouvée (id=999)"

    def test_api_groups_no_params_400(self, client):
        """Test de récupération des groupes sans aucun paramètre"""
        response = client.get("/api/config/groups")
        assert response.status_code == 400

        data = json.loads(response.data)
        assert data["success"] is False

    @patch.object(ConfigManager, "load_config_by_id")
    def test_api_start_sync_config_not_found(self, mock_load, client):
        """otp_config_id inexistant au démarrage de sync → 404"""
        mock_load.side_effect = ConfigNotFoundError("Configuration non trouvée (id=999)")

        response = client.post(
            "/api/sync?otp_config_id=999",
            data=json.dumps({"filters": {}}),
            content_type="application/json",
        )

        assert response.status_code == 404
        data = json.loads(response.data)
        assert data["success"] is False
        assert data["message"] == "Configuration non trouvée (id=999)"

    @patch.object(sync_manager, "start_sync")
    @patch.object(ConfigManager, "load_config_by_id")
    def test_api_start_sync_manager_success(self, mock_load, mock_start, client):
        """Test de démarrage de synchronisation réussi"""
        mock_load.return_value = {
            "otp_config_id": 123,
            "ds_api_token": "token",
            "demarche_number": "123",
            "grist_api_key": "key",
            "grist_base_url": "https://grist.example.com/api",
            "grist_doc_id": "docA",
            "grist_user_id": "userA",
        }
        mock_start.return_value = "task_123"

        sync_data = {"filters": {}}

        response = client.post(
            "/api/sync?otp_config_id=123",
            data=json.dumps(sync_data),
            content_type="application/json",
        )

        assert response.status_code == 200
        data = json.loads(response.data)
        assert data["success"] is True
        assert data["task_id"] == "task_123"

    @patch.object(ConfigManager, "load_config_by_id")
    def test_api_start_sync_missing_config(self, mock_load, client):
        """Test de démarrage avec configuration manquante"""
        mock_load.return_value = {
            "otp_config_id": 123,
            "ds_api_token": "",
            "demarche_number": "123",
            "grist_base_url": "https://grist.example.com/api",
            "grist_doc_id": "docA",
            "grist_user_id": "userA",
            # Champs manquants
        }

        sync_data = {"filters": {}}

        response = client.post(
            "/api/sync?otp_config_id=123",
            data=json.dumps(sync_data),
            content_type="application/json",
        )

        assert response.status_code == 400
        data = json.loads(response.data)
        assert data["success"] is False
        assert "manquants" in data["message"]

    @pytest.mark.parametrize(
        "sync_data, expected",
        [
            ({}, False),
            ({"force_full_sync": True}, True),
        ],
    )
    @patch.object(sync_manager, "start_sync")
    @patch.object(ConfigManager, "load_config_by_id")
    def test_api_start_sync_force_full_sync_transmis(
        self, mock_load, mock_start, client, sync_data, expected
    ):
        """Synchro complète demandée transmise au gestionnaire ; faux par défaut"""
        mock_load.return_value = {
            "otp_config_id": 123,
            "ds_api_token": "token",
            "demarche_number": "123",
            "grist_api_key": "key",
            "grist_base_url": "https://grist.example.com/api",
            "grist_doc_id": "docA",
            "grist_user_id": "userA",
        }
        mock_start.return_value = "task_123"

        response = client.post(
            "/api/sync?otp_config_id=123",
            data=json.dumps(sync_data),
            content_type="application/json",
        )

        assert response.status_code == 200
        assert mock_start.call_args.kwargs["force_full_sync"] is expected

    @patch.object(sync_manager, "start_sync")
    def test_api_start_sync_force_full_sync_non_booleen_refuse(
        self, mock_start, client
    ):
        """Valeur mal formée : refusée plutôt que lue comme une synchro
        incrémentale"""
        response = client.post(
            "/api/sync?otp_config_id=123",
            data=json.dumps({"force_full_sync": "true"}),
            content_type="application/json",
        )

        assert response.status_code == 400
        assert json.loads(response.data)["success"] is False
        mock_start.assert_not_called()

    @pytest.mark.parametrize(
        "error, status",
        [(DocumentSyncBusyError(), 409), (TooManySyncsError(), 429)],
    )
    @patch.object(sync_manager, "start_sync")
    @patch.object(ConfigManager, "load_config_by_id")
    def test_api_start_sync_refusee_par_le_garde(
        self, mock_load, mock_start, client, error, status
    ):
        """Document déjà en cours de synchro (409) ou plafond atteint (429) :
        refus avec le message du garde"""
        mock_load.return_value = {
            "otp_config_id": 123,
            "ds_api_token": "token",
            "demarche_number": "123",
            "grist_api_key": "key",
            "grist_base_url": "https://grist.example.com/api",
            "grist_doc_id": "docA",
            "grist_user_id": "userA",
        }
        mock_start.side_effect = error

        response = client.post(
            "/api/sync?otp_config_id=123",
            data=json.dumps({}),
            content_type="application/json",
        )

        assert response.status_code == status
        data = json.loads(response.data)
        assert data["success"] is False
        assert data["message"] == str(error)


class TestApiConfigResolveGristKey:
    """POST /api/config : une clé d'utilisateur est remplacée par la clé d'un
    compte de service ; les erreurs de résolution remontent en 400 explicites."""

    def _payload(self, **overrides):
        payload = {
            "ds_api_token": "token123",
            "demarche_number": "12345",
            "grist_base_url": "https://grist.test.com/api",
            "grist_api_key": "user-key",
        }
        payload.update(overrides)
        return payload

    @patch.object(ConfigManager, "save_config")
    def test_user_key_replaced_by_service_account_key(self, mock_save, client):
        """La clé stockée est celle du compte de service créé."""
        mock_save.return_value = 42
        with patch(
            "api.config.resolve_grist_api_key",
            return_value=ResolvedGristKey("sa-key", "user@example.com", True),
        ) as mock_resolve:
            response = client.post("/api/config", json=self._payload())

        assert response.status_code == 200
        mock_resolve.assert_called_once_with(
            "https://grist.test.com/api", "user-key", "docA"
        )
        assert mock_save.call_args[0][0]["grist_api_key"] == "sa-key"
        # L'email du propriétaire de la clé d'origine est conservé
        assert mock_save.call_args.kwargs["grist_user_email"] == "user@example.com"
        data = json.loads(response.data)
        assert data["service_account_created"] is True

    @patch.object(ConfigManager, "save_config")
    def test_service_accounts_not_enabled_returns_400(self, mock_save, client):
        """Comptes de service non activés -> 400 explicite, rien n'est sauvegardé."""
        with patch(
            "api.config.resolve_grist_api_key",
            side_effect=ServiceAccountsNotEnabledError(
                "Les comptes de service ne sont pas activés sur cette instance "
                "Grist : activez GRIST_ENABLE_SERVICE_ACCOUNTS côté serveur."
            ),
        ):
            response = client.post("/api/config", json=self._payload())

        assert response.status_code == 400
        data = json.loads(response.data)
        assert data["success"] is False
        assert "GRIST_ENABLE_SERVICE_ACCOUNTS" in data["message"]
        mock_save.assert_not_called()

    @patch.object(ConfigManager, "save_config")
    def test_insufficient_access_returns_400(self, mock_save, client):
        """Clé utilisateur non propriétaire du document -> 400 explicite."""
        with patch(
            "api.config.resolve_grist_api_key",
            side_effect=GristKeyInsufficientAccessError("editors"),
        ):
            response = client.post("/api/config", json=self._payload())

        assert response.status_code == 400
        data = json.loads(response.data)
        assert data["success"] is False
        assert "propriétaire" in data["message"]
        mock_save.assert_not_called()

    @patch.object(ConfigManager, "save_config")
    def test_update_without_key_does_not_resolve(self, mock_save, client):
        """Update sans clé fournie -> pas de résolution, la clé en base est gardée."""
        mock_save.return_value = 7
        with patch("api.config.resolve_grist_api_key") as mock_resolve:
            response = client.post(
                "/api/config?otp_config_id=7", json=self._payload(grist_api_key="")
            )

        assert response.status_code == 200
        mock_resolve.assert_not_called()
        assert mock_save.call_args[0][0]["grist_api_key"] == ""
        assert mock_save.call_args.kwargs["grist_user_email"] is None
        data = json.loads(response.data)
        assert data["service_account_created"] is False


class TestApiConfigMigrateStoredKey:
    """GET /api/config : les clés d'utilisateur stockées migrent vers un compte de service."""

    def _config(self, otp_config_id, grist_api_key):
        return {
            "otp_config_id": otp_config_id,
            "ds_api_token": "token",
            "demarche_number": "123",
            "grist_base_url": "https://grist.example.com/api",
            "grist_api_key": grist_api_key,
            "grist_doc_id": "docA",
            "grist_user_id": "userA",
        }

    def test_user_key_migrated_once_and_shared(self, client, monkeypatch):
        """Une seule résolution par clé d'origine, propagée à toutes les configs."""
        configs = [
            self._config(1, "user-key"),
            self._config(2, "user-key"),
            self._config(3, "sa-key"),
        ]
        monkeypatch.setattr(
            ConfigManager,
            "load_config",
            lambda self, grist_user_id, grist_doc_id: [dict(c) for c in configs],
        )

        def fake_resolve(base_url, api_key, doc_id):
            if api_key == "sa-key":
                return ResolvedGristKey(api_key, "sa@serviceaccounts.invalid", False)
            return ResolvedGristKey("new-sa-key", "user@example.com", True)

        resolve = MagicMock(side_effect=fake_resolve)
        monkeypatch.setattr("configuration.config_manager.resolve_grist_api_key", resolve)
        replace = MagicMock()
        monkeypatch.setattr("app.config_manager.replace_grist_api_key", replace)

        response = client.get("/api/config")

        assert response.status_code == 200
        assert resolve.call_count == 2  # une fois par clé distincte
        assert replace.call_args_list == [call(1, "new-sa-key"), call(2, "new-sa-key")]
        data = json.loads(response.data)
        for config in data["configs"]:
            assert "grist_api_key" not in config  # toujours masquée

    def test_migration_error_keeps_loading(self, client, monkeypatch):
        """Si la migration échoue, le GET répond quand même 200, clé non remplacée."""
        monkeypatch.setattr(
            "configuration.config_manager.resolve_grist_api_key",
            MagicMock(side_effect=ServiceAccountsNotEnabledError("instance sans SA")),
        )
        replace = MagicMock()
        monkeypatch.setattr("app.config_manager.replace_grist_api_key", replace)

        response = client.get("/api/config")

        assert response.status_code == 200
        replace.assert_not_called()


class TestErrorHandling:
    """Tests d'intégration pour la gestion d'erreurs"""

    @patch("api.config.require_demarche_access")
    def test_api_test_connection_demarches_timeout(self, mock_test, client):
        """Test timeout API Démarches"""
        mock_test.side_effect = DnUnavailableError(
            "Timeout: L'API met trop de temps à répondre"
        )

        test_data = {
            "type": "demarches",
            "api_token": "token",
            "demarche_number": "123",
        }

        response = client.post(
            "/api/config/test",
            data=json.dumps(test_data),
            content_type="application/json",
        )

        assert response.status_code == 200
        data = json.loads(response.data)
        assert data["success"] is False
        assert "Timeout" in data["message"]
        assert data["title"] is None

    @patch("api.config.require_demarche_access")
    def test_api_test_connection_demarches_invalid_token(self, mock_test, client):
        """Test token invalide Démarches"""
        mock_test.side_effect = DemarcheNoAccessError(
            "Le jeton API ne permet pas d'accéder à cette démarche "
            "(jeton invalide ou expiré, ou démarche introuvable)"
        )

        test_data = {
            "type": "demarches",
            "api_token": "invalid-token",
            "demarche_number": "123",
        }

        response = client.post(
            "/api/config/test",
            data=json.dumps(test_data),
            content_type="application/json",
        )

        assert response.status_code == 200
        data = json.loads(response.data)
        assert data["success"] is False
        assert "ne permet pas d'accéder à cette démarche" in data["message"]

    @patch.object(ConfigManager, "load_config_by_id")
    def test_api_test_connection_demarches_with_otp_config_id_not_found(
        self, mock_load, client
    ):
        """otp_config_id inexistant → 404 avec message JSON"""
        mock_load.side_effect = ConfigNotFoundError("Configuration non trouvée (id=999)")

        response = client.post(
            "/api/config/test?otp_config_id=999",
            data=json.dumps(
                {
                    "type": "demarches",
                    "demarche_number": "123",
                }
            ),
            content_type="application/json",
        )

        assert response.status_code == 404
        data = json.loads(response.data)
        assert data["success"] is False
        assert data["message"] == "Configuration non trouvée (id=999)"

    @patch("grist.service_account.require_owner_access")
    def test_api_test_connection_grist_network_error(self, mock_access, client, caplog):
        """Erreur réseau Grist → Grist indisponible, cause journalisée en ERROR"""
        unavailable = GristUnavailableError()
        unavailable.__cause__ = requests.exceptions.ConnectionError(
            "Network is unreachable"
        )
        mock_access.side_effect = unavailable

        test_data = {
            "type": "grist",
            "base_url": "https://grist.test.com",
            "api_key": "key",
            "doc_id": "doc123",
        }

        with caplog.at_level(logging.ERROR):
            response = client.post(
                "/api/config/test",
                data=json.dumps(test_data),
                content_type="application/json",
            )

        assert response.status_code == 200
        data = json.loads(response.data)
        assert data["success"] is False
        assert data["message"] == "Grist indisponible"
        assert any(
            record.levelno == logging.ERROR
            and "Test de l'API Grist impossible : Network is unreachable"
            in record.getMessage()
            for record in caplog.records
        )

    @patch("grist.service_account.require_owner_access")
    def test_api_test_connection_grist_invalid_key(self, mock_access, client):
        """Clé API sans accès au document → 200 success:false"""
        mock_access.side_effect = GristKeyNoAccessError()

        test_data = {
            "type": "grist",
            "base_url": "https://grist.test.com",
            "api_key": "invalid-key",
            "doc_id": "doc123",
        }

        response = client.post(
            "/api/config/test",
            data=json.dumps(test_data),
            content_type="application/json",
        )

        assert response.status_code == 200
        data = json.loads(response.data)
        assert data["success"] is False
        assert data["message"] == "Clé API sans accès au document Grist"

    @patch.object(ConfigManager, "load_config_by_id")
    @patch("grist.service_account.require_owner_access")
    def test_api_test_connection_grist_with_otp_config_id(
        self, mock_test, mock_load, client
    ):
        """otp_config_id sans api_key → charge la clé depuis la DB"""
        mock_load.return_value = {
            "grist_api_key": "server-key",
            "grist_base_url": "https://grist.server.com",
            "grist_doc_id": "docA",
            "grist_user_id": "userA",
        }
        mock_test.return_value = {"name": "Doc A", "access": "owners"}

        response = client.post(
            "/api/config/test?otp_config_id=42",
            data=json.dumps(
                {
                    "type": "grist",
                }
            ),
            content_type="application/json",
        )

        assert response.status_code == 200
        data = json.loads(response.data)
        assert data["success"] is True
        # Chargée une seule fois, par le hook d'authentification (la route
        # réutilise la configuration autorisée)
        assert mock_load.call_count == 1
        mock_load.assert_called_with(42)
        mock_test.assert_called_once_with(
            "https://grist.server.com", "server-key", "docA"
        )

    def test_api_test_connection_grist_base_url_hors_liste(self, client, monkeypatch):
        """URL de base hors liste blanche → 200 success:false, aucune requête émise"""
        # Le vrai client Grist, que le client de test simule : c'est lui qui
        # applique la liste blanche, avant toute requête
        monkeypatch.setattr("grist.utils.GristClient", GristClient)
        response = client.post(
            "/api/config/test",
            data=json.dumps(
                {
                    "type": "grist",
                    "base_url": "https://grist.hors-liste.example",
                    "api_key": "key",
                    "doc_id": "doc123",
                }
            ),
            content_type="application/json",
        )

        assert response.status_code == 200
        data = json.loads(response.data)
        assert data["success"] is False
        assert "grist.hors-liste.example" in data["message"]

    @patch.object(ConfigManager, "load_config_by_id")
    @patch("grist.service_account.require_owner_access")
    def test_api_test_connection_grist_with_both_key_and_otp_id(
        self, mock_test, mock_load, client
    ):
        """api_key présent → la route n'appelle pas load_config_by_id (seule l'authentification l'a fait)"""
        mock_load.return_value = {
            "grist_api_key": "server-key",
            "grist_base_url": "https://grist.server.com",
            "grist_doc_id": "docA",
            "grist_user_id": "userA",
        }
        mock_test.return_value = {"name": "Doc A", "access": "owners"}

        response = client.post(
            "/api/config/test?otp_config_id=42",
            data=json.dumps(
                {
                    "type": "grist",
                    "api_key": "explicit-key",
                    "base_url": "https://grist.explicit.com",
                    "doc_id": "explicit-doc",
                }
            ),
            content_type="application/json",
        )

        assert response.status_code == 200
        assert mock_load.call_count == 1
        mock_test.assert_called_once_with(
            "https://grist.explicit.com", "explicit-key", "explicit-doc"
        )

    @patch.object(ConfigManager, "load_config_by_id")
    def test_api_test_connection_grist_with_otp_config_id_empty_key(
        self, mock_load, client
    ):
        """otp_config_id présent mais clé vide en base → 400"""
        mock_load.return_value = {
            "grist_api_key": "",
            "grist_base_url": "https://grist.example.com/api",
            "grist_doc_id": "docA",
            "grist_user_id": "userA",
        }

        response = client.post(
            "/api/config/test?otp_config_id=42",
            data=json.dumps(
                {
                    "type": "grist",
                }
            ),
            content_type="application/json",
        )

        assert response.status_code == 400
        data = json.loads(response.data)
        assert data["success"] is False
        assert "non fourni" in data["message"]

    @patch.object(ConfigManager, "load_config_by_id")
    def test_api_test_connection_grist_with_otp_config_id_not_found(
        self, mock_load, client
    ):
        """otp_config_id inexistant → 404 avec message JSON"""
        mock_load.side_effect = ConfigNotFoundError("Configuration non trouvée (id=999)")

        response = client.post(
            "/api/config/test?otp_config_id=999",
            data=json.dumps(
                {
                    "type": "grist",
                }
            ),
            content_type="application/json",
        )

        assert response.status_code == 404
        data = json.loads(response.data)
        assert data["success"] is False
        assert data["message"] == "Configuration non trouvée (id=999)"

    @patch.object(ConfigManager, "load_config_by_id")
    def test_api_start_sync_missing_demarche_token(self, mock_load, client):
        """Test démarrage sync avec token manquant"""
        mock_load.return_value = {
            "otp_config_id": 123,
            "ds_api_token": "",  # Manquant
            "demarche_number": "123",
            "grist_api_key": "key",
            "grist_base_url": "https://grist.example.com/api",
            "grist_doc_id": "docA",
            "grist_user_id": "userA",
        }

        sync_data = {"filters": {}}

        response = client.post(
            "/api/sync?otp_config_id=123",
            data=json.dumps(sync_data),
            content_type="application/json",
        )

        assert response.status_code == 400
        data = json.loads(response.data)
        assert data["success"] is False
        assert "manquants" in data["message"]
        assert "ds_api_token" in data["missing_fields"]

    @patch.object(ConfigManager, "load_config_by_id")
    def test_api_start_sync_missing_demarche_number(self, mock_load, client):
        """Test démarrage sync avec numéro démarche manquant"""
        mock_load.return_value = {
            "otp_config_id": 123,
            "ds_api_token": "token",
            "demarche_number": "",  # Manquant
            "grist_api_key": "key",
            "grist_base_url": "https://grist.example.com/api",
            "grist_doc_id": "docA",
            "grist_user_id": "userA",
        }

        sync_data = {"filters": {}}

        response = client.post(
            "/api/sync?otp_config_id=123",
            data=json.dumps(sync_data),
            content_type="application/json",
        )

        assert response.status_code == 400
        data = json.loads(response.data)
        assert data["success"] is False
        assert "manquants" in data["message"]
        assert "demarche_number" in data["missing_fields"]

    @patch.object(sync_manager, "run_synchronization_task")
    @patch.object(ConfigManager, "load_config_by_id")
    def test_api_start_sync_failure_before_refactor(self, mock_load, mock_run, client):
        """Test échec de tâche de synchronisation"""
        mock_load.return_value = {
            "otp_config_id": 123,
            "ds_api_token": "token",
            "demarche_number": "123",
            "grist_api_key": "key",
            "grist_base_url": "https://grist.example.com/api",
            "grist_doc_id": "docA",
            "grist_user_id": "userA",
        }
        mock_run.return_value = {
            "success": False,
            "message": "Erreur lors du traitement",
        }

        sync_data = {"filters": {}}

        response = client.post(
            "/api/sync?otp_config_id=123",
            data=json.dumps(sync_data),
            content_type="application/json",
        )

        assert response.status_code == 200
        data = json.loads(response.data)
        assert data["success"] is True  # Tâche démarrée, même si elle échoue
        assert "task_id" in data

    @patch.object(ConfigManager, "save_config")
    def test_api_config_post_save_failure(self, mock_save, client, capsys):
        """Échec de sauvegarde : message générique au client, détail brut dans les logs serveur"""
        mock_save.side_effect = OTPExternalAPIError(
            "Échec de la sauvegarde", detail="HTTP 500 - détail brut"
        )

        config_data = {
            "ds_api_token": "token",
            "demarche_number": "123",
            "grist_base_url": "base",
            "grist_api_key": "key",
            "grist_doc_id": "docA",
            "grist_user_id": "userA",
        }

        response = client.post(
            "/api/config", data=json.dumps(config_data), content_type="application/json"
        )

        assert response.status_code == 500
        data = json.loads(response.data)
        assert data["success"] is False
        assert "Erreur interne lors de la sauvegarde" in data["message"]
        assert "détail brut" not in data["message"]

        # Le détail brut reste dans les logs serveur (utils.log)
        server_log = capsys.readouterr().out
        assert "détail brut" in server_log

    @patch("api.config.SessionLocal")
    def test_api_schedule_post_success(self, mock_session, client):
        """Test activation de planning réussi"""
        mock_db = mock_session.return_value
        mock_config = (
            mock_db.query.return_value.filter_by.return_value.first.return_value
        )
        mock_config.id = 1
        mock_schedule = (
            mock_db.query.return_value.filter_by.return_value.first.return_value
        )
        mock_schedule.enabled = False

        data = {}

        response = client.post(
            "/api/config/schedule?otp_config_id=1", data=json.dumps(data), content_type="application/json"
        )
        assert response.status_code == 200

        data_resp = json.loads(response.data)
        assert data_resp["success"] is True
        assert "enabled" in data_resp["message"]

    @patch("api.config.SessionLocal")
    def test_api_schedule_post_new(self, mock_session, client):
        """Test création de planning"""
        mock_db = mock_session.return_value

        # Mock pour OtpConfiguration
        mock_config_query = mock_db.query.return_value
        mock_config_filter = mock_config_query.filter_by.return_value
        mock_config = mock_config_filter.first.return_value
        mock_config.id = 1

        # Mock pour UserSchedule (pas trouvé)
        def query_side_effect(model):
            if model.__name__ == "OtpConfiguration":
                return mock_config_query
            elif model.__name__ == "UserSchedule":
                mock_schedule_query = MagicMock()
                mock_schedule_filter = MagicMock()
                mock_schedule_filter.first.return_value = None
                mock_schedule_query.filter_by.return_value = mock_schedule_filter
                return mock_schedule_query
            return MagicMock()

        mock_db.query.side_effect = query_side_effect

        data = {}

        response = client.post(
            "/api/config/schedule?otp_config_id=1", data=json.dumps(data), content_type="application/json"
        )
        assert response.status_code == 200

        data_resp = json.loads(response.data)
        assert data_resp["success"] is True
        assert "enabled" in data_resp["message"]

    @patch("api.config.SessionLocal")
    def test_api_schedule_delete(self, mock_session, client):
        """Test désactivation de planning"""
        mock_db = mock_session.return_value
        mock_config = (
            mock_db.query.return_value.filter_by.return_value.first.return_value
        )
        mock_config.id = 1
        mock_schedule = (
            mock_db.query.return_value.filter_by.return_value.first.return_value
        )
        mock_schedule.enabled = True

        data = {}

        response = client.delete(
            "/api/config/schedule?otp_config_id=1", data=json.dumps(data), content_type="application/json"
        )
        assert response.status_code == 200

        data_resp = json.loads(response.data)
        assert data_resp["success"] is True
        assert "disabled" in data_resp["message"]

    @patch("api.config.SessionLocal")
    def test_api_schedule_post_missing_grist_key(self, mock_session, client):
        """Test activation planning sans clé Grist"""
        mock_db = mock_session.return_value
        mock_config = (
            mock_db.query.return_value.filter_by.return_value.first.return_value
        )
        mock_config.id = 1
        mock_config.grist_api_key = None  # Clé Grist manquante

        data = {}

        response = client.post(
            "/api/config/schedule?otp_config_id=1", data=json.dumps(data), content_type="application/json"
        )
        assert response.status_code == 403

        data_resp = json.loads(response.data)
        assert data_resp["success"] is False
        assert "Clé grist manquante" in data_resp["message"]

    @patch("api.config.SessionLocal")
    def test_api_schedule_missing_config(self, mock_session, client):
        """Test planning avec config manquante"""
        mock_db = mock_session.return_value
        mock_db.query.return_value.filter_by.return_value.first.return_value = None

        data = {}

        response = client.post(
            "/api/config/schedule?otp_config_id=999", data=json.dumps(data), content_type="application/json"
        )
        assert response.status_code == 404

        data_resp = json.loads(response.data)
        assert data_resp["success"] is False
        assert data_resp["message"] == "Configuration non trouvée (id=999)"

    @patch("api.config.SessionLocal")
    def test_api_schedule_missing_fields(self, _, client):
        """Test planning avec champs manquants"""
        data = {}  # missing otp_config_id

        response = client.post(
            "/api/config/schedule", data=json.dumps(data), content_type="application/json"
        )
        assert response.status_code == 400

        data_resp = json.loads(response.data)
        assert data_resp["success"] is False
        assert "required" in data_resp["message"]

    @patch("api.config.scheduler")
    @patch("api.config.SessionLocal")
    def test_api_schedule_get_with_next_run(self, mock_session, mock_scheduler, client):
        """Test GET planning avec prochaine exécution prévue"""
        mock_db = mock_session.return_value
        mock_config = (
            mock_db.query.return_value.filter_by.return_value.first.return_value
        )
        mock_config.id = 1
        mock_schedule = (
            mock_db.query.return_value.filter_by.return_value.first.return_value
        )
        mock_schedule.enabled = True
        mock_job = MagicMock()
        mock_job.next_run_time = datetime(2026, 9, 3, 9, 14, tzinfo=timezone.utc)
        mock_scheduler.get_job.return_value = mock_job

        response = client.get("/api/config/schedule?otp_config_id=1")
        assert response.status_code == 200

        data_resp = json.loads(response.data)
        assert data_resp["success"] is True
        assert data_resp["enabled"] is True
        assert data_resp["next_run"] == "2026-09-03T09:14:00+00:00"
        mock_scheduler.get_job.assert_called_once_with(DAILY_SYNC_JOB_ID)

    @patch("api.config.scheduler")
    @patch("api.config.SessionLocal")
    def test_api_schedule_get_disabled_ignores_daily_job(
        self, mock_session, mock_scheduler, client
    ):
        """Planning désactivé : pas de prochaine exécution, même si le job quotidien existe"""
        mock_db = mock_session.return_value
        mock_config = (
            mock_db.query.return_value.filter_by.return_value.first.return_value
        )
        mock_config.id = 1
        mock_config.enabled = False
        mock_job = MagicMock()
        mock_job.next_run_time = datetime(2026, 9, 3, 9, 14, tzinfo=timezone.utc)
        mock_scheduler.get_job.return_value = mock_job

        response = client.get("/api/config/schedule?otp_config_id=1")
        assert response.status_code == 200

        data_resp = json.loads(response.data)
        assert data_resp["enabled"] is False
        assert data_resp["next_run"] is None

    @patch("api.config.scheduler")
    @patch("api.config.SessionLocal")
    def test_api_schedule_get_no_job(self, mock_session, mock_scheduler, client):
        """Test GET planning sans job scheduler (next_run None)"""
        mock_db = mock_session.return_value
        mock_config = (
            mock_db.query.return_value.filter_by.return_value.first.return_value
        )
        mock_config.id = 1
        mock_schedule = (
            mock_db.query.return_value.filter_by.return_value.first.return_value
        )
        mock_schedule.enabled = True
        mock_scheduler.get_job.return_value = None

        response = client.get("/api/config/schedule?otp_config_id=1")
        assert response.status_code == 200

        data_resp = json.loads(response.data)
        assert data_resp["success"] is True
        assert data_resp["enabled"] is True
        assert data_resp["next_run"] is None

    @patch("api.config.scheduler")
    @patch("api.config.SessionLocal")
    def test_api_schedule_get_disabled(self, mock_session, mock_scheduler, client):
        """Test GET planning sans schedule activé (enabled False, next_run None)"""
        mock_db = mock_session.return_value
        mock_config = (
            mock_db.query.return_value.filter_by.return_value.first.return_value
        )
        mock_config.id = 1
        mock_schedule = (
            mock_db.query.return_value.filter_by.return_value.first.return_value
        )
        mock_schedule.enabled = False
        mock_scheduler.get_job.return_value = None

        response = client.get("/api/config/schedule?otp_config_id=1")
        assert response.status_code == 200

        data_resp = json.loads(response.data)
        assert data_resp["success"] is True
        assert data_resp["enabled"] is False
        assert data_resp["next_run"] is None
        assert "last_run" not in data_resp
        assert "last_status" not in data_resp

    @patch("api.config.SessionLocal")
    def test_api_schedule_get_missing_param(self, mock_session, client):
        """Test GET planning sans otp_config_id -> 400"""
        response = client.get("/api/config/schedule")

        assert response.status_code == 400

        data_resp = json.loads(response.data)
        assert data_resp["success"] is False
        assert "required" in data_resp["message"]

    @patch("api.config.SessionLocal")
    def test_api_delete_config_success(self, mock_session, client):
        """Test suppression de configuration réussie"""
        mock_db = mock_session.return_value
        mock_config = (
            mock_db.query.return_value.filter_by.return_value.first.return_value
        )
        mock_config.id = 123

        response = client.delete("/api/config?otp_config_id=123")
        assert response.status_code == 200

        data = json.loads(response.data)
        assert data["success"] is True
        assert "supprimée" in data["message"]
        mock_db.delete.assert_called_once_with(mock_config)
        mock_db.commit.assert_called_once()

    @patch("api.config.SessionLocal")
    def test_api_delete_config_not_found(self, mock_session, client):
        """Test suppression de configuration inexistante"""
        mock_db = mock_session.return_value
        mock_db.query.return_value.filter_by.return_value.first.return_value = None

        response = client.delete("/api/config?otp_config_id=999")
        assert response.status_code == 404

        data = json.loads(response.data)
        assert data["success"] is False
        assert "non trouvée" in data["message"]

    @patch("sync.scheduled_sync._is_schedule_enabled", return_value=True)
    @patch("sync.scheduled_sync.sequencer")
    @patch("sync.scheduled_sync.SessionLocal")
    @patch("sync.scheduled_sync.config_manager.load_config_by_id")
    def test_scheduled_sync_job_success(
        self,
        mock_load_config,
        mock_session_local,
        mock_sequencer,
        _mock_schedule_enabled,
    ):
        """Test exécution réussie d'une synchronisation planifiée"""
        from sync.scheduled_sync import scheduled_sync_job
        from sync.sync_manager import SyncManager

        mock_sequencer.enqueue.side_effect = _inline_enqueue

        mock_load_config.return_value = {
            "otp_config_id": 1,
            "demarche_number": "123",
            "grist_doc_id": "doc456",
            "grist_user_id": "user123",
            "has_ds_token": True,
            "has_grist_key": True,
        }

        mock_notifier = MagicMock()
        sync_manager = SyncManager(notify_callback=mock_notifier)

        with patch.object(sync_manager, "run_synchronization_task") as mock_sync:
            mock_sync.return_value = {"success": True, "message": "Sync successful"}

            scheduled_sync_job(1, sync_manager)

            # Chargée à la mise en file, puis rechargée au démarrage de l'étape
            assert mock_load_config.call_count == 2
            mock_load_config.assert_called_with(1)
            mock_sync.assert_called_once()
            args, kwargs = mock_sync.call_args
            assert args == (
                {
                    "otp_config_id": 1,
                    "demarche_number": "123",
                    "grist_doc_id": "doc456",
                    "grist_user_id": "user123",
                    "has_ds_token": True,
                    "has_grist_key": True,
                },
            )
            assert kwargs["auto"] is True
            assert callable(kwargs["progress_callback"])
            mock_session_local.assert_not_called()

    @patch("sync.scheduled_sync._is_schedule_enabled", return_value=True)
    @patch("sync.scheduled_sync.sequencer")
    @patch("sync.scheduled_sync.SessionLocal")
    @patch("sync.scheduled_sync.config_manager.load_config_by_id")
    def test_scheduled_sync_job_error(
        self, mock_load_config, mock_session_local, mock_sequencer,
        _mock_schedule_enabled,
    ):
        """Test sync échouée (success=False) : le planning reste actif"""
        from sync.scheduled_sync import scheduled_sync_job
        from sync.sync_manager import SyncManager

        mock_sequencer.enqueue.side_effect = _inline_enqueue

        mock_load_config.return_value = {
            "otp_config_id": 1,
            "demarche_number": "123",
            "grist_doc_id": "doc456",
            "grist_user_id": "user123",
            "has_ds_token": True,
            "has_grist_key": True,
        }

        mock_notifier = MagicMock()
        sync_manager = SyncManager(notify_callback=mock_notifier)

        with patch.object(sync_manager, "run_synchronization_task") as mock_sync:
            mock_sync.return_value = {"success": False, "message": "Sync failed"}

            scheduled_sync_job(1, sync_manager)

            # Chargée à la mise en file, puis rechargée au démarrage de l'étape
            assert mock_load_config.call_count == 2
            mock_load_config.assert_called_with(1)
            mock_sync.assert_called_once()
            args, kwargs = mock_sync.call_args
            assert args == (
                {
                    "otp_config_id": 1,
                    "demarche_number": "123",
                    "grist_doc_id": "doc456",
                    "grist_user_id": "user123",
                    "has_ds_token": True,
                    "has_grist_key": True,
                },
            )
            assert kwargs["auto"] is True
            assert callable(kwargs["progress_callback"])
            mock_session_local.assert_not_called()

    @patch("sync.scheduled_sync.sequencer")
    @patch("sync.scheduled_sync.SessionLocal")
    @patch("sync.scheduled_sync.config_manager.load_config_by_id")
    def test_scheduled_sync_job_external_api_error_disables_schedule(
        self, mock_load_config, mock_session_local, mock_sequencer
    ):
        """Test erreur API externe : schedule désactivé automatiquement"""
        from sync.scheduled_sync import scheduled_sync_job
        from sync.sync_manager import SyncManager
        from utils.constants import EXIT_CODE_EXTERNAL_API_ERROR

        mock_sequencer.enqueue.side_effect = _inline_enqueue

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        mock_schedule = MagicMock()
        mock_schedule.otp_config_id = 1
        mock_schedule.enabled = True

        def query_side_effect(model):
            if model.__name__ == "UserSchedule":
                mock_q = MagicMock()
                mock_q.filter_by.return_value.first.return_value = mock_schedule
                return mock_q
            return MagicMock()

        mock_db.query.side_effect = query_side_effect

        mock_load_config.return_value = {
            "otp_config_id": 1,
            "demarche_number": "123",
            "grist_doc_id": "doc456",
            "grist_user_id": "user123",
            "has_ds_token": True,
            "has_grist_key": True,
        }

        mock_notifier = MagicMock()
        sync_manager = SyncManager(notify_callback=mock_notifier)

        with patch.object(sync_manager, "run_synchronization_task") as mock_sync:
            mock_sync.return_value = {
                "success": False,
                "error_code": EXIT_CODE_EXTERNAL_API_ERROR,
                "message": "Erreur API externe",
            }

            scheduled_sync_job(1, sync_manager)

            mock_sync.assert_called_once()

            assert mock_schedule.enabled is False

    @patch("sync.scheduled_sync.SYNC_MINUTE", 0)
    @patch("sync.scheduled_sync.SYNC_HOURS", [11])
    def test_register_daily_sync_job(self):
        """Un seul job quotidien, à l'heure configurée, pour toutes les configs"""
        from sync.scheduled_sync import register_daily_sync_job, scheduler
        from sync.sync_manager import SyncManager

        sync_manager = SyncManager(notify_callback=MagicMock())

        with patch.object(scheduler, "add_job") as mock_add:
            register_daily_sync_job(sync_manager)

            mock_add.assert_called_once()
            assert mock_add.call_args.kwargs["id"] == DAILY_SYNC_JOB_ID

            trigger = mock_add.call_args.kwargs["trigger"]

            def trigger_value(trigger, name):
                return [
                    f for f in trigger.fields if f.name == name
                ][0].expressions[0].first

            assert trigger_value(trigger, "hour") == 11
            assert trigger_value(trigger, "minute") == 0


class SyncLogMock:
    """Mock simple pour SyncLog avec attributs sérialisables"""

    def __init__(
        self,
        timestamp_iso,
        status,
        success_count,
        error_count,
        message,
        otp_config_id=None,
        demarche_number=None,
    ):
        self.timestamp = datetime.fromisoformat(timestamp_iso)
        self.status = status
        self.success_count = success_count
        self.error_count = error_count
        self.message = message
        self.otp_config_id = otp_config_id
        self.demarche_number = demarche_number


class OtpConfigMock:
    """Mock simple pour OtpConfiguration avec attributs sérialisables"""

    def __init__(self, id, grist_user_id, grist_doc_id):
        self.id = id
        self.grist_user_id = grist_user_id
        self.grist_doc_id = grist_doc_id


WIDGET_TEST_CONFIG = {
    "otp_config_id": 7,
    "ds_api_token": "ds-token",
    "demarche_number": "123",
    "grist_base_url": "https://grist.example.com/api",
    "grist_api_key": "grist-key",
    "grist_doc_id": "docA",
    "grist_user_id": "userA",
}


class TestWidgetAuth:
    """Authentification des requêtes par le jeton widget."""

    PROTECTED = [
        ("post", "/api/config"),
        ("get", "/api/config"),
        ("delete", "/api/config?otp_config_id=7"),
        ("post", "/api/config/schedule"),
        ("delete", "/api/config/schedule"),
        ("get", "/api/config/schedule?otp_config_id=7"),
        ("post", "/api/sync"),
        ("post", "/api/config/test"),
        ("get", "/api/config/groups?otp_config_id=7"),
    ]

    @pytest.mark.parametrize("method,path", PROTECTED)
    def test_missing_token_returns_401(self, client, method, path):
        client.anonymous = True
        response = getattr(client, method)(path, json={})
        assert response.status_code == 401

    def test_malformed_token_returns_401(self, client):
        client.raw_token = "not-a-jwt"
        response = client.post(
            "/api/config", json={"grist_base_url": "https://grist.example.com/api"}
        )
        assert response.status_code == 401

    def test_rejected_token_returns_401(self, client):
        client.validation_error = WidgetTokenInvalidError("refusé")
        response = client.post(
            "/api/config", json={"grist_base_url": "https://grist.example.com/api"}
        )
        assert response.status_code == 401

    def test_grist_unavailable_returns_502(self, client):
        client.validation_error = WidgetTokenUnavailableError("réseau")
        response = client.post(
            "/api/config", json={"grist_base_url": "https://grist.example.com/api"}
        )
        assert response.status_code == 502

    @staticmethod
    def _stub_owned_config(monkeypatch, config):
        monkeypatch.setattr(
            "app.config_manager.load_config_by_id", lambda otp_config_id: config
        )

    def test_other_user_on_existing_config_returns_403(self, client, monkeypatch):
        self._stub_owned_config(monkeypatch, WIDGET_TEST_CONFIG)
        client.identity = {"userId": "userB", "docId": "docA", "readOnly": False}
        response = client.post("/api/config/schedule?otp_config_id=7")
        assert response.status_code == 403

    def test_other_document_on_existing_config_returns_403(self, client, monkeypatch):
        self._stub_owned_config(monkeypatch, WIDGET_TEST_CONFIG)
        client.identity = {"userId": "userA", "docId": "docB", "readOnly": False}
        response = client.post("/api/config/schedule?otp_config_id=7")
        assert response.status_code == 403

    def test_other_user_cannot_delete_config_returns_403(self, client, monkeypatch):
        self._stub_owned_config(monkeypatch, WIDGET_TEST_CONFIG)
        client.identity = {"userId": "userB", "docId": "docA", "readOnly": False}
        response = client.delete("/api/config?otp_config_id=7")
        assert response.status_code == 403

    def test_other_user_cannot_update_config_returns_403(self, client, monkeypatch):
        self._stub_owned_config(monkeypatch, WIDGET_TEST_CONFIG)
        client.identity = {"userId": "userB", "docId": "docA", "readOnly": False}
        response = client.post(
            "/api/config?otp_config_id=7",
            json={"grist_base_url": "https://grist.example.com/api"},
        )
        assert response.status_code == 403

    def test_editor_token_allows_write(self, client, monkeypatch):
        self._stub_owned_config(monkeypatch, WIDGET_TEST_CONFIG)
        monkeypatch.setattr(
            "app.sync_manager.start_sync",
            lambda config, auto=False, force_full_sync=False: "task-1",
        )
        response = client.post("/api/sync?otp_config_id=7")
        assert response.status_code == 200
        assert response.get_json()["success"] is True

    def test_readonly_token_rejected_on_write_returns_403(self, client, monkeypatch):
        self._stub_owned_config(monkeypatch, WIDGET_TEST_CONFIG)
        client.identity = {"userId": "userA", "docId": "docA", "readOnly": True}
        response = client.delete("/api/config?otp_config_id=7")
        assert response.status_code == 403

    def test_readonly_token_rejected_on_read_returns_403(self, client, monkeypatch):
        self._stub_owned_config(monkeypatch, WIDGET_TEST_CONFIG)
        client.identity = {"userId": "userA", "docId": "docA", "readOnly": True}
        response = client.get("/api/config/schedule?otp_config_id=7")
        assert response.status_code == 403

    @staticmethod
    def _stub_document_access(monkeypatch, *, document_info=None, error=None):
        """Simule la consultation du document ciblé par la clé API."""
        get_document_info = MagicMock()
        if error is not None:
            get_document_info.side_effect = error
        else:
            get_document_info.return_value = document_info
        grist_client = MagicMock()
        grist_client.return_value.get_document_info = get_document_info
        monkeypatch.setattr("grist.utils.GristClient", grist_client)

    @staticmethod
    def _http_error(status_code):
        response = requests.Response()
        response.status_code = status_code

        return requests.exceptions.HTTPError(response=response)

    def test_key_without_document_access_returns_403(self, client, monkeypatch):
        """La clé qui ne voit pas le document (404) est refusée avant la route."""
        self._stub_document_access(monkeypatch, error=self._http_error(404))
        save_config = MagicMock(return_value=True)
        monkeypatch.setattr("app.config_manager.save_config", save_config)
        response = client.post(
            "/api/config",
            json={
                "grist_base_url": "https://grist.example.com/api",
                "grist_api_key": "some-key",
            },
        )
        assert response.status_code == 403
        data = json.loads(response.data)
        assert "sans accès au document" in data["message"]
        save_config.assert_not_called()

    def test_key_document_lookup_unavailable_returns_502(self, client, monkeypatch):
        """Grist injoignable pendant la vérification de la clé : 502."""
        self._stub_document_access(
            monkeypatch, error=requests.exceptions.ConnectionError()
        )
        response = client.post(
            "/api/config",
            json={
                "grist_base_url": "https://grist.example.com/api",
                "grist_api_key": "some-key",
            },
        )
        assert response.status_code == 502

    def test_viewer_key_returns_403(self, client, monkeypatch):
        """Un accès lecture seule ne suffit pas pour synchroniser."""
        self._stub_document_access(monkeypatch, document_info={"access": "viewers"})
        save_config = MagicMock(return_value=True)
        monkeypatch.setattr("app.config_manager.save_config", save_config)
        response = client.post(
            "/api/config",
            json={
                "grist_base_url": "https://grist.example.com/api",
                "grist_api_key": "some-key",
            },
        )
        assert response.status_code == 403
        data = json.loads(response.data)
        assert "propriétaire" in data["message"]
        save_config.assert_not_called()

    def test_editor_key_returns_403(self, client, monkeypatch):
        """Un accès éditeur ne suffit pas : seule la sauvegarde d'une clé propriétaire est acceptée."""
        self._stub_document_access(monkeypatch, document_info={"access": "editors"})
        save_config = MagicMock(return_value=True)
        monkeypatch.setattr("app.config_manager.save_config", save_config)
        response = client.post(
            "/api/config",
            json={
                "grist_base_url": "https://grist.example.com/api",
                "grist_api_key": "some-key",
            },
        )
        assert response.status_code == 403
        data = json.loads(response.data)
        assert "propriétaire" in data["message"]
        save_config.assert_not_called()

    def test_missing_access_key_returns_403(self, client, monkeypatch):
        """Réponse de Grist sans niveau d'accès : la clé n'est pas propriétaire."""
        self._stub_document_access(monkeypatch, document_info={"name": "Doc"})
        save_config = MagicMock(return_value=True)
        monkeypatch.setattr("app.config_manager.save_config", save_config)
        response = client.post(
            "/api/config?otp_config_id=1",
            json={"grist_api_key": "some-key"},
        )
        assert response.status_code == 403
        assert "propriétaire" in json.loads(response.data)["message"]
        save_config.assert_not_called()

    def test_service_account_key_allows_save(self, client, monkeypatch):
        """La clé d'un compte de service doit pouvoir être enregistrée.

        /profile/user renvoie l'id du compte de service, pas celui de
        l'utilisateur du widget : seule la consultation du document compte.
        """
        grist_client = MagicMock()
        grist_client.return_value.get_document_info.return_value = {"access": "owners"}
        grist_client.return_value.get_profile.return_value = {
            "id": "service-account-42"
        }
        monkeypatch.setattr("grist.utils.GristClient", grist_client)
        monkeypatch.setattr(
            "app.config_manager.save_config", lambda config, grist_user_email=None: True
        )
        response = client.post(
            "/api/config?otp_config_id=1",
            json={"grist_api_key": "sa-key"},
        )
        assert response.status_code == 200

    def test_ids_come_from_identity_not_body(self, client, monkeypatch):
        saved = {}
        monkeypatch.setattr(
            "app.config_manager.save_config",
            lambda config, grist_user_email=None: saved.update(config) or True,
        )
        mock_db = MagicMock()
        mock_db.query.return_value.filter_by.return_value.first.return_value = MagicMock(
            id=42
        )
        monkeypatch.setattr("api.config.SessionLocal", lambda: mock_db)

        response = client.post(
            "/api/config",
            json={
                "ds_api_token": "ds",
                "demarche_number": "123",
                "grist_base_url": "https://grist.example.com/api",
                "grist_api_key": "key",
                "grist_user_id": "spoofed",
                "grist_doc_id": "spoofed",
            },
        )

        assert response.status_code == 200
        assert saved["grist_user_id"] == "userA"
        assert saved["grist_doc_id"] == "docA"

    def test_new_user_gets_empty_configs(self, client, monkeypatch):
        """Un nouvel utilisateur reçoit une configuration vide, après validation du jeton."""
        monkeypatch.setattr(
            "app.config_manager.load_config", lambda grist_user_id, grist_doc_id: []
        )
        validated_base_urls = []
        monkeypatch.setattr(
            "security.widget_auth.validate_widget_token",
            lambda token, base_url, doc_id: validated_base_urls.append(base_url)
            or {"userId": "newU", "docId": "newDoc", "readOnly": False},
        )
        client.identity = {"userId": "newU", "docId": "newDoc", "readOnly": False}

        response = client.get(
            "/api/config?grist_base_url=https://grist.example.com/api"
        )

        assert response.status_code == 200
        assert response.get_json() == {"configs": []}
        assert validated_base_urls == ["https://grist.example.com/api"]

    def test_config_get_without_base_url_is_rejected(self, client, monkeypatch):
        """Sans URL Grist connue, le jeton n'est pas vérifiable : la requête est refusée."""
        monkeypatch.setattr(
            "app.config_manager.load_config", lambda grist_user_id, grist_doc_id: []
        )
        client.identity = {"userId": "newU", "docId": "newDoc", "readOnly": False}

        response = client.get("/api/config")

        assert response.status_code == 400

    def test_config_get_unexpected_error_is_generic(self, client, monkeypatch):
        """Erreur inattendue au chargement : 500 avec message générique, sans le détail de l'exception."""
        calls = {"n": 0}

        def load_then_explode(grist_user_id, grist_doc_id):
            # 1er appel : le hook d'authentification ; 2e : la route elle-même
            calls["n"] += 1
            if calls["n"] > 1:
                raise RuntimeError("connexion perdue: détail interne")
            return []

        monkeypatch.setattr("app.config_manager.load_config", load_then_explode)
        client.identity = {"userId": "u", "docId": "d", "readOnly": False}

        response = client.get(
            "/api/config?grist_base_url=https://grist.example.com/api"
        )

        assert response.status_code == 500
        data = response.get_json()
        assert data["success"] is False
        assert data["message"] == "Une erreur interne est survenue."
        assert "connexion perdue" not in response.get_data(as_text=True)

    def test_config_load_failure_is_rejected(self, client, monkeypatch):
        """Le contrôle d'appartenance exige le chargement : une erreur le fait échouer."""

        def explode(otp_config_id):
            raise RuntimeError("connexion perdue")

        monkeypatch.setattr("app.config_manager.load_config_by_id", explode)

        response = client.get("/api/config/schedule?otp_config_id=7")

        assert response.status_code == 500
        assert response.get_json()["message"] == "Configuration indisponible"

    @patch("api.config.SessionLocal")
    def test_missing_config_reaches_the_route(self, mock_session, client, monkeypatch):
        """Une configuration absente n'est pas une erreur de chargement : la route répond 404."""
        mock_session.return_value.query.return_value.filter_by.return_value.first.\
            return_value = None

        def missing(otp_config_id):
            raise ConfigNotFoundError("Configuration non trouvée (id=999)")

        monkeypatch.setattr("app.config_manager.load_config_by_id", missing)

        response = client.delete("/api/config?otp_config_id=999")

        assert response.status_code == 404

    @patch("api.config.SessionLocal")
    def test_zero_config_id_is_treated_as_missing(
        self, mock_session, client, monkeypatch
    ):
        """otp_config_id=0 désigne une configuration inexistante : la route répond 404."""
        monkeypatch.setattr(
            "configuration.config_manager.DatabaseManager.get_connection",
            MagicMock(),
        )
        mock_session.return_value.query.return_value.filter_by.return_value.first.\
            return_value = None

        response = client.get("/api/config/schedule?otp_config_id=0")

        assert response.status_code == 404
        assert response.get_json()["message"] == "Configuration non trouvée (id=0)"

    def test_stored_base_url_is_used_over_request_param(self, client, monkeypatch):
        """L'URL de vérification vient de la config stockée, pas du paramètre de l'appelant."""
        validated_base_urls = []
        monkeypatch.setattr(
            "security.widget_auth.validate_widget_token",
            lambda token, base_url, doc_id: validated_base_urls.append(base_url)
            or {"userId": "userA", "docId": "docA", "readOnly": False},
        )

        response = client.get("/api/config?grist_base_url=https://evil.example.com/api")

        assert response.status_code == 200
        assert validated_base_urls == ["https://grist.example.com/api"]

    def test_stored_config_load_failure_is_rejected(self, client, monkeypatch):
        """Une erreur de chargement de la config stockée ne retombe pas sur l'URL fournie."""

        def explode(grist_user_id, grist_doc_id):
            raise RuntimeError("connexion perdue")

        monkeypatch.setattr("app.config_manager.load_config", explode)

        response = client.get(
            "/api/config?grist_base_url=https://grist.example.com/api"
        )

        assert response.status_code == 500
        assert response.get_json()["message"] == "Configuration indisponible"

    @patch("api.config.require_demarche_access")
    def test_new_user_demarches_test_with_base_url_header(
        self, mock_test, client, monkeypatch
    ):
        """Un nouvel utilisateur présente l'en-tête X-Grist-Base-Url : le test DN passe."""
        monkeypatch.setattr(
            "app.config_manager.load_config", lambda grist_user_id, grist_doc_id: []
        )
        validated_base_urls = []
        monkeypatch.setattr(
            "security.widget_auth.validate_widget_token",
            lambda token, base_url, doc_id: validated_base_urls.append(base_url)
            or {"userId": "newU", "docId": "newDoc", "readOnly": False},
        )
        client.identity = {"userId": "newU", "docId": "newDoc", "readOnly": False}
        mock_test.return_value = {"number": 123, "title": "Titre démarche"}

        response = client.post(
            "/api/config/test",
            data=json.dumps(
                {
                    "type": "demarches",
                    "api_token": "token",
                    "demarche_number": "123",
                }
            ),
            content_type="application/json",
            headers={"X-Grist-Base-Url": "https://grist.example.com/api"},
        )

        assert response.status_code == 200
        assert validated_base_urls == ["https://grist.example.com/api"]
        mock_test.assert_called_once_with("token", "123")

    @patch("api.config.require_demarche_access")
    def test_body_base_url_serves_new_user(self, mock_test, client, monkeypatch):
        """L'URL fournie dans le corps reste une source valide pour un nouvel utilisateur."""
        monkeypatch.setattr(
            "app.config_manager.load_config", lambda grist_user_id, grist_doc_id: []
        )
        validated_base_urls = []
        monkeypatch.setattr(
            "security.widget_auth.validate_widget_token",
            lambda token, base_url, doc_id: validated_base_urls.append(base_url)
            or {"userId": "newU", "docId": "newDoc", "readOnly": False},
        )
        client.identity = {"userId": "newU", "docId": "newDoc", "readOnly": False}
        mock_test.return_value = {"number": 123, "title": "Titre démarche"}

        response = client.post(
            "/api/config/test",
            data=json.dumps(
                {
                    "type": "demarches",
                    "api_token": "token",
                    "demarche_number": "123",
                    "grist_base_url": "https://grist.example.com/api",
                }
            ),
            content_type="application/json",
        )

        assert response.status_code == 200
        assert validated_base_urls == ["https://grist.example.com/api"]

    def test_stored_base_url_is_used_over_header(self, client, monkeypatch):
        """L'URL de vérification vient de la config stockée, pas de l'en-tête de l'appelant."""
        validated_base_urls = []
        monkeypatch.setattr(
            "security.widget_auth.validate_widget_token",
            lambda token, base_url, doc_id: validated_base_urls.append(base_url)
            or {"userId": "userA", "docId": "docA", "readOnly": False},
        )

        response = client.get(
            "/api/config",
            headers={"X-Grist-Base-Url": "https://evil.example.com/api"},
        )

        assert response.status_code == 200
        assert validated_base_urls == ["https://grist.example.com/api"]


FOREIGN_CONFIG = {
    "otp_config_id": 42,
    "ds_api_token": "ds-token-42",
    "demarche_number": "999",
    "grist_base_url": "https://grist.example.com/api",
    "grist_api_key": "grist-key-42",
    "grist_doc_id": "docTiers",
    "grist_user_id": "userTiers",
}


class TestWidgetAuthConfigIdBypass:
    """Régression finding ANSSI n°1 (CWE-639) : divergence de sources sur otp_config_id.

    Tests de régression défensifs (données factices) : le hook d'authentification
    lit l'identifiant dans la query, la route le relit dans le corps. Un
    identifiant illisible ou divergent en query ne doit pas désactiver le
    contrôle d'identité : la requête doit être refusée (400) avant toute
    exécution, et la configuration tierce (id 42) ne doit jamais être chargée
    ni utilisée par la route.
    """

    @staticmethod
    def _stub_configs(monkeypatch):
        """load_config_by_id tracé : config 7 = le demandeur, config 42 = un tiers."""
        load = MagicMock(
            side_effect=lambda otp_config_id: {
                7: dict(WIDGET_TEST_CONFIG),
                42: dict(FOREIGN_CONFIG),
            }[otp_config_id]
        )
        monkeypatch.setattr("app.config_manager.load_config_by_id", load)
        return load

    @pytest.mark.parametrize("query_id", ["abc", "7"])
    def test_start_sync_divergent_sources_returns_400(
        self, client, monkeypatch, query_id
    ):
        load = self._stub_configs(monkeypatch)
        start_sync = MagicMock(return_value="task-42")
        monkeypatch.setattr("app.sync_manager.start_sync", start_sync)

        response = client.post(
            f"/api/sync?otp_config_id={query_id}",
            json={"otp_config_id": 42, "force_full_sync": False},
        )

        assert response.status_code == 400
        start_sync.assert_not_called()
        assert call(42) not in load.call_args_list

    @pytest.mark.parametrize("query_id", ["abc", "7"])
    @patch("api.config.SessionLocal")
    def test_schedule_post_divergent_sources_returns_400(
        self, mock_session, client, monkeypatch, query_id
    ):
        self._stub_configs(monkeypatch)
        mock_db = mock_session.return_value
        mock_config = (
            mock_db.query.return_value.filter_by.return_value.first.return_value
        )
        mock_config.id = 42
        mock_config.grist_api_key = "grist-key-42"

        response = client.post(
            f"/api/config/schedule?otp_config_id={query_id}", json={"otp_config_id": 42}
        )

        assert response.status_code == 400
        mock_db.commit.assert_not_called()

    @pytest.mark.parametrize("query_id", ["abc", "7"])
    @patch("api.config.SessionLocal")
    def test_schedule_delete_divergent_sources_returns_400(
        self, mock_session, client, monkeypatch, query_id
    ):
        self._stub_configs(monkeypatch)
        mock_db = mock_session.return_value
        mock_config = (
            mock_db.query.return_value.filter_by.return_value.first.return_value
        )
        mock_config.id = 42

        response = client.delete(
            f"/api/config/schedule?otp_config_id={query_id}", json={"otp_config_id": 42}
        )

        assert response.status_code == 400
        mock_db.commit.assert_not_called()

    @pytest.mark.parametrize("query_id", ["abc", "7"])
    @patch("api.config.require_demarche_access")
    def test_test_connection_demarches_divergent_sources_returns_400(
        self, mock_access, client, monkeypatch, query_id
    ):
        load = self._stub_configs(monkeypatch)
        mock_access.return_value = {"number": 999, "title": "Démarche tierce"}

        response = client.post(
            f"/api/config/test?otp_config_id={query_id}",
            json={"type": "demarches", "demarche_number": "999", "otp_config_id": 42},
        )

        assert response.status_code == 400
        mock_access.assert_not_called()
        assert call(42) not in load.call_args_list

    @pytest.mark.parametrize("query_id", ["abc", "7"])
    @patch("api.config.check_grist_key")
    def test_test_connection_grist_divergent_sources_returns_400(
        self, mock_check, client, monkeypatch, query_id
    ):
        load = self._stub_configs(monkeypatch)
        mock_check.return_value = (True, "ok")

        response = client.post(
            f"/api/config/test?otp_config_id={query_id}",
            json={"type": "grist", "otp_config_id": 42},
        )

        assert response.status_code == 400
        mock_check.assert_not_called()
        assert call(42) not in load.call_args_list

    def test_config_id_in_body_returns_400(self, client, monkeypatch):
        """Le corps n'est jamais une source d'identifiant : 400, même avec un ID en query."""
        self._stub_configs(monkeypatch)

        response = client.post(
            "/api/sync?otp_config_id=42", json={"otp_config_id": 42}
        )

        assert response.status_code == 400

    def test_start_sync_executes_hook_authorized_config(self, client, monkeypatch):
        """La route exécute la configuration autorisée par le hook, pas celle du corps."""
        load = self._stub_configs(monkeypatch)
        start_sync = MagicMock(return_value="task-7")
        monkeypatch.setattr("app.sync_manager.start_sync", start_sync)

        response = client.post(
            "/api/sync?otp_config_id=7", json={"force_full_sync": False}
        )

        assert response.status_code == 200
        start_sync.assert_called_once()
        assert start_sync.call_args.args[0]["otp_config_id"] == 7
        assert call(42) not in load.call_args_list

    @patch("api.config.require_demarche_access")
    def test_test_connection_uses_hook_authorized_config(
        self, mock_access, client, monkeypatch
    ):
        """Sans token fourni, le test DN utilise le token de la config autorisée."""
        self._stub_configs(monkeypatch)
        mock_access.return_value = {"number": 123, "title": "Titre démarche"}

        response = client.post(
            "/api/config/test?otp_config_id=7",
            json={"type": "demarches", "demarche_number": "123"},
        )

        assert response.status_code == 200
        mock_access.assert_called_once_with("ds-token", "123")


class TestGristKeyAccessField:
    """Champ grist_key_access sur GET /api/config (niveau d'accès de la clé)."""

    @staticmethod
    def _config_from_response(response):
        assert response.status_code == 200
        return response.get_json()["configs"][0]

    @staticmethod
    def _stub_document_access(monkeypatch, *, document_info=None, error=None):
        grist_client = MagicMock()
        if error is not None:
            grist_client.return_value.get_document_info.side_effect = error
        else:
            grist_client.return_value.get_document_info.return_value = document_info
        monkeypatch.setattr("grist.utils.GristClient", grist_client)
        return grist_client

    def test_grist_key_access_reports_owners(self, client):
        """La config stockée expose le niveau d'accès fourni par Grist, sans la clé."""
        response = client.get("/api/config")

        config = self._config_from_response(response)
        assert config["grist_key_access"] == "owners"
        assert config["has_grist_key"] is True
        assert "grist_api_key" not in config

    def test_grist_key_access_reports_viewer(self, client, monkeypatch):
        """Une clé rétrogradée viewer apparaît explicitement dans la réponse."""
        self._stub_document_access(monkeypatch, document_info={"access": "viewers"})

        response = client.get("/api/config")

        assert self._config_from_response(response)["grist_key_access"] == "viewers"

    def test_grist_key_access_reports_no_access(self, client, monkeypatch):
        """Une clé qui ne voit plus le document (404) apparaît comme sans accès."""
        not_found = requests.Response()
        not_found.status_code = 404
        self._stub_document_access(
            monkeypatch, error=requests.exceptions.HTTPError(response=not_found)
        )

        response = client.get("/api/config")

        assert self._config_from_response(response)["grist_key_access"] == "no-access"

    def test_grist_key_access_absent_without_key(self, client, monkeypatch):
        """Sans clé enregistrée, le champ n'est pas produit (rien à vérifier)."""
        monkeypatch.setattr(
            "app.config_manager.load_config",
            lambda grist_user_id, grist_doc_id: [
                {
                    "otp_config_id": 1,
                    "demarche_number": "123",
                    "grist_base_url": "https://grist.example.com/api",
                    "grist_doc_id": "docA",
                    "grist_user_id": "userA",
                }
            ],
        )

        response = client.get("/api/config")

        config = self._config_from_response(response)
        assert "grist_key_access" not in config
        assert config["has_grist_key"] is False

    def test_grist_key_access_is_cached(self, client, monkeypatch):
        """Deux lectures successives n'interrogent Grist qu'une seule fois."""
        grist_client = self._stub_document_access(
            monkeypatch, document_info={"access": "owners"}
        )

        first = client.get("/api/config")
        second = client.get("/api/config")

        assert self._config_from_response(first)["grist_key_access"] == "owners"
        assert self._config_from_response(second)["grist_key_access"] == "owners"
        assert grist_client.return_value.get_document_info.call_count == 1

    def test_grist_key_access_unavailable_on_error(self, client, monkeypatch):
        """Une erreur réseau côté Grist produit un niveau explicite, sans casser le GET."""
        self._stub_document_access(monkeypatch, error=ConnectionError("réseau"))

        response = client.get("/api/config")

        assert (
            self._config_from_response(response)["grist_key_access"] == "unavailable"
        )


def _complete_config(otp_config_id, demarche_number):
    return {
        "otp_config_id": otp_config_id,
        "ds_api_token": "token",
        "demarche_number": demarche_number,
        "grist_api_key": "key",
        "grist_base_url": "https://grist.example.com/api",
        "grist_doc_id": "docA",
        "grist_user_id": "userA",
    }


class TestApiStartSyncAll:
    """
    POST /api/start-sync-all : « Tout synchroniser ».
    load_config est remplacé sur l'instance de l'app : la route l'appelle par
    elle, alors que la classe importée ici peut différer après un rechargement
    de module par d'autres suites.
    """

    @patch.object(sync_manager, "start_sync_series")
    def test_starts_series_with_complete_configs_only(
        self, mock_start_series, client, monkeypatch
    ):
        """Seules les démarches complètes sont envoyées"""
        incomplete = {**_complete_config(2, "222"), "ds_api_token": ""}
        configs = [_complete_config(3, "333"), incomplete, _complete_config(1, "111")]
        monkeypatch.setattr(
            app_module.config_manager,
            "load_config",
            lambda grist_user_id, grist_doc_id: [dict(c) for c in configs],
        )
        mock_start_series.return_value = ["task_1", "task_2"]

        response = client.post("/api/sync/all")

        assert response.status_code == 200
        data = json.loads(response.data)
        assert data["success"] is True
        assert data["syncs"] == [
            {"otp_config_id": 3, "demarche_number": "333", "task_id": "task_1"},
            {"otp_config_id": 1, "demarche_number": "111", "task_id": "task_2"},
        ]
        series_key, sent_configs = mock_start_series.call_args.args
        assert series_key == ("userA", "docA")
        assert [c["otp_config_id"] for c in sent_configs] == [3, 1]

    @patch.object(sync_manager, "start_sync_series")
    def test_series_keeps_load_config_order(
        self, mock_start_series, client, monkeypatch
    ):
        """
        La série suit l'ordre de load_config (la plus récente d'abord, comme à
        l'écran, vérifié sur base réelle) sans le retrier
        """
        configs = [
            _complete_config(5, "555"),
            _complete_config(12, "1212"),
            _complete_config(8, "888"),
        ]
        monkeypatch.setattr(
            app_module.config_manager,
            "load_config",
            lambda grist_user_id, grist_doc_id: [dict(c) for c in configs],
        )
        mock_start_series.return_value = ["task_1", "task_2", "task_3"]

        client.post("/api/sync/all")

        _, sent_configs = mock_start_series.call_args.args
        assert [c["otp_config_id"] for c in sent_configs] == [5, 12, 8]

    @patch.object(sync_manager, "start_sync_series")
    def test_loads_configs_of_token_identity(
        self, mock_start_series, client, monkeypatch
    ):
        """Les démarches sont celles de l'utilisateur et du document du jeton widget"""
        load_config = MagicMock(return_value=[_complete_config(1, "111")])
        monkeypatch.setattr(app_module.config_manager, "load_config", load_config)
        mock_start_series.return_value = ["task_1"]

        client.post("/api/sync/all")

        load_config.assert_any_call(grist_user_id="userA", grist_doc_id="docA")

    @patch.object(sync_manager, "start_sync_series")
    def test_no_config_to_sync(self, mock_start_series, client, monkeypatch):
        """Sans démarche sauvegardée et complète : 400, aucune série démarrée"""
        monkeypatch.setattr(
            app_module.config_manager,
            "load_config",
            lambda grist_user_id, grist_doc_id: [{"otp_config_id": None}],
        )

        response = client.post("/api/sync/all")

        assert response.status_code == 400
        assert json.loads(response.data)["success"] is False
        mock_start_series.assert_not_called()

    @patch.object(sync_manager, "start_sync_series")
    def test_series_already_running(self, mock_start_series, client):
        """Une synchro déjà en cours sur le document : 409"""
        mock_start_series.side_effect = DocumentSyncBusyError()

        response = client.post("/api/sync/all")

        assert response.status_code == 409
        data = json.loads(response.data)
        assert data["success"] is False
        assert data["message"] == (
            "Une synchronisation est déjà en cours sur ce document Grist. "
            "Réessayez quand elle sera terminée."
        )

    @patch.object(sync_manager, "start_sync_series")
    def test_series_too_many_syncs(self, mock_start_series, client):
        """Plafond de synchros simultanées atteint : 429"""
        mock_start_series.side_effect = TooManySyncsError()

        response = client.post("/api/sync/all")

        assert response.status_code == 429
        data = json.loads(response.data)
        assert data["success"] is False
        assert data["message"] == (
            "Trop de synchronisations en cours. Réessayez dans quelques minutes."
        )

    @patch.object(sync_manager, "start_sync_series")
    def test_unexpected_error(self, mock_start_series, client):
        """Erreur inattendue : 500 avec message générique"""
        mock_start_series.side_effect = RuntimeError("boom")

        response = client.post("/api/sync/all")

        assert response.status_code == 500
        assert json.loads(response.data)["message"] == "Erreur interne du serveur"


class TestApiSyncLogLatestByDemarche:
    """
    GET /api/sync/latest/by-demarche : dernière synchro de chaque démarche,
    pour le tableau affiché au chargement. La requête SQL elle-même est
    vérifiée sur base réelle (tests/python/db/test_app.py).
    """

    def _stub_configs(self, monkeypatch, configs):
        monkeypatch.setattr(
            app_module.config_manager,
            "load_config",
            lambda grist_user_id, grist_doc_id: [dict(c) for c in configs],
        )

    def _stub_latest_syncs(self, mock_session, syncs):
        mock_session.return_value.scalars.return_value = syncs

    @staticmethod
    def _sync_log(otp_config_id, **overrides):
        fields = {
            "otp_config_id": otp_config_id,
            "timestamp": datetime(2026, 11, 2, 13, 41, tzinfo=timezone.utc),
            "status": "success",
            "success_count": 14,
            "error_count": 0,
            "message": "Synchronisation terminée",
            "auto": True,
        }
        return SimpleNamespace(**{**fields, **overrides})

    @patch("api.sync.SessionLocal")
    def test_returns_latest_sync_of_each_demarche_in_load_config_order(
        self, mock_session, client, monkeypatch
    ):
        """Une ligne par démarche synchronisée, dans l'ordre de load_config"""
        self._stub_configs(
            monkeypatch, [_complete_config(3, "333"), _complete_config(1, "111")]
        )
        self._stub_latest_syncs(
            mock_session,
            [
                self._sync_log(1),
                self._sync_log(3, status="error", message="Token DN périmé", auto=False),
            ],
        )

        response = client.get("/api/sync/latest/by-demarche")

        assert response.status_code == 200
        data = json.loads(response.data)
        assert data["success"] is True
        assert data["syncs"] == [
            {
                "otp_config_id": 3,
                "demarche_number": "333",
                "timestamp": "2026-11-02T14:41:00",
                "status": "error",
                "success_count": 14,
                "error_count": 0,
                "message": "Token DN périmé",
                "auto": False,
            },
            {
                "otp_config_id": 1,
                "demarche_number": "111",
                "timestamp": "2026-11-02T14:41:00",
                "status": "success",
                "success_count": 14,
                "error_count": 0,
                "message": "Synchronisation terminée",
                "auto": True,
            },
        ]
        mock_session.return_value.close.assert_called_once()

    @patch("api.sync.SessionLocal")
    def test_skips_demarches_never_synced(self, mock_session, client, monkeypatch):
        """Une démarche sans synchro n'a pas de ligne"""
        self._stub_configs(
            monkeypatch, [_complete_config(1, "111"), _complete_config(2, "222")]
        )
        self._stub_latest_syncs(mock_session, [self._sync_log(2)])

        response = client.get("/api/sync/latest/by-demarche")

        data = json.loads(response.data)
        assert [sync["otp_config_id"] for sync in data["syncs"]] == [2]

    @patch("api.sync.SessionLocal")
    def test_reads_saved_demarches_of_the_widget_identity(
        self, mock_session, client, monkeypatch
    ):
        """Seules les démarches sauvegardées de l'utilisateur et du document sont lues"""
        load_calls = []

        def fake_load_config(grist_user_id, grist_doc_id):
            load_calls.append((grist_user_id, grist_doc_id))
            return [_complete_config(4, "444"), {"otp_config_id": None}]

        monkeypatch.setattr(app_module.config_manager, "load_config", fake_load_config)
        self._stub_latest_syncs(mock_session, [])

        response = client.get("/api/sync/latest/by-demarche")

        assert json.loads(response.data) == {"success": True, "syncs": []}
        assert ("userA", "docA") in load_calls

    @patch("api.sync.SessionLocal")
    def test_internal_error_returns_generic_message(
        self, mock_session, client, monkeypatch
    ):
        """Une erreur de lecture ne renvoie pas son détail au client"""
        self._stub_configs(monkeypatch, [_complete_config(1, "111")])
        mock_session.return_value.scalars.side_effect = RuntimeError(
            "connexion perdue: postgresql://secret"
        )

        response = client.get("/api/sync/latest/by-demarche")

        assert response.status_code == 500
        assert json.loads(response.data) == {
            "success": False,
            "message": "Erreur interne du serveur",
        }
        mock_session.return_value.close.assert_called_once()


class TestApiSyncLatestByDocument:
    """GET /api/sync/latest/by-document : dernières synchros de chaque démarche du
    document du jeton widget, lisibles même sans aucune configuration sauvegardée."""

    BASE_URL_HEADERS = {"X-Grist-Base-Url": "https://grist.example.com/api"}

    def _no_saved_config(self, monkeypatch):
        monkeypatch.setattr(
            app_module.config_manager,
            "load_config",
            lambda grist_user_id, grist_doc_id: [],
        )

    def _stub_latest_syncs(self, mock_session, syncs):
        mock_session.return_value.scalars.return_value = syncs

    @staticmethod
    def _sync_log(demarche_number, **overrides):
        fields = {
            "demarche_number": demarche_number,
            "timestamp": datetime(2026, 11, 2, 13, 41, tzinfo=timezone.utc),
            "status": "success",
            "success_count": 14,
            "error_count": 0,
            "message": "Synchronisation terminée",
            "auto": True,
        }
        return SimpleNamespace(**{**fields, **overrides})

    @patch("api.sync.SessionLocal")
    def test_returns_latest_sync_of_each_demarche_without_any_saved_config(
        self, mock_session, client, monkeypatch
    ):
        """Une ligne par démarche du document, même sans configuration sauvegardée"""
        self._no_saved_config(monkeypatch)
        self._stub_latest_syncs(
            mock_session,
            [
                self._sync_log("111"),
                self._sync_log(
                    "222", status="error", message="Token DN périmé", auto=False
                ),
            ],
        )

        response = client.get(
            "/api/sync/latest/by-document", headers=self.BASE_URL_HEADERS
        )

        assert response.status_code == 200
        data = json.loads(response.data)
        assert data["success"] is True
        assert data["syncs"] == [
            {
                "demarche_number": "111",
                "timestamp": "2026-11-02T14:41:00",
                "status": "success",
                "success_count": 14,
                "error_count": 0,
                "message": "Synchronisation terminée",
                "auto": True,
            },
            {
                "demarche_number": "222",
                "timestamp": "2026-11-02T14:41:00",
                "status": "error",
                "success_count": 14,
                "error_count": 0,
                "message": "Token DN périmé",
                "auto": False,
            },
        ]
        mock_session.return_value.close.assert_called_once()

    @patch("api.sync.SessionLocal")
    def test_uses_doc_id_from_widget_identity_not_from_query(
        self, mock_session, client, monkeypatch
    ):
        """Le document filtré est celui de l'identité validée du jeton, jamais un
        paramètre de requête"""
        self._no_saved_config(monkeypatch)
        self._stub_latest_syncs(mock_session, [])

        response = client.get(
            "/api/sync/latest/by-document?grist_doc_id=pirate-doc",
            headers=self.BASE_URL_HEADERS,
        )

        assert response.status_code == 200
        statements = [
            call_.args[0] for call_ in mock_session.return_value.scalars.call_args_list
        ]
        compiled = "\n".join(
            str(statement.compile(compile_kwargs={"literal_binds": True}))
            for statement in statements
        )
        assert "'docA'" in compiled
        assert "pirate-doc" not in compiled

    @patch("api.sync.SessionLocal")
    def test_response_exposes_no_config_id_no_user_id_no_error_details(
        self, mock_session, client, monkeypatch
    ):
        """Ni otp_config_id, ni grist_user_id, ni le détail des erreurs par dossier"""
        self._no_saved_config(monkeypatch)
        self._stub_latest_syncs(mock_session, [self._sync_log("111")])

        response = client.get(
            "/api/sync/latest/by-document", headers=self.BASE_URL_HEADERS
        )

        assert response.status_code == 200
        assert set(json.loads(response.data)["syncs"][0]) == {
            "demarche_number",
            "timestamp",
            "status",
            "success_count",
            "error_count",
            "message",
            "auto",
        }

    @patch("api.sync.SessionLocal")
    def test_no_sync_returns_empty_list(self, mock_session, client, monkeypatch):
        """Document sans historique → liste vide, toujours sans configuration"""
        self._no_saved_config(monkeypatch)
        self._stub_latest_syncs(mock_session, [])

        response = client.get(
            "/api/sync/latest/by-document", headers=self.BASE_URL_HEADERS
        )

        assert response.status_code == 200
        assert json.loads(response.data) == {"success": True, "syncs": []}

    @patch("api.sync.SessionLocal")
    def test_internal_error_returns_generic_message(
        self, mock_session, client, monkeypatch
    ):
        """Une erreur de lecture ne renvoie pas son détail au client"""
        self._no_saved_config(monkeypatch)
        mock_session.return_value.scalars.side_effect = RuntimeError(
            "connexion perdue: postgresql://secret"
        )

        response = client.get(
            "/api/sync/latest/by-document", headers=self.BASE_URL_HEADERS
        )

        assert response.status_code == 500
        assert json.loads(response.data) == {
            "success": False,
            "message": "Erreur interne du serveur",
        }
        mock_session.return_value.close.assert_called_once()

    def test_requires_widget_token(self, client):
        client.anonymous = True

        response = client.get("/api/sync/latest/by-document")

        assert response.status_code == 401

    def test_read_only_widget_token_is_refused(self, client):
        client.identity = {**DEFAULT_IDENTITY, "readOnly": True}

        response = client.get(
            "/api/sync/latest/by-document", headers=self.BASE_URL_HEADERS
        )

        assert response.status_code == 403


class TestShutdownBackgroundTasks:
    """Arrêt de l'application"""

    def test_garde_ferme_avant_d_attendre_le_sequenceur(self):
        """Une synchro auto en attente d'un document abandonne avant que le
        séquenceur, qui attend l'étape en cours, ne soit arrêté"""
        from app import _shutdown_background_tasks

        calls = MagicMock()
        with (
            patch("app.scheduler", calls.scheduler),
            patch("app.sequencer", calls.sequencer),
            patch("app.sync_manager", calls.sync_manager),
        ):
            _shutdown_background_tasks()

        names = [call[0] for call in calls.mock_calls]
        assert names.index("sync_manager.guard.close") < names.index(
            "sequencer.shutdown"
        )
