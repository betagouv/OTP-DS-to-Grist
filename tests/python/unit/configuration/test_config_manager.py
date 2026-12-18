import pytest
import os
from unittest.mock import patch, MagicMock
from configuration.config_manager import ConfigManager
from configuration.exceptions import ConfigIncompleteError, ConfigNotFoundError
from grist.exceptions import GristBaseUrlImmutableError, GristBaseUrlNotAllowedError


class TestConfigManager:
    """Tests unitaires pour la classe ConfigManager"""

    @patch("configuration.config_manager.Fernet")
    @patch.dict(os.environ, {"ENCRYPTION_KEY": "test_key"})
    def test_encrypt_decrypt_value(self, mock_fernet):
        """Test du chiffrement et déchiffrement d'une valeur"""
        # Mock Fernet
        mock_fernet_instance = MagicMock()
        mock_fernet_instance.encrypt.return_value = b"encrypted_data"
        mock_fernet_instance.decrypt.return_value = b"test_sensitive_data"
        mock_fernet.return_value = mock_fernet_instance

        original_value = "test_sensitive_data"

        # Chiffrement
        encrypted = ConfigManager.encrypt_value(original_value)
        assert encrypted == "encrypted_data"

        # Déchiffrement
        decrypted = ConfigManager.decrypt_value(encrypted)
        assert decrypted == "test_sensitive_data"

        # Vérifier que Fernet a été appelé correctement
        mock_fernet.assert_called_with(b"test_key")

    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_encrypt_empty_value(self):
        """Test du chiffrement d'une valeur vide"""
        encrypted = ConfigManager.encrypt_value("")
        assert encrypted == ""

        encrypted = ConfigManager.encrypt_value(None)
        assert encrypted is None

    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_decrypt_empty_value(self):
        """Test du déchiffrement d'une valeur vide"""
        decrypted = ConfigManager.decrypt_value("")
        assert decrypted == ""

        decrypted = ConfigManager.decrypt_value(None)
        assert decrypted is None

    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_decrypt_unencrypted_value(self):
        """Test du déchiffrement d'une valeur non chiffrée (doit lever ValueError)"""
        with pytest.raises(ValueError, match="Échec du déchiffrement"):
            ConfigManager.decrypt_value("unencrypted_value")

    @patch.dict(os.environ, {"ENCRYPTION_KEY": ""})
    def test_get_encryption_key_missing(self):
        """Test d'erreur quand la clé de chiffrement est manquante"""
        with pytest.raises(ValueError, match='"ENCRYPTION_KEY" non définie'):
            ConfigManager.get_encryption_key()

    @patch("configuration.config_manager.DatabaseManager")
    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_load_config_existing(self, mock_db_manager):
        """Test du chargement d'une configuration existante - retourne une liste"""
        # Mock de la connexion DB
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_db_manager.get_connection.return_value = mock_conn

        # Mock des données retournées par la DB - liste de tuples (fetchall)
        mock_cursor.fetchall.return_value = [
            (
                1,  # id (otp_config_id)
                "encrypted_token",  # ds_api_token (à déchiffrer)
                "12345",  # demarche_number
                "https://test.grist.com",  # grist_base_url
                "encrypted_key",  # grist_api_key (à déchiffrer)
                "test_doc",  # grist_doc_id
                "test_user",  # grist_user_id
                "2023-01-01",  # filter_date_start
                "2023-12-31",  # filter_date_end
                "status1,status2",  # filter_statuses
                "group1,group2",  # filter_groups
            )
        ]

        # Mock des méthodes de déchiffrement
        with patch.object(
            ConfigManager, "decrypt_value", side_effect=lambda x: f"decrypted_{x}"
        ):
            config_manager = ConfigManager("dummy_url")
            configs = config_manager.load_config("test_user", "test_doc")

        # Vérifications - c'est une liste
        assert isinstance(configs, list)
        assert len(configs) == 1

        config = configs[0]  # Prendre la première config
        assert config["otp_config_id"] == 1
        assert config["ds_api_token"] == "decrypted_encrypted_token"
        assert config["demarche_number"] == "12345"
        assert config["grist_base_url"] == "https://test.grist.com"
        assert config["grist_api_key"] == "decrypted_encrypted_key"
        assert config["grist_doc_id"] == "test_doc"
        assert config["grist_user_id"] == "test_user"
        assert config["filter_date_start"] == "2023-01-01"
        assert config["filter_date_end"] == "2023-12-31"
        assert config["filter_statuses"] == "status1,status2"
        assert config["filter_groups"] == "group1,group2"

        # Vérifier que la requête SQL a été appelée correctement
        mock_cursor.execute.assert_called_once()
        call_args = mock_cursor.execute.call_args[0]
        assert "SELECT id," in call_args[0]
        assert "FROM otp_configurations" in call_args[0]
        assert call_args[1] == ("test_user", "test_doc")

    @patch("configuration.config_manager.DatabaseManager")
    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_load_config_not_found(self, mock_db_manager):
        """Aucune configuration enregistrée : liste vide"""
        # Mock de la connexion DB
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_db_manager.get_connection.return_value = mock_conn

        # Mock : aucune ligne trouvée (fetchall retourne liste vide)
        mock_cursor.fetchall.return_value = []

        config_manager = ConfigManager("dummy_url")
        configs = config_manager.load_config("test_user", "test_doc")

        assert configs == []

    @patch("configuration.config_manager.DatabaseManager")
    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_load_config_invalid_params(self, mock_db_manager):
        """Test d'erreur avec des paramètres invalides"""
        config_manager = ConfigManager("dummy_url")
        with pytest.raises(Exception, match="No grist user id or doc id"):
            config_manager.load_config("", "")

        with pytest.raises(Exception, match="No grist user id or doc id"):
            config_manager.load_config(None, "test_doc")

    @patch("configuration.config_manager.DatabaseManager")
    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_save_config_update_existing(self, mock_db_manager):
        """Test de la sauvegarde (mise à jour par ID)"""
        # Mock de la connexion DB
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_db_manager.get_connection.return_value = mock_conn

        # Mock : config existe avec tokens existants
        mock_cursor.fetchone.return_value = [
            "existing_encrypted_token",
            "existing_encrypted_key",
            "https://test.grist.com",
        ]

        with (
            patch.object(
                ConfigManager, "encrypt_value", side_effect=lambda x: f"encrypted_{x}"
            ),
            patch.object(
                ConfigManager, "decrypt_value", side_effect=lambda x: f"decrypted_{x}"
            ),
            patch.object(
                ConfigManager, "fetch_and_store_grist_user_email"
            ) as mock_fetch,
        ):
            config_manager = ConfigManager("dummy_url")
            result = config_manager.save_config(
                {
                    "otp_config_id": 1,
                    "ds_api_token": "test_token",
                    "demarche_number": "12345",
                    "grist_base_url": "https://test.grist.com",
                    "grist_api_key": "test_key",
                    "grist_doc_id": "test_doc",
                    "grist_user_id": "test_user",
                    "filter_date_start": "2023-01-01",
                    "filter_date_end": "2023-12-31",
                    "filter_statuses": "status1,status2",
                    "filter_groups": "group1,group2",
                }
            )

        assert result == 1

        # L'email est récupéré avec la clé déchiffrée
        mock_fetch.assert_called_once_with(
            1, "https://test.grist.com", "decrypted_encrypted_test_key"
        )

        # Vérifier que SELECT (tokens) + UPDATE ont été appelés
        assert mock_cursor.execute.call_count == 2  # SELECT tokens + UPDATE
        select_call = mock_cursor.execute.call_args_list[0]
        assert "SELECT ds_api_token, grist_api_key" in select_call[0][0]
        assert "FROM otp_configurations" in select_call[0][0]
        assert "WHERE id = %s" in select_call[0][0]
        update_call = mock_cursor.execute.call_args_list[1]
        assert "UPDATE otp_configurations SET" in update_call[0][0]
        assert "filter_date_start" in update_call[0][0]

    @patch("configuration.config_manager.DatabaseManager")
    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_save_config_with_known_grist_user_email(self, mock_db_manager):
        """Un email connu est écrit tel quel, sans appeler l'API Grist."""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_db_manager.get_connection.return_value = mock_conn
        mock_cursor.fetchone.return_value = [
            "existing_encrypted_token",
            "existing_encrypted_key",
            "https://test.grist.com",
        ]

        with (
            patch.object(
                ConfigManager, "encrypt_value", side_effect=lambda x: f"encrypted_{x}"
            ),
            patch.object(
                ConfigManager, "decrypt_value", side_effect=lambda x: f"decrypted_{x}"
            ),
            patch.object(
                ConfigManager, "fetch_and_store_grist_user_email"
            ) as mock_fetch,
        ):
            config_manager = ConfigManager("dummy_url")
            result = config_manager.save_config(
                {
                    "otp_config_id": 1,
                    "ds_api_token": "test_token",
                    "demarche_number": "12345",
                    "grist_base_url": "https://test.grist.com",
                    "grist_api_key": "test_key",
                    "grist_doc_id": "test_doc",
                    "grist_user_id": "test_user",
                },
                grist_user_email="user@example.com",
            )

        assert result == 1
        mock_fetch.assert_not_called()
        email_writes = [
            call
            for call in mock_cursor.execute.call_args_list
            if "grist_user_email" in call[0][0]
        ]
        assert len(email_writes) == 1
        assert email_writes[0][0][1] == ("user@example.com", 1)

    @patch("configuration.config_manager.DatabaseManager")
    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_replace_grist_api_key_encrypts_and_updates(self, mock_db_manager):
        """La clé est chiffrée puis écrite par UPDATE sur la bonne ligne."""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_db_manager.get_connection.return_value = mock_conn

        with patch.object(
            ConfigManager, "encrypt_value", side_effect=lambda x: f"encrypted_{x}"
        ):
            config_manager = ConfigManager("dummy_url")
            config_manager.replace_grist_api_key(7, "sa-key")

        mock_cursor.execute.assert_called_once_with(
            "UPDATE otp_configurations SET grist_api_key = %s WHERE id = %s",
            ("encrypted_sa-key", 7),
        )
        mock_conn.commit.assert_called_once()
        mock_conn.close.assert_called_once()

    @patch("configuration.config_manager.DatabaseManager")
    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_save_config_update_returns_id(self, mock_db_manager):
        """UPDATE → save_config retourne l'id de la config mise à jour"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_db_manager.get_connection.return_value = mock_conn

        mock_cursor.fetchone.return_value = [
            "existing_encrypted_token",
            "existing_encrypted_key",
            "https://test.grist.com",
        ]

        with (
            patch.object(
                ConfigManager, "encrypt_value", side_effect=lambda x: f"encrypted_{x}"
            ),
            patch.object(
                ConfigManager, "decrypt_value", side_effect=lambda x: f"decrypted_{x}"
            ),
            patch.object(ConfigManager, "fetch_and_store_grist_user_email"),
        ):
            config_manager = ConfigManager("dummy_url")
            result = config_manager.save_config(
                {
                    "otp_config_id": 42,
                    "ds_api_token": "test_token",
                    "demarche_number": "12345",
                    "grist_base_url": "https://test.grist.com",
                    "grist_api_key": "test_key",
                    "grist_doc_id": "test_doc",
                    "grist_user_id": "test_user",
                    "filter_date_start": "2023-01-01",
                    "filter_date_end": "2023-12-31",
                    "filter_statuses": "status1,status2",
                    "filter_groups": "group1,group2",
                }
            )

        assert result == 42

    @patch("configuration.config_manager.DatabaseManager")
    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_save_config_insert_new(self, mock_db_manager):
        """Test de la sauvegarde (insertion d'une nouvelle config sans otp_config_id)"""
        # Mock de la connexion DB
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_db_manager.get_connection.return_value = mock_conn
        mock_cursor.fetchone.return_value = (5,)

        with (
            patch.object(
                ConfigManager, "encrypt_value", side_effect=lambda x: f"encrypted_{x}"
            ),
            patch.object(
                ConfigManager, "decrypt_value", side_effect=lambda x: f"decrypted_{x}"
            ),
            patch.object(
                ConfigManager, "fetch_and_store_grist_user_email"
            ) as mock_fetch,
        ):
            config_manager = ConfigManager("dummy_url")
            result = config_manager.save_config(
                {
                    "ds_api_token": "test_token",
                    "demarche_number": "12345",
                    "grist_base_url": "https://test.grist.com",
                    "grist_api_key": "test_key",
                    "grist_doc_id": "test_doc",
                    "grist_user_id": "test_user",
                    "filter_date_start": "2023-01-01",
                    "filter_date_end": "2023-12-31",
                    "filter_statuses": "status1,status2",
                    "filter_groups": "group1,group2",
                }
            )

        assert result == 5

        # L'email est récupéré avec l'id retourné par l'INSERT et la clé déchiffrée
        mock_fetch.assert_called_once_with(
            5, "https://test.grist.com", "decrypted_encrypted_test_key"
        )

        # Vérifier que INSERT a été appelé (pas de SELECT COUNT)
        assert mock_cursor.execute.call_count == 1  # Juste INSERT
        insert_call = mock_cursor.execute.call_args_list[0]
        assert "INSERT INTO otp_configurations" in insert_call[0][0]
        assert "RETURNING id" in insert_call[0][0]
        assert "filter_date_start" in insert_call[0][0]

    @patch("configuration.config_manager.DatabaseManager")
    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_save_config_insert_returns_id(self, mock_db_manager):
        """INSERT → save_config retourne l'id de la config créée"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_db_manager.get_connection.return_value = mock_conn
        mock_cursor.fetchone.return_value = (5,)

        with (
            patch.object(
                ConfigManager, "encrypt_value", side_effect=lambda x: f"encrypted_{x}"
            ),
            patch.object(
                ConfigManager, "decrypt_value", side_effect=lambda x: f"decrypted_{x}"
            ),
            patch.object(ConfigManager, "fetch_and_store_grist_user_email"),
        ):
            config_manager = ConfigManager("dummy_url")
            result = config_manager.save_config(
                {
                    "ds_api_token": "test_token",
                    "demarche_number": "12345",
                    "grist_base_url": "https://test.grist.com",
                    "grist_api_key": "test_key",
                    "grist_doc_id": "test_doc",
                    "grist_user_id": "test_user",
                    "filter_date_start": "2023-01-01",
                    "filter_date_end": "2023-12-31",
                    "filter_statuses": "status1,status2",
                    "filter_groups": "group1,group2",
                }
            )

        assert result == 5

    @patch("configuration.config_manager.DatabaseManager")
    @patch.dict(os.environ, {"ENCRYPTION_KEY": "test_key"})
    def test_save_config_invalid_params(self, mock_db_manager):
        """Champs requis manquants → ConfigIncompleteError avant toute connexion"""
        config_manager = ConfigManager("dummy_url")
        with pytest.raises(ConfigIncompleteError):
            config_manager.save_config(
                {"grist_user_id": "", "grist_doc_id": "test_doc"}
            )

        mock_db_manager.get_connection.assert_not_called()

    def test_sensitive_keys_constant(self):
        """Test de la constante SENSITIVE_KEYS"""
        assert "ds_api_token" in ConfigManager.SENSITIVE_KEYS
        assert "grist_api_key" in ConfigManager.SENSITIVE_KEYS
        assert len(ConfigManager.SENSITIVE_KEYS) == 2

    @patch("configuration.config_manager.DatabaseManager")
    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_save_config_partial_without_grist_key(self, mock_db_manager):
        """INSERT sans clé API Grist ni config existante à copier → ConfigIncompleteError"""
        # Mock de la connexion DB
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_db_manager.get_connection.return_value = mock_conn

        # Aucune config existante pour copier la clé
        mock_cursor.fetchone.return_value = None

        with (
            patch.object(
                ConfigManager,
                "encrypt_value",
                side_effect=lambda x: f"encrypted_{x}" if x else x,
            ),
            patch.object(
                ConfigManager, "fetch_and_store_grist_user_email"
            ) as mock_fetch,
        ):
            config_manager = ConfigManager("dummy_url")
            with pytest.raises(ConfigIncompleteError) as exc_info:
                config_manager.save_config(
                    {
                        "ds_api_token": "test_token",
                        "demarche_number": "12345",
                        "grist_base_url": "https://grist.numerique.gouv.fr/api",
                        "grist_doc_id": "test_doc",
                        "grist_user_id": "test_user",
                        # grist_api_key manquant
                        "filter_date_start": "2023-01-01",
                        "filter_date_end": "2023-12-31",
                        "filter_statuses": "status1,status2",
                        "filter_groups": "group1,group2",
                    }
                )

        assert exc_info.value.missing == ["grist_api_key"]
        assert str(exc_info.value) == "Le champ grist_api_key est requis"

        # Pas de clé Grist effective → aucun appel de récupération d'email
        mock_fetch.assert_not_called()

        # SELECT (copy query) uniquement : rien n'est écrit
        assert mock_cursor.execute.call_count == 1
        copy_call = mock_cursor.execute.call_args_list[0]
        assert "WHERE grist_user_id = %s AND grist_doc_id = %s" in copy_call[0][0]

    @patch("configuration.config_manager.DatabaseManager")
    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_save_config_insert_copies_grist_key_from_existing(self, mock_db_manager):
        """Test INSERT avec grist_api_key vide — copie la clé depuis une config existante"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_db_manager.get_connection.return_value = mock_conn

        # SELECT de copie retourne une config existante (clé chiffrée) puis id retourné par INSERT
        mock_cursor.fetchone.side_effect = [("existing_encrypted_grist_key",), (7,)]

        with (
            patch.object(
                ConfigManager,
                "encrypt_value",
                side_effect=lambda x: f"encrypted_{x}" if x else x,
            ),
            patch.object(
                ConfigManager, "decrypt_value", side_effect=lambda x: f"decrypted_{x}"
            ),
            patch.object(
                ConfigManager, "fetch_and_store_grist_user_email"
            ) as mock_fetch,
        ):
            config_manager = ConfigManager("dummy_url")
            result = config_manager.save_config(
                {
                    "ds_api_token": "test_token",
                    "demarche_number": "12345",
                    "grist_base_url": "https://test.grist.com",
                    "grist_doc_id": "test_doc",
                    "grist_user_id": "test_user",
                    # grist_api_key manquant
                }
            )

        assert result == 7

        # L'email est récupéré avec l'id retourné par l'INSERT et la clé existante déchiffrée
        mock_fetch.assert_called_once_with(
            7, "https://test.grist.com", "decrypted_existing_encrypted_grist_key"
        )

        # SELECT (copy) + INSERT = 2 appels
        assert mock_cursor.execute.call_count == 2
        copy_call = mock_cursor.execute.call_args_list[0]
        assert "grist_api_key" in copy_call[0][0]
        assert "WHERE grist_user_id = %s AND grist_doc_id = %s" in copy_call[0][0]
        assert copy_call[0][1] == ("test_user", "test_doc")

        insert_call = mock_cursor.execute.call_args_list[1]
        assert "INSERT INTO otp_configurations" in insert_call[0][0]
        # La clé copiée est déjà chiffrée — pas de re-chiffrement
        assert insert_call[0][1][3] == "existing_encrypted_grist_key"

    @patch("configuration.config_manager.DatabaseManager")
    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_save_config_update_without_tokens(self, mock_db_manager):
        """Test update avec tokens vides → garder l'existant"""
        # Mock de la connexion DB
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_db_manager.get_connection.return_value = mock_conn

        # Mock : config existe avec tokens existants
        mock_cursor.fetchone.return_value = [
            "existing_encrypted_token",
            "existing_encrypted_key",
            "https://test.grist.com",
        ]

        with (
            patch.object(
                ConfigManager,
                "encrypt_value",
                side_effect=lambda x: f"encrypted_{x}" if x else x,
            ),
            patch.object(
                ConfigManager, "decrypt_value", side_effect=lambda x: f"decrypted_{x}"
            ),
            patch.object(
                ConfigManager, "fetch_and_store_grist_user_email"
            ) as mock_fetch,
        ):
            config_manager = ConfigManager("dummy_url")
            result = config_manager.save_config(
                {
                    "otp_config_id": 1,
                    "ds_api_token": "",  # vide → garder l'existant
                    "demarche_number": "12345",
                    "grist_base_url": "https://test.grist.com",
                    "grist_api_key": "",  # vide → garder l'existant
                    "grist_doc_id": "test_doc",
                    "grist_user_id": "test_user",
                    "filter_date_start": "2023-01-01",
                    "filter_date_end": "2023-12-31",
                    "filter_statuses": "status1,status2",
                    "filter_groups": "group1,group2",
                }
            )

        assert result == 1

        # L'email est récupéré avec la clé existante déchiffrée
        mock_fetch.assert_called_once_with(
            1, "https://test.grist.com", "decrypted_existing_encrypted_key"
        )

        # Vérifier que UPDATE a été appelé avec les tokens existants
        update_call = mock_cursor.execute.call_args_list[1]
        assert "UPDATE otp_configurations SET" in update_call[0][0]
        call_args = update_call[0][1]
        assert call_args[0] == "existing_encrypted_token"  # token existant gardé
        assert call_args[2] == "existing_encrypted_key"  # key existante gardée

    @patch("configuration.config_manager.DatabaseManager")
    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_save_config_update_new_grist_key_empty_ds_token(self, mock_db_manager):
        """Test update : nouvelle clé Grist + token DS vide → DS conserve l'existant, Grist est chiffré"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_db_manager.get_connection.return_value = mock_conn

        # Config existante avec token DS (le seul conservé)
        mock_cursor.fetchone.return_value = [
            "existing_encrypted_token",
            "existing_encrypted_key",
            "https://test.grist.com",
        ]

        with (
            patch.object(
                ConfigManager,
                "encrypt_value",
                side_effect=lambda x: f"encrypted_{x}" if x else x,
            ),
            patch.object(
                ConfigManager, "decrypt_value", side_effect=lambda x: f"decrypted_{x}"
            ),
            patch.object(
                ConfigManager, "fetch_and_store_grist_user_email"
            ) as mock_fetch,
        ):
            config_manager = ConfigManager("dummy_url")
            result = config_manager.save_config(
                {
                    "otp_config_id": 1,
                    "ds_api_token": "",  # vide → garder l'existant
                    "demarche_number": "12345",
                    "grist_base_url": "https://test.grist.com",
                    "grist_api_key": "new_key",  # nouvelle clé → chiffrer
                    "grist_doc_id": "test_doc",
                    "grist_user_id": "test_user",
                    "filter_date_start": "2023-01-01",
                    "filter_date_end": "2023-12-31",
                    "filter_statuses": "status1,status2",
                    "filter_groups": "group1,group2",
                }
            )

        assert result == 1

        # L'email est récupéré avec la nouvelle clé déchiffrée
        mock_fetch.assert_called_once_with(
            1, "https://test.grist.com", "decrypted_encrypted_new_key"
        )

        update_call = mock_cursor.execute.call_args_list[1]
        assert "UPDATE otp_configurations SET" in update_call[0][0]
        call_args = update_call[0][1]
        assert call_args[0] == "existing_encrypted_token"  # DS existant conservé
        assert call_args[2] == "encrypted_new_key"  # nouvelle clé Grist chiffrée

    @patch("configuration.config_manager.DatabaseManager")
    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_save_config_update_new_ds_token_empty_grist_key(self, mock_db_manager):
        """Test update : nouveau token DS + clé Grist vide → Grist conserve l'existant, DS est chiffré"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_db_manager.get_connection.return_value = mock_conn

        # Config existante avec clé Grist (la seule conservée)
        mock_cursor.fetchone.return_value = [
            "existing_encrypted_token",
            "existing_encrypted_key",
            "https://test.grist.com",
        ]

        with (
            patch.object(
                ConfigManager,
                "encrypt_value",
                side_effect=lambda x: f"encrypted_{x}" if x else x,
            ),
            patch.object(
                ConfigManager, "decrypt_value", side_effect=lambda x: f"decrypted_{x}"
            ),
            patch.object(
                ConfigManager, "fetch_and_store_grist_user_email"
            ) as mock_fetch,
        ):
            config_manager = ConfigManager("dummy_url")
            result = config_manager.save_config(
                {
                    "otp_config_id": 1,
                    "ds_api_token": "new_token",  # nouveau token → chiffrer
                    "demarche_number": "12345",
                    "grist_base_url": "https://test.grist.com",
                    "grist_api_key": "",  # vide → garder l'existant
                    "grist_doc_id": "test_doc",
                    "grist_user_id": "test_user",
                    "filter_date_start": "2023-01-01",
                    "filter_date_end": "2023-12-31",
                    "filter_statuses": "status1,status2",
                    "filter_groups": "group1,group2",
                }
            )

        assert result == 1

        # L'email est récupéré avec la clé existante déchiffrée
        mock_fetch.assert_called_once_with(
            1, "https://test.grist.com", "decrypted_existing_encrypted_key"
        )

        update_call = mock_cursor.execute.call_args_list[1]
        assert "UPDATE otp_configurations SET" in update_call[0][0]
        call_args = update_call[0][1]
        assert call_args[0] == "encrypted_new_token"  # nouveau token DS chiffré
        assert call_args[2] == "existing_encrypted_key"  # clé Grist existante conservée

    @patch("configuration.config_manager.DatabaseManager")
    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_save_config_update_without_grist_key_in_db(self, mock_db_manager):
        """Update d'une configuration sans aucune clé Grist en base → ConfigIncompleteError"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_db_manager.get_connection.return_value = mock_conn

        # Config existante sans clé Grist en base
        mock_cursor.fetchone.return_value = [
            "existing_encrypted_token",
            None,
            "https://test.grist.com",
        ]

        config_manager = ConfigManager("dummy_url")
        with pytest.raises(ConfigIncompleteError) as exc_info:
            config_manager.save_config(
                {
                    "otp_config_id": 1,
                    "ds_api_token": "",  # vide → garder l'existant
                    "demarche_number": "12345",
                    "grist_base_url": "https://test.grist.com",
                    "grist_api_key": "",  # vide → aucune clé en base non plus
                    "grist_doc_id": "test_doc",
                    "grist_user_id": "test_user",
                }
            )

        assert exc_info.value.missing == ["grist_api_key"]

        # SELECT uniquement : rien n'est écrit
        assert mock_cursor.execute.call_count == 1

    @patch("configuration.config_manager.DatabaseManager")
    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_save_config_nonexistent_id(self, mock_db_manager):
        """Test update avec otp_config_id inexistant → ConfigNotFoundError"""
        # Mock de la connexion DB
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_db_manager.get_connection.return_value = mock_conn

        # Mock : config n'existe pas (None)
        mock_cursor.fetchone.return_value = None

        with patch.object(
            ConfigManager, "fetch_and_store_grist_user_email"
        ) as mock_fetch:
            config_manager = ConfigManager("dummy_url")
            with pytest.raises(ConfigNotFoundError) as exc_info:
                config_manager.save_config(
                    {
                        "otp_config_id": 999,  # ID inexistant
                        "ds_api_token": "test_token",
                        "demarche_number": "12345",
                        "grist_base_url": "https://test.grist.com",
                        "grist_api_key": "test_key",
                        "grist_doc_id": "test_doc",
                        "grist_user_id": "test_user",
                    }
                )

        assert "(id=999)" in str(exc_info.value)

        mock_fetch.assert_not_called()

        # SELECT uniquement : rien n'est écrit
        assert mock_cursor.execute.call_count == 1


class TestSaveConfigBaseUrl:
    """Tests de l'immutabilité et de la liste blanche du grist_base_url"""

    def _conn(self, mock_db_manager):
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_db_manager.get_connection.return_value = mock_conn
        return mock_conn, mock_cursor

    @patch("configuration.config_manager.DatabaseManager")
    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_update_base_url_different_raises(self, mock_db_manager):
        """UPDATE avec une autre URL → GristBaseUrlImmutableError, aucun UPDATE"""
        _, mock_cursor = self._conn(mock_db_manager)
        mock_cursor.fetchone.return_value = [
            "existing_encrypted_token",
            "existing_encrypted_key",
            "https://test.grist.com",
        ]

        config_manager = ConfigManager("dummy_url")
        with pytest.raises(
            GristBaseUrlImmutableError, match="ne peut pas être modifiée"
        ):
            config_manager.save_config(
                {
                    "otp_config_id": 1,
                    "ds_api_token": "test_token",
                    "demarche_number": "12345",
                    "grist_base_url": "https://new.grist.com",
                    "grist_api_key": "test_key",
                    "grist_doc_id": "test_doc",
                    "grist_user_id": "test_user",
                }
            )

        assert mock_cursor.execute.call_count == 1  # SELECT uniquement

    @patch("configuration.config_manager.DatabaseManager")
    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_update_base_url_empty_keeps_existing(self, mock_db_manager):
        """UPDATE sans grist_base_url → valeur en base conservée et pas écrite"""
        _, mock_cursor = self._conn(mock_db_manager)
        mock_cursor.fetchone.return_value = [
            "existing_encrypted_token",
            "existing_encrypted_key",
            "https://test.grist.com",
        ]

        with patch.object(
            ConfigManager, "encrypt_value", side_effect=lambda x: f"encrypted_{x}"
        ), patch.object(
            ConfigManager, "decrypt_value", side_effect=lambda x: f"decrypted_{x}"
        ), patch.object(
            ConfigManager, "fetch_and_store_grist_user_email"
        ) as mock_fetch:
            config_manager = ConfigManager("dummy_url")
            result = config_manager.save_config(
                {
                    "otp_config_id": 1,
                    "ds_api_token": "test_token",
                    "demarche_number": "12345",
                    # grist_base_url absent ou vide → pas de changement demandé
                    "grist_api_key": "test_key",
                    "grist_doc_id": "test_doc",
                    "grist_user_id": "test_user",
                }
            )

        assert result == 1
        assert mock_cursor.execute.call_count == 2  # SELECT + UPDATE
        update_call = mock_cursor.execute.call_args_list[1]
        assert "grist_base_url" not in update_call[0][0]
        mock_fetch.assert_called_once_with(
            1, "https://test.grist.com", "decrypted_encrypted_test_key"
        )

    @patch("configuration.config_manager.DatabaseManager")
    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_insert_base_url_hors_liste_raises(self, mock_db_manager):
        """INSERT vers une instance hors liste blanche → GristBaseUrlNotAllowedError"""
        _, mock_cursor = self._conn(mock_db_manager)

        config_manager = ConfigManager("dummy_url")
        with pytest.raises(GristBaseUrlNotAllowedError, match="hors-whitelist"):
            config_manager.save_config(
                {
                    "ds_api_token": "test_token",
                    "demarche_number": "12345",
                    "grist_base_url": "https://grist.hors-whitelist.fr",
                    "grist_api_key": "test_key",
                    "grist_doc_id": "test_doc",
                    "grist_user_id": "test_user",
                }
            )

        assert mock_cursor.execute.call_count == 0  # rien écrit


class TestConfigNormalization:
    """Tests TDD pour la normalisation centralisée des types (étape 1 : échoue)"""

    @patch("configuration.config_manager.DatabaseManager")
    @patch.dict(
        os.environ, {"ENCRYPTION_KEY": "test_key_12345678901234567890123456789012"}
    )
    def test_save_config_normalizes_all_fields(self, mock_db_manager):
        """
        BUG: save_config normalise partiellement — demarche_number, grist_doc_id
        passent en int (JSON) sans conversion str pour SQL.
        Un seul test vérifie tous les paramètres.
        """
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_db_manager.get_connection.return_value = mock_conn
        mock_cursor.fetchone.return_value = (8,)

        with (
            patch.object(
                ConfigManager,
                "encrypt_value",
                side_effect=lambda x: f"encrypted_{x}" if x else x,
            ),
            patch.object(
                ConfigManager, "decrypt_value", side_effect=lambda x: f"decrypted_{x}"
            ),
            patch.object(
                ConfigManager, "fetch_and_store_grist_user_email"
            ) as mock_fetch,
        ):
            config_manager = ConfigManager("dummy_url")
            result = config_manager.save_config(
                {
                    "ds_api_token": "test_token",
                    "demarche_number": 12345,
                    "grist_base_url": "https://test.grist.com",
                    "grist_api_key": "test_key",
                    "grist_doc_id": 67890,
                    "grist_user_id": 999,
                    "filter_date_start": 20230101,
                    "filter_date_end": 20231231,
                    "filter_statuses": 1,
                    "filter_groups": 2,
                }
            )

        assert result == 8
        mock_fetch.assert_called_once()
        insert_call = mock_cursor.execute.call_args_list[0]

        insert_columns = [
            "ds_api_token",
            "demarche_number",
            "grist_base_url",
            "grist_api_key",
            "grist_doc_id",
            "grist_user_id",
            "filter_date_start",
            "filter_date_end",
            "filter_statuses",
            "filter_groups",
        ]
        params = dict(zip(insert_columns, insert_call[0][1]))

        assert isinstance(params["demarche_number"], str)
        assert params["demarche_number"] == "12345"
        assert isinstance(params["grist_doc_id"], str)
        assert params["grist_doc_id"] == "67890"
        assert isinstance(params["grist_user_id"], str)
        assert params["grist_user_id"] == "999"
        assert isinstance(params["filter_date_start"], str)
        assert params["filter_date_start"] == "20230101"
        assert isinstance(params["filter_date_end"], str)
        assert params["filter_date_end"] == "20231231"
        assert isinstance(params["filter_statuses"], str)
        assert params["filter_statuses"] == "1"
        assert isinstance(params["filter_groups"], str)
        assert params["filter_groups"] == "2"


class TestFetchAndStoreGristUserEmail:
    """Tests unitaires pour ConfigManager.fetch_and_store_grist_user_email"""

    def _mock_db(self, mock_db_manager):
        """Configure le mock de connexion DB et retourne (conn, cursor)"""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_db_manager.get_connection.return_value = mock_conn
        return mock_conn, mock_cursor

    @patch("configuration.config_manager.DatabaseManager")
    def test_guard_without_api_key(self, mock_db_manager):
        """Sans api_key -> None, GristClient non instancié"""
        config_manager = ConfigManager("dummy_url")

        with patch("configuration.config_manager.GristClient") as mock_client_class:
            result = config_manager.fetch_and_store_grist_user_email(
                1, "https://grist.example.com", ""
            )

        assert result is None
        mock_client_class.assert_not_called()
        mock_db_manager.get_connection.assert_not_called()

    @patch("configuration.config_manager.DatabaseManager")
    def test_guard_without_otp_config_id(self, mock_db_manager):
        """Sans otp_config_id -> None"""
        config_manager = ConfigManager("dummy_url")

        with patch("configuration.config_manager.GristClient") as mock_client_class:
            result = config_manager.fetch_and_store_grist_user_email(
                None, "https://grist.example.com", "test_key"
            )

        assert result is None
        mock_client_class.assert_not_called()

    @patch("configuration.config_manager.DatabaseManager")
    def test_guard_without_base_url(self, mock_db_manager):
        """Sans base_url -> None"""
        config_manager = ConfigManager("dummy_url")

        with patch("configuration.config_manager.GristClient") as mock_client_class:
            result = config_manager.fetch_and_store_grist_user_email(1, "", "test_key")

        assert result is None
        mock_client_class.assert_not_called()

    @patch("configuration.config_manager.DatabaseManager")
    def test_success_stores_email(self, mock_db_manager):
        """Succès -> UPDATE exécuté avec l'email, retourne l'email"""
        mock_conn, mock_cursor = self._mock_db(mock_db_manager)
        config_manager = ConfigManager("dummy_url")

        with patch("configuration.config_manager.GristClient") as mock_client_class:
            mock_client_class.return_value.get_grist_user_email.return_value = (
                "user@example.com"
            )
            result = config_manager.fetch_and_store_grist_user_email(
                42, "https://grist.example.com", "test_key"
            )

        assert result == "user@example.com"
        mock_cursor.execute.assert_called_once()
        call_args = mock_cursor.execute.call_args[0]
        assert "UPDATE otp_configurations" in call_args[0]
        assert "grist_user_email" in call_args[0]
        assert call_args[1] == ("user@example.com", 42)
        mock_conn.commit.assert_called_once()
        mock_conn.close.assert_called_once()

    @patch("configuration.config_manager.DatabaseManager")
    def test_email_none_no_write(self, mock_db_manager):
        """get_grist_user_email -> None -> pas d'UPDATE, retourne None"""
        mock_conn, mock_cursor = self._mock_db(mock_db_manager)
        config_manager = ConfigManager("dummy_url")

        with patch("configuration.config_manager.GristClient") as mock_client_class:
            mock_client_class.return_value.get_grist_user_email.return_value = None
            result = config_manager.fetch_and_store_grist_user_email(
                42, "https://grist.example.com", "test_key"
            )

        assert result is None
        mock_cursor.execute.assert_not_called()
        mock_db_manager.get_connection.assert_not_called()

    @patch("configuration.config_manager.DatabaseManager")
    def test_db_exception_returns_none(self, mock_db_manager):
        """Exception DB -> warning log, retourne None sans lever"""
        mock_conn, mock_cursor = self._mock_db(mock_db_manager)
        mock_cursor.execute.side_effect = Exception("db error")
        config_manager = ConfigManager("dummy_url")

        with patch("configuration.config_manager.GristClient") as mock_client_class:
            mock_client_class.return_value.get_grist_user_email.return_value = (
                "user@example.com"
            )
            result = config_manager.fetch_and_store_grist_user_email(
                42, "https://grist.example.com", "test_key"
            )

        assert result is None
        mock_conn.close.assert_called_once()
