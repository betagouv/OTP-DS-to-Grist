import os
import logging
from cryptography.fernet import Fernet
from database.database_manager import DatabaseManager
from grist.base_url import assert_base_url_allowed
from grist.exceptions import (
    GristBaseUrlImmutableError,
    GristBaseUrlNotAllowedError
)
from grist.client import GristClient
from grist.service_account import resolve_grist_api_key
from utils.constants import DEMARCHES_API_URL

logger = logging.getLogger(__name__)

REQUIRED_CONFIG_FIELDS = [
    "ds_api_token",
    "demarche_number",
    "grist_base_url",
    "grist_doc_id",
    "grist_user_id",
]


class ConfigNotFoundError(Exception):
    """La configuration demandée est absente de la base de données."""


class ConfigIncompleteError(Exception):
    """La configuration est incomplète : un ou plusieurs champs requis manquent."""

    def __init__(self, missing: list[str]):
        self.missing = missing
        super().__init__(f"Le champ {missing[0]} est requis")


class ConfigManager:
    """Gestionnaire de configuration optimisé avec sauvegarde robuste"""

    SENSITIVE_KEYS = ["ds_api_token", "grist_api_key"]

    def __init__(self, database_url):
        self.database_url = database_url

    def get_env_path(self):
        """Retourne le chemin vers le fichier .env"""
        script_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return os.path.join(script_dir, ".env")

    @staticmethod
    def get_encryption_key():
        """Récupère ou génère la clé de chiffrement"""
        key = os.getenv("ENCRYPTION_KEY")

        if not key:
            raise ValueError('"ENCRYPTION_KEY" non définie')

        return key

    @staticmethod
    def encrypt_value(value):
        """Chiffre une valeur"""
        try:
            if not value:
                return value

            key = ConfigManager.get_encryption_key()
            f = Fernet(key.encode())

            return f.encrypt(value.encode()).decode()
        except Exception as e:
            raise ValueError(
                f"Échec du chiffrement : {str(e)}. \
                Vérifiez la clé de chiffrement ou la valeur fournie."
            )

    @staticmethod
    def decrypt_value(value):
        """Déchiffre une valeur"""
        try:
            if not value:
                return value

            key = ConfigManager.get_encryption_key()
            f = Fernet(key.encode())

            return f.decrypt(value.encode()).decode()
        except Exception as e:
            raise ValueError(
                f"Échec du déchiffrement : {str(e)}. \
                Vérifiez la clé de chiffrement ou la valeur fournie."
            )

    @staticmethod
    def normalize_config(raw: dict) -> dict:
        """Normalise les types et applique les valeurs par défaut"""
        normalized = {}

        normalized["otp_config_id"] = (
            int(raw["otp_config_id"]) if raw.get("otp_config_id") is not None else None
        )
        normalized["ds_api_token"] = str(raw.get("ds_api_token") or "")
        normalized["demarche_number"] = str(raw.get("demarche_number") or "")
        normalized["grist_base_url"] = str(raw.get("grist_base_url") or "")
        normalized["grist_api_key"] = str(raw.get("grist_api_key") or "")
        normalized["grist_doc_id"] = str(raw.get("grist_doc_id") or "")
        normalized["grist_user_id"] = str(raw.get("grist_user_id") or "")
        normalized["filter_date_start"] = str(raw.get("filter_date_start") or "")
        normalized["filter_date_end"] = str(raw.get("filter_date_end") or "")
        normalized["filter_statuses"] = str(raw.get("filter_statuses") or "")
        normalized["filter_groups"] = str(raw.get("filter_groups") or "")

        normalized["ds_api_url"] = str(raw.get("ds_api_url") or DEMARCHES_API_URL)
        try:
            normalized["batch_size"] = int(raw.get("batch_size", 25))
        except (ValueError, TypeError):
            normalized["batch_size"] = 25
        try:
            normalized["max_workers"] = int(raw.get("max_workers", 2))
        except (ValueError, TypeError):
            normalized["max_workers"] = 2

        raw_parallel = raw.get("parallel", "True")
        if isinstance(raw_parallel, bool):
            normalized["parallel"] = raw_parallel
        else:
            normalized["parallel"] = str(raw_parallel).lower() == "true"

        return normalized

    @staticmethod
    def _build_config_from_row(row: tuple) -> dict:
        """Construit une config normalisée à partir d'une ligne DB"""

        config_columns = [
            "id",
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

        raw = dict(zip(config_columns, row))
        raw["otp_config_id"] = raw.pop("id")
        raw["ds_api_token"] = (
            ConfigManager.decrypt_value(raw["ds_api_token"])
            if raw["ds_api_token"]
            else ""
        )
        raw["grist_api_key"] = (
            ConfigManager.decrypt_value(raw["grist_api_key"])
            if raw["grist_api_key"]
            else ""
        )

        raw.setdefault("ds_api_url", DEMARCHES_API_URL)
        raw.setdefault("batch_size", os.getenv("BATCH_SIZE", "25"))
        raw.setdefault("max_workers", os.getenv("MAX_WORKERS", "2"))
        raw.setdefault("parallel", os.getenv("PARALLEL", "True"))

        return ConfigManager.normalize_config(raw)

    def fetch_and_store_grist_user_email(
        self, otp_config_id, base_url, api_key
    ) -> str | None:
        """
        Lignes communes save/sync : récupère l'email Grist via le token et l'écrit en base.
        Retourne l'email, ou None si indisponible (non-bloquant).
        """
        if not otp_config_id or not base_url or not api_key:
            return None

        email = GristClient(base_url, api_key).get_grist_user_email()

        if not email:
            return None

        if not self._store_grist_user_email(otp_config_id, email):
            return None

        return email

    def _store_grist_user_email(self, otp_config_id, email: str) -> bool:
        """
        Écrit l'email Grist en base, retourne True si l'écriture a réussi.
        Non-bloquant : un échec est journalisé sans lever.

        Reçoit un email déjà connu, par exemple celui de l'utilisateur dont la clé
        a été remplacée par celle d'un compte de service.
        """
        conn = DatabaseManager.get_connection(self.database_url)

        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    "UPDATE otp_configurations SET grist_user_email = %s WHERE id = %s",
                    (email, otp_config_id),
                )
                conn.commit()
        except Exception as e:
            logger.warning(f"Impossible de stocker l'email Grist: {e}")
            return False
        finally:
            if conn:
                conn.close()

        return True

    def load_config(self, grist_user_id, grist_doc_id):
        """Charge la configuration depuis la base de données - retourne une liste"""
        conn = DatabaseManager.get_connection(self.database_url)

        try:
            with conn.cursor() as cursor:
                if not grist_user_id or not grist_doc_id:
                    raise Exception("No grist user id or doc id")

                cursor.execute(
                    """
                    SELECT id,
                        ds_api_token,
                        demarche_number,
                        grist_base_url,
                        grist_api_key,
                        grist_doc_id,
                        grist_user_id,
                        filter_date_start,
                        filter_date_end,
                        filter_statuses,
                        filter_groups
                    FROM otp_configurations
                    WHERE grist_user_id = %s AND grist_doc_id = %s
                    -- La plus récente d'abord, comme à l'écran
                    ORDER BY id DESC
                """,
                    (grist_user_id, grist_doc_id),
                )
                rows = cursor.fetchall()

                return [ConfigManager._build_config_from_row(row) for row in rows]

        except Exception as e:
            logger.error(f"Erreur lors du chargement depuis la base: {str(e)}")
            conn.close()
            raise Exception(str(e))
        finally:
            conn.close()

    def load_config_by_id(self, otp_config_id: int | str | None) -> dict:
        """Charge la configuration depuis la base de données par ID"""
        if not otp_config_id:
            raise ConfigNotFoundError("Configuration not found")

        conn = DatabaseManager.get_connection(self.database_url)

        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id,
                        ds_api_token,
                        demarche_number,
                        grist_base_url,
                        grist_api_key,
                        grist_doc_id,
                        grist_user_id,
                        filter_date_start,
                        filter_date_end,
                        filter_statuses,
                        filter_groups
                    FROM otp_configurations
                    WHERE id = %s
                    LIMIT 1
                """,
                    (otp_config_id,),
                )
                row = cursor.fetchone()

                if not row:
                    raise ConfigNotFoundError(
                        f"Configuration non trouvée (id={otp_config_id})"
                    )

                return ConfigManager._build_config_from_row(row)

        except ConfigNotFoundError:
            raise
        except Exception as e:
            logger.error(f"Erreur lors du chargement depuis la base: {str(e)}")
            conn.close()
            raise Exception(str(e))
        finally:
            conn.close()

    def save_config(self, config: dict, grist_user_email: str | None = None) -> int:
        """Sauvegarde la configuration et retourne son id.

        Un `grist_user_email` déjà connu est écrit tel quel, sans interroger
        Grist avec la clé. Sinon, l'email est relu via la clé sauvegardée.

        Lève ConfigIncompleteError quand un champ requis est absent : la
        validation des créations précède toute connexion à la base.
        """
        config = ConfigManager.normalize_config(config)
        otp_config_id = config.get("otp_config_id")

        if not otp_config_id:
            missing = [
                field for field in REQUIRED_CONFIG_FIELDS if not config.get(field)
            ]
            if missing:
                raise ConfigIncompleteError(missing)

        conn = DatabaseManager.get_connection(self.database_url)

        try:
            with conn.cursor() as cursor:
                if otp_config_id:
                    # UPDATE par ID
                    # Charger l'existant pour gérer les tokens vides
                    cursor.execute(
                        """
                        SELECT ds_api_token, grist_api_key, grist_base_url
                        FROM otp_configurations
                        WHERE id = %s
                    """,
                        (otp_config_id,),
                    )
                    row = cursor.fetchone()

                    if not row:
                        logger.error(
                            f"Configuration non trouvée pour id={otp_config_id}"
                        )
                        raise ConfigNotFoundError(
                            f"Configuration non trouvée (id={otp_config_id})"
                        )

                    # L'URL de base Grist est immuable : un champ vide signifie
                    # « pas de changement demandé », toute autre valeur doit
                    # être identique à celle en base.
                    existing_base_url = row[2] or ""
                    new_base_url = config.get("grist_base_url") or ""
                    if new_base_url and new_base_url != existing_base_url:
                        raise GristBaseUrlImmutableError(
                            "L'URL de base Grist ne peut pas être modifiée"
                        )
                    effective_base_url = existing_base_url

                    # Gérer ds_api_token
                    ds_api_token = config.get("ds_api_token", "")
                    ds_api_token_encrypted = (
                        ConfigManager.encrypt_value(ds_api_token)
                        if ds_api_token
                        else row[0]  # existant déjà chiffré
                    )

                    # Gérer grist_api_key
                    grist_api_key = config.get("grist_api_key", "")
                    grist_api_key_encrypted = (
                        ConfigManager.encrypt_value(grist_api_key)
                        if grist_api_key
                        else row[1]  # existant déjà chiffré
                    )
                    if not grist_api_key_encrypted:
                        raise ConfigIncompleteError(["grist_api_key"])

                    # UPDATE par ID
                    cursor.execute(
                        """
                        UPDATE otp_configurations SET
                        ds_api_token = %s,
                        demarche_number = %s,
                        grist_api_key = %s,
                        grist_doc_id = %s,
                        grist_user_id = %s,
                        filter_date_start = %s,
                        filter_date_end = %s,
                        filter_statuses = %s,
                        filter_groups = %s
                        WHERE id = %s
                    """,
                        (
                            ds_api_token_encrypted,
                            config["demarche_number"],
                            grist_api_key_encrypted,
                            config["grist_doc_id"],
                            config["grist_user_id"],
                            config["filter_date_start"],
                            config["filter_date_end"],
                            config["filter_statuses"],
                            config["filter_groups"],
                            otp_config_id,
                        ),
                    )
                    logger.info(f"Configuration mise à jour pour id={otp_config_id}")
                else:
                    # INSERT nouvelle configuration
                    # L'URL de base Grist doit désigner une instance autorisée.
                    assert_base_url_allowed(config["grist_base_url"])
                    effective_base_url = config["grist_base_url"]

                    # Gérer ds_api_token
                    ds_api_token = config.get("ds_api_token", "")
                    ds_api_token_encrypted = (
                        ConfigManager.encrypt_value(ds_api_token)
                        if ds_api_token
                        else ""
                    )

                    # Gérer grist_api_key
                    grist_api_key = config.get("grist_api_key", "")
                    grist_api_key_encrypted = (
                        ConfigManager.encrypt_value(grist_api_key)
                        if grist_api_key
                        else ""
                    )

                    if not grist_api_key_encrypted:
                        cursor.execute(
                            "SELECT grist_api_key FROM otp_configurations "
                            "WHERE grist_user_id = %s AND grist_doc_id = %s "
                            "AND grist_api_key IS NOT NULL AND grist_api_key != '' "
                            "LIMIT 1",
                            (config["grist_user_id"], config["grist_doc_id"]),
                        )
                        existing = cursor.fetchone()
                        if existing:
                            grist_api_key_encrypted = existing[0]

                    if not grist_api_key_encrypted:
                        raise ConfigIncompleteError(["grist_api_key"])

                    cursor.execute(
                        """
                        INSERT INTO otp_configurations
                        (ds_api_token,
                         demarche_number,
                         grist_base_url,
                         grist_api_key,
                         grist_doc_id,
                         grist_user_id,
                         filter_date_start,
                         filter_date_end,
                         filter_statuses,
                         filter_groups)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING id
                    """,
                        (
                            ds_api_token_encrypted,
                            config["demarche_number"],
                            config["grist_base_url"],
                            grist_api_key_encrypted,
                            config["grist_doc_id"],
                            config["grist_user_id"],
                            config["filter_date_start"],
                            config["filter_date_end"],
                            config["filter_statuses"],
                            config["filter_groups"],
                        ),
                    )
                    otp_config_id = cursor.fetchone()[0]
                    logger.info(
                        "Nouvelle configuration créée pour "
                        f"user_id={config['grist_user_id']}, "
                        f"doc_id={config['grist_doc_id']}"
                    )

                conn.commit()

                if grist_user_email:
                    # Email déjà connu (ex. propriétaire d'une clé remplacée par
                    # celle d'un compte de service) : écrit tel quel.
                    self._store_grist_user_email(otp_config_id, grist_user_email)
                elif grist_api_key_encrypted:
                    grist_api_key_decrypted = ConfigManager.decrypt_value(
                        grist_api_key_encrypted
                    )
                    self.fetch_and_store_grist_user_email(
                        otp_config_id, effective_base_url, grist_api_key_decrypted
                    )
        except (
            GristBaseUrlImmutableError,
            GristBaseUrlNotAllowedError,
            ConfigIncompleteError,
        ):
            raise
        except Exception as e:
            logger.error(f"Erreur lors de la sauvegarde en base: {str(e)}")
            raise
        finally:
            if conn:
                conn.close()

        return otp_config_id

    def replace_grist_api_key(self, otp_config_id, api_key: str) -> None:
        """Remplace la clé API Grist chiffrée d'une configuration."""
        encrypted = ConfigManager.encrypt_value(api_key)
        conn = DatabaseManager.get_connection(self.database_url)

        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    "UPDATE otp_configurations SET grist_api_key = %s WHERE id = %s",
                    (encrypted, otp_config_id),
                )
                conn.commit()
        finally:
            if conn:
                conn.close()

    def migrate_stored_grist_keys(self, configs: list[dict]) -> None:
        """
        Remplace les clés d'utilisateur stockées par la clé d'un compte de service.

        Dédupliqué par clé d'origine : toutes les configurations partageant la même
        clé reçoivent la clé du même compte de service. Une erreur (instance sans
        comptes de service, clé sans accès propriétaire…) est journalisée sans
        empêcher le chargement : la clé d'origine reste en place.
        """
        configs_by_key: dict[str, list[dict]] = {}
        for config in configs:
            api_key = config.get("grist_api_key")
            if api_key:
                configs_by_key.setdefault(api_key, []).append(config)

        for api_key, grouped in configs_by_key.items():
            try:
                resolved = resolve_grist_api_key(
                    grouped[0].get("grist_base_url") or "",
                    api_key,
                    grouped[0].get("grist_doc_id") or "",
                )
            except Exception as e:
                logger.warning(
                    "Migration de la clé Grist stockée en compte de service "
                    f"impossible : {e}"
                )
                continue

            if not resolved.service_account_created:
                continue

            for config in grouped:
                self.replace_grist_api_key(config["otp_config_id"], resolved.api_key)
                config["grist_api_key"] = resolved.api_key
            logger.info(
                "Clé Grist remplacée par celle d'un compte de service pour "
                f"{len(grouped)} configuration(s)"
            )
