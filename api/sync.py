"""Blueprint des routes de synchronisation (préfixe /api/sync).

Chaque route est protégée par le hook d'authentification de l'application
(jeton widget validé par Grist, accès éditeur requis).
"""

from flask import Blueprint, Response, g, jsonify, request
from sqlalchemy import func, select

from api.shared import config_manager, mark_configs_used, sync_manager
from api.responses import missing_config_response
from configuration.exceptions import ConfigNotFoundError
from database.models import SyncLog
from database.session import SessionLocal
from security.widget_auth import request_authorized_config
from sync.exceptions import DocumentSyncBusyError, TooManySyncsError
from sync.sync_manager import missing_sync_fields
from utils.formatter import to_local_iso
from utils.log import full_message_of, log, log_error

sync_routes = Blueprint("sync", __name__, url_prefix="/api/sync")


@sync_routes.get("/latest/by-document")
def latest_by_document():
    """
    Dernière synchronisation de chaque démarche du document du jeton widget,
    lisible même sans aucune configuration sauvegardée pour l'utilisateur.

    Le document filtré est celui de l'identité validée du jeton, jamais un
    paramètre de requête. La réponse ne contient ni otp_config_id, ni
    grist_user_id, ni le détail des erreurs par dossier.
    """
    identity = g.get("widget_identity") or {}
    grist_doc_id = str(identity.get("docId") or "")

    db = SessionLocal()

    try:
        # Les lignes sont insérées en fin de synchro : l'identifiant le plus
        # grand est la plus récente
        latest_ids = (
            select(func.max(SyncLog.id))
            .where(
                SyncLog.grist_doc_id == grist_doc_id,
                SyncLog.demarche_number.is_not(None),
            )
            .group_by(SyncLog.demarche_number)
        )

        latest_syncs = db.scalars(
            select(SyncLog)
            .where(SyncLog.id.in_(latest_ids))
            .order_by(SyncLog.demarche_number)
        )

        return jsonify(
            {
                "success": True,
                "syncs": [
                    {
                        "demarche_number": sync.demarche_number,
                        "timestamp": to_local_iso(sync.timestamp),
                        "status": sync.status,
                        "success_count": sync.success_count,
                        "error_count": sync.error_count,
                        "message": sync.message,
                        "auto": sync.auto,
                    }
                    for sync in latest_syncs
                ],
            }
        )

    except Exception as e:
        log_error(
            "Erreur lors de la lecture des dernières synchronisations du document"
            f" {grist_doc_id}: {full_message_of(e)}"
        )

        return jsonify({"success": False, "message": "Erreur interne du serveur"}), 500

    finally:
        db.close()


@sync_routes.get("/latest/by-demarche")
def latest_by_demarche():
    """
    Dernière synchronisation de chaque démarche sauvegardée de l'utilisateur et
    du document du jeton widget, dans l'ordre de l'écran ; les démarches jamais
    synchronisées sont absentes
    """
    identity = g.get("widget_identity") or {}
    grist_user_id = str(identity.get("userId") or "")
    grist_doc_id = str(identity.get("docId") or "")

    db = SessionLocal()

    try:
        configs = config_manager.load_config(
            grist_user_id=grist_user_id, grist_doc_id=grist_doc_id
        )

        # Les lignes sont insérées en fin de synchro : l'identifiant le plus
        # grand est la plus récente
        latest_ids = (
            select(func.max(SyncLog.id))
            .where(
                SyncLog.otp_config_id.in_(
                    [config["otp_config_id"] for config in configs]
                )
            )
            .group_by(SyncLog.otp_config_id)
        )
        latest_syncs = {
            sync.otp_config_id: sync
            for sync in db.scalars(select(SyncLog).where(SyncLog.id.in_(latest_ids)))
        }

        return jsonify(
            {
                "success": True,
                "syncs": [
                    {
                        "otp_config_id": config["otp_config_id"],
                        "demarche_number": config["demarche_number"],
                        "timestamp": to_local_iso(sync.timestamp),
                        "status": sync.status,
                        "success_count": sync.success_count,
                        "error_count": sync.error_count,
                        "message": sync.message,
                        "auto": sync.auto,
                    }
                    for config in configs
                    if (sync := latest_syncs.get(config["otp_config_id"]))
                ],
            }
        )

    except Exception as e:
        log_error(
            f"Erreur lors de la lecture des dernières synchronisations par démarche: {full_message_of(e)}"
        )
        return jsonify({"success": False, "message": "Erreur interne du serveur"}), 500
    finally:
        db.close()


@sync_routes.post("")
def start_sync():
    """Démarre la synchronisation manuelle de la configuration autorisée."""
    try:
        data = request.get_json(silent=True) or {}

        # La configuration exécutée est celle autorisée par le hook
        # d'authentification ; l'ID n'est jamais relu depuis le corps.
        server_config, requested_config_id = request_authorized_config()
        if server_config is None:
            return missing_config_response(
                requested_config_id, "ID de configuration requis"
            )
        # Synchro complète demandée par l'utilisateur : booléen strict, pour
        # qu'une valeur mal formée ne lance pas une synchro incrémentale
        force_full_sync = data.get("force_full_sync", False)
        if not isinstance(force_full_sync, bool):
            return jsonify(
                {"success": False, "message": "force_full_sync doit être un booléen"}
            ), 400

        # Validation simple de la configuration serveur
        missing_fields = missing_sync_fields(server_config)

        if missing_fields:
            return jsonify(
                {
                    "success": False,
                    "message": f"Configuration incomplète. Champs manquants: {', '.join(missing_fields)}",
                    "missing_fields": missing_fields,
                }
            ), 400

        # Démarrer la tâche avec la configuration serveur sécurisée
        task_id = sync_manager.start_sync(
            server_config, auto=False, force_full_sync=force_full_sync
        )
        mark_configs_used([server_config["otp_config_id"]])

        return jsonify(
            {
                "success": True,
                "task_id": task_id,
                "message": "Synchronisation démarrée",
                "demarche_number": server_config["demarche_number"],
                "doc_id": server_config["grist_doc_id"],
            }
        )

    except ConfigNotFoundError:
        raise
    except DocumentSyncBusyError:
        return _sync_refused_response(DocumentSyncBusyError.MESSAGE, 409)
    except TooManySyncsError:
        return _sync_refused_response(TooManySyncsError.MESSAGE, 429)
    except Exception as e:
        log_error(f"Erreur lors du démarrage de la synchronisation: {full_message_of(e)}")
        return jsonify({"success": False, "message": "Erreur interne du serveur"}), 500


@sync_routes.post("/all")
def start_sync_all():
    """
    Démarre la synchronisation de toutes les démarches de l'utilisateur
    (« Tout synchroniser »), une par une. Les démarches incomplètes sont ignorées.
    """
    # L'identité vient du jeton widget, vérifié par l'authentification.
    identity = g.get("widget_identity") or {}
    grist_user_id = str(identity.get("userId") or "")
    grist_doc_id = str(identity.get("docId") or "")

    try:
        configs = [
            config
            for config in config_manager.load_config(
                grist_user_id=grist_user_id, grist_doc_id=grist_doc_id
            )
            if not missing_sync_fields(config)
        ]

        if not configs:
            return jsonify(
                {"success": False, "message": "Aucune démarche à synchroniser"}
            ), 400

        task_ids = sync_manager.start_sync_series(
            (grist_user_id, grist_doc_id), configs
        )
        mark_configs_used(config["otp_config_id"] for config in configs)

        return jsonify(
            {
                "success": True,
                "message": "Synchronisation de toutes les démarches démarrée",
                "syncs": [
                    {
                        "otp_config_id": config["otp_config_id"],
                        "demarche_number": config["demarche_number"],
                        "task_id": task_id,
                    }
                    for config, task_id in zip(configs, task_ids)
                ],
            }
        )

    except DocumentSyncBusyError:
        return _sync_refused_response(DocumentSyncBusyError.MESSAGE, 409)
    except TooManySyncsError:
        return _sync_refused_response(TooManySyncsError.MESSAGE, 429)
    except Exception as e:
        log_error(
            f"Erreur lors du démarrage de la synchronisation de toutes les démarches: {full_message_of(e)}"
        )
        return jsonify({"success": False, "message": "Erreur interne du serveur"}), 500


# --- Helpers privés ---


def _sync_refused_response(message: str, status: int) -> tuple[Response, int]:
    """
    Refus de lancer une synchro : 409 si le document est déjà en cours de
    synchro, 429 si le plafond de synchros simultanées est atteint. Le message
    est une constante, jamais le texte de l'exception levée.
    """
    log(f"Synchronisation refusée ({status}) : {message}")
    return jsonify({"success": False, "message": message}), status
