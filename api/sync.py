"""Blueprint des routes de synchronisation (préfixe /api/sync).

Chaque route est protégée par le hook d'authentification de l'application
(jeton widget validé par Grist, accès éditeur requis).
"""

from flask import Blueprint, g, jsonify
from sqlalchemy import func, select

from database.models import SyncLog
from database.session import SessionLocal
from utils.formatter import to_local_iso
from utils.log import log_error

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
            f" {grist_doc_id}: {e}"
        )

        return jsonify({"success": False, "message": "Erreur interne du serveur"}), 500

    finally:
        db.close()
