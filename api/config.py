"""Blueprint des routes de configuration (préfixe /api/config).

Chaque route est protégée par le hook d'authentification de l'application
(jeton widget validé par Grist, accès éditeur requis).
"""

import time

from flask import Blueprint, g, jsonify

from api.extensions import config_manager, mark_configs_used
from api.responses import config_not_found_response, missing_config_response
from database.models import OtpConfiguration
from database.session import SessionLocal
from grist.utils import key_access_level
from security.widget_auth import request_authorized_config
from utils.constants import GRIST_KEY_ACCESS_CACHE_TTL_SECONDS
from utils.log import log, log_error

config_routes = Blueprint("config", __name__, url_prefix="/api/config")

# Cache du niveau d'accès de la clé Grist sur le document, alimenté par
# GET /api/config : (base_url, api_key, doc_id) -> (horodatage, niveau).
_grist_key_access_cache: dict[tuple[str, str, str], tuple[float, str]] = {}

# Taille au-delà de laquelle le cache d'accès est vidé d'un coup :
# le nombre de clés/configs est faible, l'invalidation fine est inutile.
_GRIST_KEY_ACCESS_CACHE_MAX_ENTRIES = 256


@config_routes.get("")
def get_config():
    """Configurations de l'utilisateur sur le document du jeton widget."""
    try:
        # L'identité vient du jeton widget, vérifié par l'authentification.
        identity = g.get("widget_identity") or {}
        grist_user_id = str(identity.get("userId") or "")
        grist_doc_id = str(identity.get("docId") or "")

        configs = config_manager.load_config(
            grist_user_id=grist_user_id, grist_doc_id=grist_doc_id
        )
        mark_configs_used(config["otp_config_id"] for config in configs)
        config_manager.migrate_stored_grist_keys(configs)

        # Masquer les tokens et ajouter les flags pour chaque config
        for config in configs:
            config["has_ds_token"] = bool(config.get("ds_api_token"))
            config["has_grist_key"] = bool(config.get("grist_api_key"))
            api_key = config.get("grist_api_key")
            if api_key:
                # Niveau d'accès de la clé sur le document (lecture seule,
                # éditeur…), pour que le front puisse prévenir l'utilisateur
                # d'une clé qui ne peut pas écrire.
                config["grist_key_access"] = _cached_grist_key_access(
                    config.get("grist_base_url") or "",
                    api_key,
                    str(config.get("grist_doc_id") or ""),
                )
            config.pop("ds_api_token", None)
            config.pop("grist_api_key", None)

        return jsonify({"configs": configs})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500


@config_routes.delete("")
def delete_config():
    """Suppression d'une configuration (identifiant en query, jamais dans le corps)."""
    db = SessionLocal()

    _, requested_config_id = request_authorized_config()
    if requested_config_id is None:
        return missing_config_response(None, "otp_config_id is required")

    try:
        # Trouver la configuration
        otp_config = (
            db.query(OtpConfiguration).filter_by(id=requested_config_id).first()
        )

        if not otp_config:
            return config_not_found_response(requested_config_id)

        # Supprimer la configuration (les FK sont gérées automatiquement)
        db.delete(otp_config)
        db.commit()

        log(f"Configuration supprimée: {requested_config_id}")
        return jsonify(
            {"success": True, "message": "Configuration supprimée avec succès"}
        )

    except Exception as e:
        db.rollback()
        log_error(
            f"Erreur lors de la suppression de la configuration {requested_config_id}: {e}"
        )
        return jsonify(
            {"success": False, "message": "Erreur interne lors de la suppression"}
        ), 500
    finally:
        db.close()


# --- Helpers privés ---


def _cached_grist_key_access(base_url: str, api_key: str, doc_id: str) -> str:
    """Niveau d'accès de la clé sur le document, avec cache TTL en mémoire.

    Renvoie un niveau explicite `unavailable` quand Grist n'a pas répondu,
    pour distinguer une indisponibilité transitoire d'un refus d'accès.
    """
    cache_key = (base_url, api_key, doc_id)
    cached = _grist_key_access_cache.get(cache_key)
    if cached and time.monotonic() - cached[0] < GRIST_KEY_ACCESS_CACHE_TTL_SECONDS:
        return cached[1]

    level = key_access_level(base_url, api_key, doc_id)

    if len(_grist_key_access_cache) >= _GRIST_KEY_ACCESS_CACHE_MAX_ENTRIES:
        _grist_key_access_cache.clear()
    _grist_key_access_cache[cache_key] = (time.monotonic(), level)

    return level
