"""Parse la sortie du sous-processus de synchro (stdout et stderr) : statistiques,
erreurs et lignes techniques du contrat de ligne (préfixes définis dans utils/log.py)."""

import json
import re
import subprocess
from datetime import datetime, timezone

from utils.log import SYNC_ERRORS_PREFIX, SYNC_LOG_VALUES_PREFIX, timestamped_error


def read_sync_errors(output_lines: list[str]) -> dict:
    """Erreurs émises par le sous-processus (ligne SYNC_ERRORS) : aucune si la
    ligne est absente ; si elle est illisible, une erreur générale le signale."""
    errors = {"dossiers": [], "dossiers_total": 0, "general": []}
    for line in output_lines:
        if not line.startswith(SYNC_ERRORS_PREFIX):
            continue
        payload = line[len(SYNC_ERRORS_PREFIX) :]
        try:
            emitted = json.loads(payload)
        except ValueError:
            emitted = None
        if not isinstance(emitted, dict):
            errors["general"].append(
                timestamped_error(f"Ligne SYNC_ERRORS illisible : {payload}")
            )
            continue
        errors.update(emitted)
    return errors


def extract_errors(e: Exception, output_lines: list[str]) -> list[str]:
    """Extrait les messages d'erreur depuis stderr et stdout.

    Les artefacts de traceback Python du stderr (en-tête, frames indentées)
    sont filtrés : seul le message d'erreur final reste affichable, le détail
    complet étant conservé dans les logs.
    """
    error_parts = []

    # CalledProcessError contient le stderr du subprocess
    if isinstance(e, subprocess.CalledProcessError) and e.stderr:
        error_parts.extend(extract_stderr_errors(e.stderr))

    # log_error() écrit dans stdout avec le préfixe "ERREUR: "
    error_parts.extend(
        message
        for line in output_lines
        if (message := error_message(line)) is not None
    )

    return error_parts


def error_message(line: str) -> str | None:
    """Message porté par une ligne `ERREUR: …` de la sortie du script (préfixe
    retiré, casse ignorée) ; None pour toute autre ligne."""
    if not re.search(r"ERREUR:", line, re.IGNORECASE):
        return None

    return re.sub(r"^ERREUR:\s*", "", line, flags=re.IGNORECASE)


def extract_stderr_errors(stderr: str) -> list[str]:
    """Lignes affichables du stderr du script : lignes vides et artefacts de
    traceback Python écartés, seul le message d'exception final reste."""
    return [
        line.strip()
        for line in stderr.strip().split("\n")
        if line.strip() and not _is_traceback_artifact(line)
    ]


# --- Helpers privés ---


def _is_traceback_artifact(line: str) -> bool:
    """Une ligne brute de stderr appartenant à un bloc de traceback Python.

    L'en-tête et les frames sont indentés ; le message d'exception final d'un
    traceback ne l'est pas : il reste donc affichable.
    """
    if line.startswith("Traceback (most recent call last):"):
        return True

    return line.startswith((" ", "\t", 'File "'))


def _parse_success_count(line: str) -> tuple[int | None, int | None]:
    """Extrait le nombre de succès depuis une ligne de log"""
    if "Dossiers traités avec succès:" not in line:
        return None, None

    try:
        parts = line.split(":", 1)
        if len(parts) <= 1:
            return None, None

        num_str = parts[1].strip()

        if "/" in num_str:
            # Format "X/Y"
            success = int(num_str.split("/")[0].strip())
            total = int(num_str.split("/")[1].strip())
            return success, total

        # Format "X"
        success = int(num_str)
        return success, None
    except (ValueError, IndexError):
        return None, None


def _parse_error_count(line: str) -> int | None:
    """Extrait le nombre d'erreurs depuis une ligne de log"""
    if "Dossiers en échec:" not in line:
        return None

    try:
        parts = line.split(":", 1)
        if len(parts) <= 1:
            return None
        return int(parts[1].strip())
    except (ValueError, IndexError):
        return None


class SyncLogValuesParseError(Exception):
    """Valeurs de fin de sync présentes dans la sortie mais illisibles."""


def _parse_sync_log_values(line: str) -> dict | None:
    """Extrait les valeurs de fin de sync d'une ligne de sortie.

    Renvoie None si la ligne n'en porte pas ; lève SyncLogValuesParseError
    si elles sont présentes mais illisibles.
    """
    if not line.startswith(SYNC_LOG_VALUES_PREFIX):
        return None
    payload = line[len(SYNC_LOG_VALUES_PREFIX) :]
    try:
        values = json.loads(payload)
    except ValueError as e:
        raise SyncLogValuesParseError(f"JSON illisible: {payload!r}") from e
    if not isinstance(values, dict):
        raise SyncLogValuesParseError(f"Contenu non-dict: {payload!r}")

    return values


def parse_output(output_lines: list[str]) -> dict:
    """
    Parse les lignes de log et retourne les statistiques de synchronisation.
    Args:
        output_lines: Liste des lignes de sortie du script de synchronisation
    Returns:
        dict avec: success, sync_reason, message, dossier_count,
                   success_count, error_count, total_processed,
                   errors, timestamp, already_up_to_date
    """
    success_count = 0
    error_count = 0
    total_processed = 0
    errors_list = []

    nb_deleted = 0
    duration_seconds = None
    modified_dossiers_since = None
    deleted_dossiers_since = None
    sync_log_values_error = False
    # La ligne SYNC_ERRORS porte des messages libres : une phrase de bilan
    # qu'ils contiendraient ne doit pas fausser les statistiques
    output_lines = [
        line for line in output_lines if not line.startswith(SYNC_ERRORS_PREFIX)
    ]
    # Parser la sortie pour extraire les statistiques
    for line in output_lines:
        # Essayer de parser succès
        success_parsed, total_parsed = _parse_success_count(line)
        if success_parsed is not None:
            success_count = success_parsed
            if total_parsed is not None:
                total_processed = total_parsed

        # Essayer de parser erreurs
        error_parsed = _parse_error_count(line)
        if error_parsed is not None:
            error_count = error_parsed

        # Essayer de parser total (si présent dans logs)
        if "Total dossiers traités:" in line:
            try:
                total_processed = int(line.split(":")[1].strip())
            except (ValueError, IndexError):
                pass

        # Valeurs de fin de sync : si présentes mais illisibles, le flag
        # sync_log_values_error le signale (compteurs préservés).
        try:
            sync_log_values = _parse_sync_log_values(line)
        except SyncLogValuesParseError:
            sync_log_values_error = True
        else:
            if sync_log_values is not None:
                duration_seconds = sync_log_values.get("duration_seconds")
                modified_dossiers_since = sync_log_values.get("modified_dossiers_since")
                deleted_dossiers_since = sync_log_values.get("deleted_dossiers_since")

        # Essayer de parser le nombre de dossiers supprimés côté DN
        if "Nombre de dossiers marqués supprimés dans Grist :" in line:
            try:
                nb_deleted = int(
                    line.split("Nombre de dossiers marqués supprimés dans Grist :")[
                        -1
                    ].strip()
                )
            except (ValueError, IndexError):
                pass

    # Calculer total si pas déjà extrait
    if total_processed == 0:
        total_processed = success_count + error_count

    # Détecter si Grist était déjà à jour
    already_up_to_date = (
        success_count == 0
        and error_count == 0
        and nb_deleted == 0
        and any(
            "déjà à jour" in line or "Aucun dossier modifié" in line
            for line in output_lines
        )
    )

    message = (
        f"Synchronisation terminée: {success_count}/{total_processed} dossiers synchronisés"
        if error_count == 0
        else f"Synchronisation terminée avec {error_count} erreurs sur {total_processed} dossiers"
    )
    if nb_deleted > 0:
        message += f" — {nb_deleted} dossier(s) à la corbeille ou supprimé(s) dans DN"

    return {
        "success": error_count == 0,
        "sync_reason": "already_up_to_date" if already_up_to_date else "synced",
        "message": message,
        "dossier_count": total_processed,
        "success_count": success_count,
        "error_count": error_count,
        "total_processed": total_processed,
        "deleted_dossiers_count": nb_deleted,
        "duration_seconds": duration_seconds,
        "modified_dossiers_since": modified_dossiers_since,
        "deleted_dossiers_since": deleted_dossiers_since,
        "sync_log_values_error": sync_log_values_error,
        "errors": errors_list,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
