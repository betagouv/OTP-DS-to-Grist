"""Blueprint des routes de configuration (préfixe /api/config).

Chaque route est protégée par le hook d'authentification de l'application
(jeton widget validé par Grist, accès éditeur requis).
"""

import time

from flask import Blueprint, g, jsonify, request

from api.shared import config_manager, mark_configs_used, scheduler
from api.responses import (
    config_not_found_response,
    error_response,
    missing_config_response,
)
from configuration.config_manager import ConfigManager
from configuration.exceptions import ConfigIncompleteError, ConfigNotFoundError
from database.models import OtpConfiguration, UserSchedule
from database.session import SessionLocal
from dn.client import get_groups, require_demarche_access
from dn.exceptions import DemarcheAccessError, DnUnavailableError
from sync.scheduled_sync import DAILY_SYNC_JOB_ID
from grist.exceptions import (
    GristBaseUrlImmutableError,
    GristBaseUrlNotAllowedError,
    GristKeyAccessError,
    ServiceAccountsNotEnabledError,
)
from grist.service_account import check_grist_key, resolve_grist_api_key
from grist.utils import key_access_level
from security.widget_auth import request_authorized_config
from utils.constants import GRIST_KEY_ACCESS_CACHE_TTL_SECONDS
from utils.log import full_message_of, log, log_error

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
        log_error(f"Erreur lors de la récupération des configurations: {full_message_of(e)}")
        return jsonify(
            {"success": False, "message": "Une erreur interne est survenue."}
        ), 500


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
            f"Erreur lors de la suppression de la configuration {requested_config_id}: {full_message_of(e)}"
        )
        return jsonify(
            {"success": False, "message": "Erreur interne lors de la suppression"}
        ), 500
    finally:
        db.close()


@config_routes.post("")
def save_config():
    """Sauvegarde d'une configuration (création ou édition)."""
    try:
        submitted_config = request.get_json()

        submitted_config = ConfigManager.normalize_config(submitted_config)

        identity = g.get("widget_identity")
        if identity:
            submitted_config["grist_user_id"] = str(identity.get("userId", ""))
            submitted_config["grist_doc_id"] = str(identity.get("docId", ""))

        grist_user_id = submitted_config.get("grist_user_id")
        grist_doc_id = submitted_config.get("grist_doc_id")
        grist_api_key = submitted_config.get("grist_api_key")
        grist_base_url = submitted_config.get("grist_base_url")
        # En édition, l'identifiant vient de la query, jamais du corps
        _, otp_config_id = request_authorized_config()
        # save_config distingue édition et création par cet identifiant
        submitted_config["otp_config_id"] = otp_config_id

        existing_config = None
        if otp_config_id is not None:
            # Édition : charger la config existante pour vérifier son appartenance
            existing_config = config_manager.load_config_by_id(otp_config_id)

            # Les IDs user/doc doivent correspondre à ceux du jeton
            if (
                existing_config.get("grist_user_id") != grist_user_id
                or existing_config.get("grist_doc_id") != grist_doc_id
            ):
                return jsonify({"success": False, "message": "Forbidden"}), 403

        # Une clé d'utilisateur est remplacée par la clé d'un compte de
        # service créé pour l'occasion et rattaché au document en propriétaire.
        grist_user_email = None
        service_account_created = False
        if grist_api_key:
            base_url = (
                grist_base_url
                or (existing_config or {}).get("grist_base_url")
                or ""
            )
            resolved_key = resolve_grist_api_key(
                base_url, grist_api_key, grist_doc_id or ""
            )
            submitted_config["grist_api_key"] = resolved_key.api_key
            # Conserver l'email du propriétaire de la clé d'origine, pas
            # celui du compte de service.
            grist_user_email = resolved_key.owner_email
            service_account_created = resolved_key.service_account_created

        saved_id = config_manager.save_config(
            submitted_config, grist_user_email=grist_user_email
        )
        if otp_config_id:
            message = "Configuration mise à jour avec succès"
        else:
            # Noter que l'IP de la requête utilise cette configuration
            mark_configs_used([saved_id])
            message = "Configuration sauvegardée avec succès"

        return jsonify(
            {
                "success": True,
                "message": message,
                "otp_config_id": saved_id,
                "service_account_created": service_account_created,
            }
        )

    except GristBaseUrlImmutableError:
        return jsonify(
            {
                "success": False,
                "message": "L'URL de base Grist ne peut pas être modifiée",
            }
        ), 403
    except GristBaseUrlNotAllowedError as e:
        return jsonify({"success": False, "message": str(e)}), 400
    except ConfigIncompleteError as e:
        return jsonify({"success": False, "message": str(e)}), 400
    except ServiceAccountsNotEnabledError as e:
        return jsonify({"success": False, "message": str(e)}), 400
    except GristKeyAccessError as e:
        return jsonify({"success": False, "message": str(e)}), 400
    except ConfigNotFoundError:
        raise
    except Exception as e:
        log_error(f"Erreur lors de la sauvegarde: {full_message_of(e)}")
        return jsonify(
            {"success": False, "message": "Erreur interne lors de la sauvegarde."}
        ), 500


@config_routes.get("/schedule")
def get_schedule():
    """État de la synchro automatique d'une configuration (identifiant en query)."""
    db = SessionLocal()

    try:
        _, requested_config_id = request_authorized_config()
        if requested_config_id is None:
            return jsonify(
                {"success": False, "message": "otp_config_id is required"}
            ), 400

        # Trouver la configuration
        otp_config = (
            db.query(OtpConfiguration).filter_by(id=requested_config_id).first()
        )

        if not otp_config:
            return config_not_found_response(requested_config_id)

        # Vérifier si le planning existe et est activé
        schedule = (
            db.query(UserSchedule).filter_by(otp_config_id=otp_config.id).first()
        )

        enabled = schedule.enabled if schedule else False

        # Un seul job quotidien pour tous les plannings activés
        job = scheduler.get_job(DAILY_SYNC_JOB_ID) if enabled else None
        next_run = job.next_run_time.isoformat() if job and job.next_run_time else None

        return jsonify(
            {
                "success": True,
                "enabled": enabled,
                "next_run": next_run,
            }
        )

    except Exception as e:
        db.rollback()
        log_error(f"Erreur dans get_schedule: {full_message_of(e)}")
        return jsonify(
            {"success": False, "message": "Une erreur interne est survenue."}
        ), 500
    finally:
        db.close()


@config_routes.delete("/schedule")
def delete_schedule():
    """Désactivation de la synchro automatique d'une configuration."""
    db = SessionLocal()

    try:
        # La configuration visée est celle autorisée par le hook
        # d'authentification ; l'ID n'est jamais relu depuis le corps.
        server_config, requested_config_id = request_authorized_config()
        if server_config is None:
            return missing_config_response(
                requested_config_id, "otp_config_id is required"
            )

        # Trouver la configuration
        otp_config = (
            db.query(OtpConfiguration).filter_by(id=requested_config_id).first()
        )

        if not otp_config:
            return config_not_found_response(requested_config_id)

        # Désactiver le planning
        schedule = (
            db.query(UserSchedule).filter_by(otp_config_id=otp_config.id).first()
        )

        if schedule:
            schedule.enabled = False
            db.commit()

        return jsonify({"success": True, "message": "Schedule disabled"})

    except Exception as e:
        db.rollback()
        log_error(f"Erreur dans delete_schedule: {full_message_of(e)}")
        return jsonify(
            {"success": False, "message": "Une erreur interne est survenue."}
        ), 500
    finally:
        db.close()


@config_routes.post("/schedule")
def enable_schedule():
    """Activation de la synchro automatique d'une configuration."""
    db = SessionLocal()

    try:
        # La configuration visée est celle autorisée par le hook
        # d'authentification ; l'ID n'est jamais relu depuis le corps.
        server_config, requested_config_id = request_authorized_config()
        if server_config is None:
            return missing_config_response(
                requested_config_id, "otp_config_id is required"
            )

        # Trouver la configuration
        otp_config = (
            db.query(OtpConfiguration).filter_by(id=requested_config_id).first()
        )

        if not otp_config:
            return config_not_found_response(requested_config_id)

        if not otp_config.grist_api_key:
            return jsonify(
                {"success": False, "message": "Clé grist manquante"}
            ), 403

        # Activer le planning
        schedule = (
            db.query(UserSchedule).filter_by(otp_config_id=otp_config.id).first()
        )

        if schedule:
            schedule.enabled = True
        else:
            schedule = UserSchedule(otp_config_id=otp_config.id, enabled=True)
            db.add(schedule)
        db.commit()

        return jsonify({"success": True, "message": "Schedule enabled"})

    except Exception as e:
        db.rollback()
        log_error(f"Erreur dans enable_schedule: {full_message_of(e)}")
        return jsonify(
            {"success": False, "message": "Une erreur interne est survenue."}
        ), 500
    finally:
        db.close()


@config_routes.post("/test")
def test_connection():
    """Test de connexion vers l'API externe (DN ou Grist) désignée par le corps."""
    data = request.get_json() or {}
    connection_type = data.get("type")

    if connection_type == "demarches":
        api_token = data.get("api_token")
        demarche_number = data.get("demarche_number")

        if not api_token:
            # Repli sur la configuration autorisée par le hook d'authentification
            config, requested_config_id = request_authorized_config()
            api_token = (config or {}).get("ds_api_token", "")
            if not api_token and config is not None:
                return error_response("Token API non fourni", 400)
            if not api_token:
                return missing_config_response(
                    requested_config_id, "Token API non fourni"
                )

        try:
            demarche = require_demarche_access(api_token, demarche_number)
        except DemarcheAccessError as error:
            if isinstance(error, DnUnavailableError):
                log_error(
                    "Test de l'API Démarche Numérique impossible : "
                    f"{error.__cause__ or error}"
                )
            success, message, title = False, str(error), None
        else:
            title = demarche.get("title") or "Sans titre"
            success, message = True, f"Connexion réussie! Démarche trouvée: {title}"
    elif connection_type == "grist":
        api_key = data.get("api_key")
        base_url = data.get("base_url")
        doc_id = data.get("doc_id")

        if not api_key:
            # Repli sur la configuration autorisée par le hook d'authentification
            config, requested_config_id = request_authorized_config()
            api_key = (config or {}).get("grist_api_key", "")
            base_url = base_url or (config or {}).get("grist_base_url", "")
            doc_id = doc_id or (config or {}).get("grist_doc_id", "")

            if not api_key and config is not None:
                return error_response("Clé API Grist non fourni", 400)

            if not api_key:
                return missing_config_response(
                    requested_config_id, "Clé API Grist non fourni"
                )

        title = None
        success, message = check_grist_key(base_url, api_key, doc_id)
    else:
        return jsonify(
            {"success": False, "message": "Type de connexion inconnu"}
        ), 400

    return jsonify({"success": success, "message": message, "title": title})


@config_routes.get("/groups")
def list_groups():
    """Groupes instructeurs de la démarche de la configuration visée."""
    try:
        config, requested_config_id = request_authorized_config()
        if config is None:
            return missing_config_response(requested_config_id, "otp_config_id requis")

        groups = get_groups(config["ds_api_token"], config["demarche_number"])

        return jsonify(groups)

    except Exception as e:
        log_error(f"Erreur lors de la récupération des groupes : {full_message_of(e)}")
        return error_response(
            "Erreur lors de la récupération des groupes", 400
        )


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
