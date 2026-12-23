"""Authentification des requêtes par le jeton widget Grist.

Toute route est protégée par défaut : seules les routes déclarées publiques y
échappent. Le jeton widget porte l'identité certifiée par Grist (utilisateur et
document) ; il est vérifié auprès de Grist, puis rapproché de la configuration
visée. Toutes les routes protégées exigent un accès éditeur.
"""

from typing import Any

from flask import Request, Response, g, jsonify

from configuration.config_manager import ConfigManager
from configuration.exceptions import ConfigNotFoundError
from grist.exceptions import (
    GristBaseUrlNotAllowedError,
    GristKeyAccessError,
    GristUnavailableError,
)
from grist.utils import require_owner_access
from security.exceptions import (
    SecurityValidationError,
    WidgetTokenInvalidError,
    WidgetTokenUnavailableError,
)
from security.widget_token import (
    BASE_URL_HEADER,
    decode_widget_token_identity,
    extract_widget_token,
    validate_widget_token,
)
from utils.log import log_error

# Routes autorisées sans jeton widget. Tout le reste est protégé.
WIDGET_TOKEN_EXEMPT_ENDPOINTS: set[tuple[str, str]] = {
    ("static", "GET"),
    ("index", "GET"),
    ("wip", "GET"),
    # Notifications de DN, authentifiées par leur signature
    ("webhooks.dn", "POST"),
    # Lecture des notifications gardées, avec un jeton d'admin
    ("webhooks.dn_deliveries", "GET"),
}


def authorize_request(
    request: Request, config_manager: ConfigManager
) -> tuple[Response, int] | None:
    """Contrôle le jeton widget et l'accès à la configuration visée."""
    if _is_exempt(request):
        return None

    token = extract_widget_token(request.headers)
    if token is None:
        return _error_response("Jeton widget requis", 401)

    try:
        identity = decode_widget_token_identity(token)
    except WidgetTokenInvalidError:
        return _error_response("Jeton widget invalide", 401)

    data = request.get_json(silent=True) or {}
    try:
        otp_config_id = _requested_config_id(request)
    except ValueError:
        return _error_response("otp_config_id invalide ou ambigu", 400)
    try:
        config = (
            config_manager.load_config_by_id(otp_config_id)
            if otp_config_id is not None
            else None
        )
    except ConfigNotFoundError:
        config = None
    except Exception as e:
        log_error(
            f"Chargement de la configuration {otp_config_id} impossible : {e}"
        )
        return _error_response("Configuration indisponible", 500)

    if config is not None:
        base_url = config.get("grist_base_url")
    else:
        try:
            base_url = _stored_base_url_for_identity(config_manager, identity)
        except Exception as e:
            log_error(
                f"Chargement de la configuration de l'identité impossible : {e}"
            )
            return _error_response("Configuration indisponible", 500)
        if not base_url:
            base_url = (
                request.args.get("grist_base_url")
                or data.get("grist_base_url")
                or data.get("base_url")
                or request.headers.get(BASE_URL_HEADER)
            )

    if not base_url:
        return _error_response("Contexte Grist incomplet", 400)

    try:
        identity = validate_widget_token(
            token, base_url, str(identity.get("docId") or "")
        )
    except GristBaseUrlNotAllowedError as e:
        return _error_response(str(e), 400)
    except WidgetTokenUnavailableError:
        return _error_response("Grist indisponible", 502)
    except WidgetTokenInvalidError:
        return _error_response("Jeton widget invalide", 401)

    g.widget_identity = identity

    if config is not None and not _config_matches_identity(config, identity):
        return _error_response("Forbidden", 403)

    # Config autorisée pour cette requête : les routes l'utilisent telle quelle,
    # sans relire d'identifiant depuis le corps.
    g.authorized_config = config
    g.requested_config_id = otp_config_id

    if identity.get("readOnly") is True:
        return _error_response("Accès éditeur requis", 403)

    api_key = data.get("grist_api_key")
    if api_key:
        try:
            require_owner_access(base_url, api_key, str(identity.get("docId") or ""))
        except GristUnavailableError as e:
            log_error(
                "Vérification de l'accès de la clé API impossible : "
                f"{e.__cause__ or e}"
            )
            return _error_response(str(e), 502)
        except GristKeyAccessError as e:
            return _error_response(str(e), 403)

    return None


def request_authorized_config() -> tuple[dict | None, int | None]:
    """Configuration autorisée par le hook pour la requête en cours.

    Retourne (config, identifiant demandé) : la config vaut None si aucun
    identifiant n'était demandé ou si aucune configuration ne correspond ;
    l'identifiant vaut alors None (400) ou l'identifiant demandé (404).
    """
    return g.get("authorized_config"), g.get("requested_config_id")


# --- Helpers privés ---


def _is_exempt(request: Request) -> bool:
    """Une route est publique quand son couple (endpoint, méthode) est exempté."""
    if request.endpoint is None:
        return True

    return (request.endpoint, request.method) in WIDGET_TOKEN_EXEMPT_ENDPOINTS


def _requested_config_id(request: Request) -> int | None:
    """Identifiant de configuration de la requête, porté uniquement par la query.

    Lève ValueError si la valeur est illisible ou si un identifiant est aussi
    présent dans le corps : le corps n'est jamais une source d'identifiant,
    une telle requête ne doit pas passer sans contrôle d'identité.
    """
    data = request.get_json(silent=True) or {}
    if data.get("otp_config_id") is not None:
        raise SecurityValidationError("otp_config_id présent dans le corps")

    raw_id = request.args.get("otp_config_id")

    if raw_id is None:
        return None

    return _as_int(raw_id)


def _as_int(raw_id: Any) -> int:
    """Entier porté par une source d'identifiant ; ValueError si ce n'en est pas un."""
    if isinstance(raw_id, bool) or not isinstance(raw_id, (int, float, str)):
        raise SecurityValidationError(f"otp_config_id non entier : {raw_id!r}")

    if isinstance(raw_id, float) and not raw_id.is_integer():
        raise SecurityValidationError(f"otp_config_id non entier : {raw_id!r}")

    return int(raw_id)


def _stored_base_url_for_identity(
    config_manager: ConfigManager, identity: dict[str, Any]
) -> str | None:
    """URL de base Grist de la configuration stockée pour l'identité, si elle existe."""
    user_id = identity.get("userId")
    doc_id = identity.get("docId")
    if not user_id or not doc_id:
        return None

    configs = config_manager.load_config(str(user_id), str(doc_id))
    config = next(
        (config for config in configs if config.get("otp_config_id") is not None),
        None,
    )

    return config.get("grist_base_url") if config else None


def _config_matches_identity(
    config: dict[str, Any], identity: dict[str, Any]
) -> bool:
    return str(
        config.get("grist_user_id")
    ) == str(identity.get("userId")) and str(
        config.get("grist_doc_id")
    ) == str(identity.get("docId"))


def _error_response(message: str, status: int) -> tuple[Response, int]:
    return jsonify({"success": False, "message": message}), status
