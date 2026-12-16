# -*- coding: utf-8 -*-
"""
Détection des dossiers supprimés de Démarches Simplifiées, via le champ
`deletedDossiers` de l'API DN. Interroge l'API directement (plus de comparaison
par absence) et met à jour les colonnes dossiers_supprimes_DN, etat_suppression,
date_suppression et raison_suppression dans Grist.

Ces colonnes sont créées avec la table dossiers (`grist.tables`) : la tâche ne
fait que les remplir. L'écriture des dossiers les vide quand DN renvoie à nouveau
un dossier, donc quand il est restauré depuis la corbeille.
"""

from datetime import datetime, timedelta

from dn.client import get_deleted_dossiers
from grist.tables import (
    DELETED_COLUMN_ID,
    DELETION_DATE_COLUMN_ID,
    DELETION_REASON_COLUMN_ID,
    DELETION_STATE_COLUMN_ID,
    DELETION_STATE_DEFINITIVE,
    DELETION_STATE_TRASH,
)
from sync.incremental import ISO_DATE_FORMAT
from utils.log import log

# DN purge un dossier en construction après deux semaines de corbeille, mais date
# sa suppression définitive du jour de mise à la corbeille : sans ce recul, une
# synchronisation incrémentale ne verrait pas la purge. La marge au-delà des deux
# semaines couvre un retard de la purge chez DN.
DEFINITIVE_DELETION_LOOKBACK = timedelta(days=30)


def check_deleted_dossiers(client, table_id, demarche_number, deleted_since=None):
    """
    Récupère les dossiers supprimés directement depuis l'API DN (deletedDossiers)
    et met à jour les colonnes correspondantes dans Grist.

    Args:
        client:          Instance GristClient
        table_id:        ID de la table dossiers
        demarche_number: Numéro de la démarche
        deleted_since:   ISO8601DateTime optionnel, pour limiter aux suppressions récentes

    Returns:
        dict: {"ds_deleted_total": int, "newly_marked": int, "deleted_numbers": list[int]}
    """
    log("\n--- Vérification des dossiers supprimés (API DN) ---")
    log(
        f"  deleted_since utilisé : {deleted_since or '(aucun — récupération complète)'}"
    )

    deleted_dossiers = get_deleted_dossiers(
        demarche_number, deleted_since=_with_lookback(deleted_since)
    )
    log(f"  Dossiers supprimés côté DN : {len(deleted_dossiers)}")

    if not deleted_dossiers:
        log("  Aucun dossier supprimé détecté.")
        log("--- Fin vérification dossiers supprimés ---\n")
        return {"ds_deleted_total": 0, "newly_marked": 0}

    grist_dict = client.get_existing_dossier_numbers(table_id)
    newly_marked = _mark_deleted_in_grist(
        client, table_id, grist_dict, deleted_dossiers
    )

    log("--- Fin vérification dossiers supprimés ---\n")

    return {
        "ds_deleted_total": len(deleted_dossiers),
        "newly_marked": newly_marked,
        "deleted_numbers": sorted(d["number"] for d in deleted_dossiers),
    }


# --- Helpers privés (module) ---


def _with_lookback(deleted_since: str | None) -> str | None:
    """Date à demander à DN pour voir les purges survenues depuis `deleted_since`."""
    if not deleted_since:
        return None

    since = datetime.strptime(deleted_since, ISO_DATE_FORMAT)

    return (since - DEFINITIVE_DELETION_LOOKBACK).strftime(ISO_DATE_FORMAT)


def _mark_deleted_in_grist(client, table_id, grist_dict, deleted_dossiers):
    """PATCH en batch les records à marquer comme supprimés, avec état, date et raison."""
    records = []
    for d in deleted_dossiers:
        num_str = str(d["number"])
        if num_str not in grist_dict:
            continue
        records.append(
            {
                "id": grist_dict[num_str],
                "fields": {
                    DELETED_COLUMN_ID: True,
                    DELETION_STATE_COLUMN_ID: (
                        DELETION_STATE_DEFINITIVE
                        if d["definitive"]
                        else DELETION_STATE_TRASH
                    ),
                    DELETION_DATE_COLUMN_ID: d.get("dateSupression"),
                    DELETION_REASON_COLUMN_ID: d.get("reason"),
                },
            }
        )

    if not records:
        return 0

    response = client.patch_records(table_id, records)

    if response.status_code == 200:
        log(f"  {len(records)} dossiers marqués supprimés dans Grist.")
        return len(records)

    # Échec signalé à l'appelant : le repère `deleted_since` ne doit pas avancer,
    # sinon ces suppressions ne seraient jamais redemandées à DN.
    raise RuntimeError(
        f"PATCH Grist en échec ({len(records)} dossiers à marquer supprimés) : "
        f"{response.status_code} - {response.text}"
    )
