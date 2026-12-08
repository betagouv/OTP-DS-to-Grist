"""Réponses HTTP standardisées de la couche API."""

from flask import Response, jsonify


def error_response(message: str, status: int) -> tuple[Response, int]:
    """Réponse JSON d'erreur standardisée."""
    return jsonify({"success": False, "message": message}), status


def config_not_found_response(otp_config_id: int | str) -> tuple[Response, int]:
    """404 référençant la configuration demandée."""
    return error_response(f"Configuration non trouvée (id={otp_config_id})", 404)


def missing_config_response(
    requested_id: int | None, missing_id_message: str
) -> tuple[Response, int]:
    """Réponse quand aucune configuration n'est autorisée pour la requête.

    404 si un identifiant était demandé mais ne correspond à aucune
    configuration, 400 avec `missing_id_message` si aucun n'était demandé.
    """
    if requested_id is not None:
        return config_not_found_response(requested_id)

    return error_response(missing_id_message, 400)
