"""
Module spécialisé pour le traitement
des blocs répétables dans les formulaires Démarches Simplifiées.
Ce module extrait, transforme et stocke les données des blocs répétables dans Grist.
"""
import json
from datetime import datetime
from typing import Any, Dict

from dn.extract import RepetableField, RepetableRow
from grist.client import GristClient
from grist.exceptions import GristDocumentIdMissingError, GristReadError
from grist.formatter import format_value, normalize_dossier_number
from grist.utils import normalize_column_name
from utils.log import log, log_verbose, log_error

# Taille max d'un lot de suppressions envoyé à Grist.
DELETE_BATCH_SIZE = 500


def auto_fix_missing_columns_optimized(client, table_id, records_payload):
    """
    Version unique et optimisée pour corriger automatiquement toutes les colonnes manquantes.

    Args:
        client: Instance GristClient
        table_id: ID de la table
        records_payload: Payload original

    Returns:
        tuple: (success: bool, response)
    """
    try:
        # 1. Récupérer les colonnes existantes
        existing_columns = set(client.get_columns(table_id))

        if not existing_columns:
            log_error(f"    [AUTO-FIX] Impossible de recuperer les colonnes existantes")
            return False, None

        # 2. Analyser toutes les colonnes nécessaires dans le payload
        required_columns = set()
        column_types = {}

        if "records" in records_payload:
            for record in records_payload["records"]:
                if "fields" in record:
                    for field_name, value in record["fields"].items():
                        required_columns.add(field_name)

                        # Déterminer le type de colonne
                        if field_name not in column_types:
                            if isinstance(value, bool):
                                column_types[field_name] = "Bool"

                            elif isinstance(value, int):
                                column_types[field_name] = "Int"

                            elif isinstance(value, float):
                                column_types[field_name] = "Numeric"

                            elif isinstance(value, str) and value:
                                try:
                                    datetime.fromisoformat(value.replace('Z', '+00:00'))
                                    column_types[field_name] = "DateTime"
                                except Exception:
                                    column_types[field_name] = "Text"
                            else:
                                column_types[field_name] = "Text"

        # 3. Identifier les colonnes manquantes
        missing_columns = required_columns - existing_columns

        # 4. Ajouter toutes les colonnes manquantes en une seule requête si nécessaire
        if missing_columns:
            log(f"    [AUTO-FIX] Ajout de {len(missing_columns)} colonnes: {list(missing_columns)}")

            columns_to_add = []
            for col_name in missing_columns:
                col_type = column_types.get(col_name, "Text")
                columns_to_add.append({"id": col_name, "type": col_type})

            add_response = client.add_columns(table_id, columns_to_add)

            if add_response.status_code != 200:
                log_error(f"    [AUTO-FIX] ECHEC ajout colonnes: {add_response.text}")
                return False, add_response

            log(f"    [AUTO-FIX] SUCCES: {len(missing_columns)} colonnes ajoutees")

        # 5. Tenter l'insertion des données
        response = client.post_records(table_id, records_payload["records"])

        if response.status_code in [200, 201]:
            log(f"    [AUTO-FIX] SUCCES: Donnees inserees")
            return True, response
        else:
            log_error(f"    [AUTO-FIX] ECHEC insertion: {response.status_code} - {response.text}")
            return False, response

    except Exception as e:
        log_error(f"    [AUTO-FIX] Exception: {str(e)}")
        return False, None


def should_skip_field(field, problematic_ids=None):
    """
    Détermine si un champ doit être ignoré.
    Utilise la même logique que dossier_to_flat_data pour la cohérence.

    Args:
        field: Le champ à vérifier
        problematic_ids: Set des IDs problématiques

    Returns:
        bool: True si le champ doit être ignoré
    """
    # Ignorer par type (même logique que dossier_to_flat_data)
    if field.get("__typename") in ["HeaderSectionChamp", "ExplicationChamp"]:
        return True

    # Ignorer par ID problématique
    if problematic_ids and field.get("id") in problematic_ids:
        return True

    # Ignorer par type de champ (au cas où)
    if field.get("type") in ["header_section", "explication"]:
        return True

    return False


def should_skip_field_unified(field, problematic_ids=None):
    # Filtrage par typename (même logique que grist/tables.py)
    if field.get("__typename") in [
        "HeaderSectionChampDescriptor",
        "ExplicationChampDescriptor",
        "HeaderSectionChamp",
        "ExplicationChamp"
    ]:
        return True

    # Filtrage par type (même logique que grist/tables.py)
    if field.get("type") in [
        "header_section",
        "explication",
        "piece_justificative"
    ]:
        return True

    # Filtrage par ID problématique (transmission depuis grist/tables.py)
    if problematic_ids and field.get("champDescriptorId") in problematic_ids:
        return True

    return False


def extract_geo_data(geo_area: Dict[str, Any]) -> Dict[str, Any]:
    """
    Extrait les données géographiques d'une zone.
    Version améliorée pour extraire correctement les coordonnées WKT.

    Args:
        geo_area: Dictionnaire contenant les données d'une zone géographique

    Returns:
        dict: Données géographiques extraites
    """
    geo_data = {
        "geo_id": geo_area.get("id"),
        "geo_source": geo_area.get("source"),
        "geo_description": geo_area.get("description", "Sans description"),
        "geo_commune": geo_area.get("commune"),
        "geo_numero": geo_area.get("numero"),
        "geo_section": geo_area.get("section"),
        "geo_prefixe": geo_area.get("prefixe"),
        "geo_surface": geo_area.get("surface"),
    }

    # Traiter les données géométriques
    geometry = geo_area.get("geometry", {})
    geo_type = geometry.get("type")
    coordinates = geometry.get("coordinates")

    geo_data["geo_type"] = geo_type

    # Stocker les coordonnées brutes sous forme de chaîne JSON
    if coordinates:
        try:
            geo_data["geo_coordinates"] = json.dumps(coordinates)
        except (TypeError, ValueError):
            geo_data["geo_coordinates"] = str(coordinates)

    # Créer la géométrie WKT (Well-Known Text) si possible
    if geo_type and coordinates:
        wkt = None
        try:
            if geo_type == "Point":
                # Point: POINT(X Y)
                wkt = f"POINT({coordinates[0]} {coordinates[1]})"

            elif geo_type == "LineString":
                # LineString: LINESTRING(X1 Y1, X2 Y2, ...)
                points = ", ".join([f"{p[0]} {p[1]}" for p in coordinates])
                wkt = f"LINESTRING({points})"

            elif geo_type == "Polygon":
                # Polygon: POLYGON((X1 Y1, X2 Y2, ..., X1 Y1), (hole1), (hole2), ...)
                rings = []
                for ring in coordinates:
                    # S'assurer que le premier et le dernier point sont identiques (fermer l'anneau)
                    if ring[0] != ring[-1]:
                        ring = ring + [ring[0]]

                    points = ", ".join([f"{p[0]} {p[1]}" for p in ring])
                    rings.append(f"({points})")

                wkt = f"POLYGON({', '.join(rings)})"

            elif geo_type == "MultiPoint":
                # MultiPoint: MULTIPOINT((X1 Y1), (X2 Y2), ...)
                points = ", ".join([f"({p[0]} {p[1]})" for p in coordinates])
                wkt = f"MULTIPOINT({points})"

            elif geo_type == "MultiLineString":
                # MultiLineString: MULTILINESTRING((X1 Y1, X2 Y2, ...), (X1 Y1, X2 Y2, ...), ...)
                linestrings = []
                for line in coordinates:
                    points = ", ".join([f"{p[0]} {p[1]}" for p in line])
                    linestrings.append(f"({points})")

                wkt = f"MULTILINESTRING({', '.join(linestrings)})"

            elif geo_type == "MultiPolygon":
                # MultiPolygon: MULTIPOLYGON(((X1 Y1, X2 Y2, ..., X1 Y1), (hole1), ...), (...), ...)
                polygons = []
                for polygon in coordinates:
                    rings = []
                    for ring in polygon:
                        # S'assurer que le premier et le dernier point sont identiques
                        if ring[0] != ring[-1]:
                            ring = ring + [ring[0]]

                        points = ", ".join([f"{p[0]} {p[1]}" for p in ring])
                        rings.append(f"({points})")

                    polygons.append(f"({', '.join(rings)})")

                wkt = f"MULTIPOLYGON({', '.join(polygons)})"

            elif geo_type == "GeometryCollection":
                # Non pris en charge pour l'instant
                wkt = None
                log(f"  Type de géométrie non pris en charge: {geo_type}")

            geo_data["geo_wkt"] = wkt

        except Exception as e:
            log(f"  Erreur lors de la création du WKT pour le type {geo_type}: {str(e)}")
            geo_data["geo_wkt"] = None

    return geo_data


def repetable_row_key(dossier_number: Any, block_row_id: str) -> str:
    """
    Clé unique d'une ligne de bloc répétable dans la table de son bloc :
    couple (numéro de dossier, block_row_id).

    Le block_row_id seul ne suffit pas : deux dossiers peuvent partager le même
    id de ligne DN (ex. dossier dupliqué par l'usager), et la ligne de l'un
    écraserait celle de l'autre. Le numéro est normalisé pour que 123 et 123.0
    (valeur relue depuis Grist) donnent la même clé.
    """
    return f"{normalize_dossier_number(dossier_number)}:{block_row_id}"


def get_existing_repetable_rows(client: GristClient, table_id: str) -> dict[str, int]:
    """
    Charge les lignes existantes d'une table de bloc répétable.

    Retourne un dict {repetable_row_key(dossier, block_row_id): id Grist}.
    Les lignes sans dossier_number ou sans block_row_id sont ignorées : elles ne
    peuvent être ni retrouvées ni purgées.
    Lève GristReadError si la lecture échoue : un dict vide ferait recréer
    toutes les lignes du bloc et désactiverait la purge sans le dire.
    """
    if not client.doc_id:
        raise GristDocumentIdMissingError()

    log_verbose(f"Récupération de tous les enregistrements de la table {table_id}")
    response = client.get_records(table_id)
    if response.status_code != 200:
        raise GristReadError(table_id, response)

    records_dict = {}
    for record in response.json().get("records") or []:
        fields = record.get("fields") or {}
        record_id = record.get("id")
        dossier_number = fields.get("dossier_number")
        block_row_id = fields.get("block_row_id")
        if record_id is None or dossier_number in (None, "") or not block_row_id:
            continue
        records_dict[repetable_row_key(dossier_number, block_row_id)] = record_id

    log(f"  {len(records_dict)} lignes existantes dans la table {table_id}")
    return records_dict


def _update_cache_after_create(client, table_id, batch, response, existing_rows):
    """
    Reporte dans `existing_rows` (mis à jour en place) les IDs des lignes que
    Grist vient de créer, pour que les pages suivantes les retrouvent sans
    refetch de la table.

    `POST /records` ne renvoie que des IDs ({"records": [{"id": ...}]}), dans
    l'ordre des enregistrements envoyés (ordre conservé par
    GristClient._send_records quand il découpe le payload). L'appariement est
    donc positionnel, mais vérifié : en cas d'écart de longueur ou d'ID
    manquant, on ne devine pas, on recharge la table.
    """
    try:
        created_records = response.json().get("records", [])
    except Exception:
        created_records = []

    if len(created_records) != len(batch):
        log_error(
            f"  [CACHE] {table_id} : {len(batch)} lignes envoyées, "
            f"{len(created_records)} IDs reçus, rechargement de la table"
        )
        _reload_cache(client, table_id, existing_rows)
        return

    for index, record_input in enumerate(batch):
        new_id = created_records[index].get("id")
        if new_id is None:
            block_row_id = record_input["fields"].get("block_row_id")
            log_error(
                f"  [CACHE] {table_id} : ID absent pour la ligne {block_row_id} "
                f"(dossier {record_input['fields'].get('dossier_number')}), "
                "rechargement de la table"
            )
            _reload_cache(client, table_id, existing_rows)
            return
        for key in record_input["search_keys"]:
            existing_rows[key] = new_id


def _reload_cache(client, table_id, existing_rows):
    """
    Recharge le cache depuis Grist, en place (le dict est partagé avec
    l'appelant). Pas de clear() : les clés connues sont conservées.
    Si le GET échoue, GristReadError est propagée.
    """
    existing_rows.update(get_existing_repetable_rows(client, table_id))


def process_repetables_batch(
    client: GristClient,
    dossiers_data: list[dict[str, Any]],
    rows: list[RepetableRow],
    table_ids_dict: dict[str, str],
    column_types_dict: dict[str, dict[str, Any]],
    problematic_ids: set[str] | None = None,
    batch_size: int = 50,
    existing_rows_cache: dict[str, dict[str, int]] | None = None,
) -> tuple[int, int]:
    """
    Écrit dans Grist les lignes de blocs répétables extraites d'un lot de
    dossiers. Renvoie (lignes écrites, échecs).

    `rows` sont les lignes extraites de `dossiers_data` par
    `dn.extract.extract_repetable_blocks` ; `dossiers_data` ne sert qu'à savoir
    quels dossiers et quels blocs peuvent être purgés. Tous ses dossiers
    doivent avoir été extraits sans erreur : un dossier sans ligne est
    considéré comme vidé.

    `table_ids_dict` et `column_types_dict` sont indexés par libellé de bloc
    normalisé ; les seconds viennent de `create_columns_from_schema`.

    `existing_rows_cache` ({bloc: {clé de ligne: id Grist}}) est préchargé par
    l'appelant et partagé entre les appels. S'il est fourni, aucun GET de la
    table n'est fait et il est mis à jour en place après chaque création et
    chaque suppression.

    Les lignes Grist d'un dossier que DN ne renvoie plus (ligne supprimée par
    l'usager ou l'instructeur) sont supprimées. Voir `_stale_row_keys` pour les
    garde-fous.
    """
    total_success = 0
    total_errors = 0

    if existing_rows_cache is not None:
        existing_rows_by_block = existing_rows_cache
    else:
        # Comportement historique : GET complet de chaque table à chaque appel
        existing_rows_by_block = {}
        for block_key, table_id in table_ids_dict.items():
            existing_rows_by_block[block_key] = get_existing_repetable_rows(
                client, table_id
            )

    rows_by_block = {}  # {bloc: {"to_update": [], "to_create": [], "existing_rows": {}}}
    seen_keys_by_block = {}  # {bloc: clés des lignes renvoyées par DN}, pour la purge
    failed_dossiers = set()  # dossiers ayant une ligne en erreur, jamais purgés

    for row in rows:
        block_key = normalize_column_name(row.block_label)
        if block_key not in table_ids_dict:
            log_verbose(f"Bloc '{row.block_label}' ignoré (pas de table)")
            continue

        block_data = rows_by_block.setdefault(
            block_key,
            {
                "to_update": [],
                "to_create": [],
                "existing_rows": existing_rows_by_block.get(block_key, {}),
            },
        )
        try:
            records = _row_records(row, column_types_dict[block_key])
        except Exception as e:
            log_error(
                f"Erreur de préparation de la ligne {row.row_index} du bloc "
                f"'{row.block_label}' (dossier {row.dossier_number}) : {e}"
            )
            total_errors += 1
            failed_dossiers.add(normalize_dossier_number(row.dossier_number))
            continue

        for record in records:
            key = repetable_row_key(row.dossier_number, record["block_row_id"])
            seen_keys_by_block.setdefault(block_key, set()).add(key)
            record_id = block_data["existing_rows"].get(key)
            if record_id:
                block_data["to_update"].append({"id": record_id, "fields": record})
            else:
                block_data["to_create"].append({"fields": record, "search_keys": [key]})

    purge_dossiers, protected_blocks = _purge_scope(
        dossiers_data, failed_dossiers, problematic_ids
    )

    # Traiter chaque bloc séparément
    for block_key, data in rows_by_block.items():
        table_id = table_ids_dict[block_key]

        log(f"Traitement du bloc '{block_key}': {len(data['to_update'])} MAJ, {len(data['to_create'])} créations")

        # Traiter les mises à jour par lot
        if data["to_update"]:
            # Normaliser tous les enregistrements
            all_keys = set()
            for record in data["to_update"]:
                all_keys.update(record["fields"].keys())

            normalized_updates = []
            for record in data["to_update"]:
                normalized_fields = {}
                for key in all_keys:
                    normalized_fields[key] = record["fields"].get(key, None)
                normalized_updates.append({
                    "id": record["id"],
                    "fields": normalized_fields
                })

            # Traiter par lots
            for i in range(0, len(normalized_updates), batch_size):
                batch = normalized_updates[i:i+batch_size]

                response = client.patch_records(table_id, batch)

                if response.status_code in [200, 201]:
                    total_success += len(batch)
                else:
                    log_error(f"Erreur MAJ lot: {response.status_code}")
                    # Fallback individuel
                    for individual in batch:
                        individual_response = client.patch_records(table_id, [individual])

                        if individual_response.status_code in [200, 201]:
                            total_success += 1
                        else:
                            total_errors += 1

        # Traiter les créations par lot
        if data["to_create"]:
            for i in range(0, len(data["to_create"]), batch_size):
                batch = data["to_create"][i:i+batch_size]

                # "search_keys" est une métadonnée interne : on ne l'envoie pas à Grist
                clean_records = [{"fields": r["fields"]} for r in batch]
                create_payload = {"records": clean_records}
                response = client.post_records(table_id, clean_records)

                if response.status_code in [200, 201]:
                    total_success += len(batch)
                    _update_cache_after_create(
                        client, table_id, batch, response, data["existing_rows"]
                    )
                else:
                    # AUTO-FIX pour colonnes manquantes
                    if (
                        response.status_code == 400
                        and "Invalid column" in response.text
                    ):
                        log("[AUTO-FIX] Correction colonnes manquantes...")
                        success, fix_response = auto_fix_missing_columns_optimized(
                            client,
                            table_id,
                            create_payload
                        )

                        if success:
                            total_success += len(batch)
                            _update_cache_after_create(
                                client, table_id, batch, fix_response, data["existing_rows"]
                            )
                        else:
                            total_errors += len(batch)
                    else:
                        total_errors += len(batch)

    # Purge : tous les blocs ayant une table, y compris ceux sans aucune ligne
    # dans ce lot (bloc entièrement vidé par l'usager).
    for block_key, table_id in table_ids_dict.items():
        existing_rows = existing_rows_by_block.get(block_key)
        if not existing_rows:
            continue
        family = "annotations" if block_key.startswith("annotation_") else "champs"
        eligible = {
            number
            for number in purge_dossiers[family]
            if block_key not in protected_blocks.get(number, set())
        }
        stale_keys = _stale_row_keys(
            existing_rows, eligible, seen_keys_by_block.get(block_key, set())
        )
        if not stale_keys:
            continue
        deleted, failed = _delete_stale_rows(client, table_id, existing_rows, stale_keys)
        total_errors += failed
        if deleted:
            log(
                f"  Bloc '{block_key}': {deleted} ligne(s) supprimée(s) dans DN "
                "retirée(s) de Grist"
            )

    return total_success, total_errors


# --- Helpers privés (module) ---


def _row_records(
    row: RepetableRow, block_columns: dict[str, Any]
) -> list[dict[str, Any]]:
    """Enregistrements Grist d'une ligne de bloc : un par zone géographique si
    elle a un champ carte rempli, sinon un seul."""
    column_types = {col["id"]: col["type"] for col in block_columns["columns"]}
    descriptor_columns = block_columns.get("descriptor_columns", {})

    values = {}
    geo_zones = []
    for field in row.fields:
        field_columns = descriptor_columns.get(field.descriptor_id, {})
        column_id = field_columns.get(None) or normalize_column_name(field.label)
        for filled_id, value in _field_values(
            field, column_id, field_columns, column_types
        ).items():
            # Une valeur vide n'écrase pas celle d'un champ partageant la colonne
            if value is not None or filled_id not in values:
                values[filled_id] = value
        geo_zones += [
            {**extract_geo_data(geo_area), "field_name": column_id}
            for geo_area in field.geo_areas
        ]

    base_record = {
        "dossier_number": row.dossier_number,
        "block_id": row.block_id,
        "block_row_index": row.row_index,
        "block_row_id": row.row_id,
    }

    def formatted(columns: dict[str, Any]) -> dict[str, Any]:
        return {
            column: format_value(
                value,
                column_types.get(column, "Text"),
                dossier_number=row.dossier_number,
                champ_label=column,
            )
            for column, value in columns.items()
        }

    record = {**base_record, **formatted(values)}
    if not geo_zones:
        return [record]

    return [
        {
            **record,
            "block_row_id": f"{row.row_id}_geo{index}",
            **formatted(geo_zone),
        }
        for index, geo_zone in enumerate(geo_zones, start=1)
    ]


def _field_values(
    field: RepetableField,
    column_id: str,
    field_columns: dict[str | None, str],
    column_types: dict[str, str],
) -> dict[str, Any]:
    """
    Valeurs d'un champ par colonne, sous-colonnes comprises.

    Les colonnes d'un champ vide valent None, pour vider la cellule dans Grist.
    Seule exception : un champ absent du schéma (dossier déposé sur une
    ancienne version du formulaire), dont la colonne n'existe peut-être pas.
    """
    values: dict[str, Any] = dict.fromkeys(field_columns.values())
    if field.value is not None or column_id in column_types:
        values[column_id] = field.value

    for sub_label, value in field.sub_values.items():
        sub_column_id = field_columns.get(sub_label) or normalize_column_name(
            f"{field.label} {sub_label}"
        )
        if sub_column_id in column_types:
            values[sub_column_id] = value

    return values


def _purge_scope(
    dossiers_data: list[dict[str, Any]],
    failed_dossiers: set[str | None],
    problematic_ids: set[str] | None,
) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """
    Ce que la purge peut toucher : les dossiers purgeables de chaque famille
    (champs, annotations), et les blocs à ne jamais purger de chaque dossier.

    Un dossier n'est purgeable que si toutes ses lignes ont pu être préparées,
    et dans une famille que si DN l'a effectivement renvoyée.
    """
    purge_dossiers: dict[str, set[str]] = {"champs": set(), "annotations": set()}
    protected_blocks: dict[str, set[str]] = {}

    for dossier_data in dossiers_data:
        dossier_key = normalize_dossier_number(dossier_data.get("number"))
        if dossier_key is None or dossier_key in failed_dossiers:
            continue
        for family, prefix in (("champs", ""), ("annotations", "annotation_")):
            champs = dossier_data.get(family)
            if not isinstance(champs, list):
                continue
            purge_dossiers[family].add(dossier_key)
            for champ in champs:
                if (
                    problematic_ids
                    and champ["__typename"] == "RepetitionChamp"
                    and champ.get("champDescriptorId") in problematic_ids
                ):
                    protected_blocks.setdefault(dossier_key, set()).add(
                        normalize_column_name(f"{prefix}{champ['label']}")
                    )

    return purge_dossiers, protected_blocks


def _stale_row_keys(
    existing_rows: dict[str, int], eligible_numbers: set[str], seen_keys: set[str]
) -> list[str]:
    """
    Clés du cache appartenant à un dossier purgeable mais que DN n'a pas
    renvoyées pendant cette synchro.

    `eligible_numbers` ne contient que les dossiers du lot :
    - extraits sans erreur de ligne ;
    - dont la famille du bloc (champs ou annotations) a été renvoyée par DN ;
    - pour lesquels le bloc n'a pas été écarté par `problematic_ids`.
    Les lignes des autres dossiers de la table ne sont jamais concernées.
    """
    if not eligible_numbers:
        return []
    return [
        key
        for key in existing_rows
        if key.split(":", 1)[0] in eligible_numbers and key not in seen_keys
    ]


def _delete_stale_rows(
    client: GristClient,
    table_id: str,
    existing_rows: dict[str, int],
    stale_keys: list[str],
) -> tuple[int, int]:
    """
    Supprime de Grist les lignes `stale_keys` par lots de DELETE_BATCH_SIZE,
    et les retire du cache partagé quand la suppression réussit.
    Retourne (lignes supprimées, lignes en échec).
    """
    ids_to_keys = {}
    for key in stale_keys:
        ids_to_keys.setdefault(existing_rows[key], []).append(key)
    record_ids = list(ids_to_keys)

    deleted = 0
    failed = 0
    for i in range(0, len(record_ids), DELETE_BATCH_SIZE):
        batch = record_ids[i:i + DELETE_BATCH_SIZE]
        response = client.delete_records(table_id, batch)
        if response.status_code in [200, 201]:
            deleted += len(batch)
            for record_id in batch:
                for key in ids_to_keys[record_id]:
                    existing_rows.pop(key, None)
        else:
            log_error(
                f"  Échec de la suppression de {len(batch)} ligne(s) dans {table_id} : "
                f"{response.status_code}"
            )
            failed += len(batch)
    return deleted, failed

# Fonctions utilitaires pour la détection de colonnes dans les blocs répétables


def detect_repetable_columns_in_dossier(dossier_data):
    """
    Détecte les colonnes potentielles pour les blocs répétables dans un dossier

    Args:
        dossier_data: Données du dossier

    Returns:
        list: Liste des définitions de colonnes
    """
    columns = [
        {"id": "dossier_number", "type": "Int"},
        {"id": "block_label", "type": "Text"},
        {"id": "block_row_index", "type": "Int"},
        {"id": "block_row_id", "type": "Text"},
        # Colonnes pour les données géographiques (renommées avec préfixe geo_)
        {"id": "field_name", "type": "Text"},
        {"id": "geo_id", "type": "Text"},
        {"id": "geo_source", "type": "Text"},
        {"id": "geo_description", "type": "Text"},
        {"id": "geo_type", "type": "Text"},
        {"id": "geo_coordinates", "type": "Text"},
        {"id": "geo_wkt", "type": "Text"},
        {"id": "geo_commune", "type": "Text"},
        {"id": "geo_numero", "type": "Text"},
        {"id": "geo_section", "type": "Text"},
        {"id": "geo_prefixe", "type": "Text"},
        {"id": "geo_surface", "type": "Numeric"}
    ]

    # Fonction pour explorer récursivement les champs et détecter les colonnes
    def explore_champs(champs, found_columns=None):
        if found_columns is None:
            found_columns = {}

        for champ in champs:
            # Ignorer les champs HeaderSectionChamp et ExplicationChamp
            if champ["__typename"] in [
                "HeaderSectionChamp",
                "ExplicationChamp"
            ]:
                continue

            if champ["__typename"] == "RepetitionChamp":
                # Explorer les lignes répétables pour détecter leurs champs
                for row in champ.get("rows", []):
                    if "champs" in row:
                        for field in row["champs"]:
                            # NOUVEAU : Utiliser should_skip_field pour la cohérence
                            if should_skip_field_unified(field):
                                log_verbose(f"Champ ignoré dans la détection: {field.get('label', 'sans label')}")
                                continue

                            field_label = field["label"]
                            normalized_label = normalize_column_name(field_label)

                            # Déterminer le type de colonne
                            column_type = "Text"  # Type par défaut
                            if field["__typename"] in [
                                "DateChamp",
                                "DatetimeChamp"
                            ]:
                                column_type = "DateTime"
                            elif field["__typename"] in ["DecimalNumberChamp"]:
                                column_type = "Numeric"
                            elif field["__typename"] in ["IntegerNumberChamp"]:
                                column_type = "Int"
                            elif field["__typename"] in [
                                "CheckboxChamp",
                                "YesNoChamp"
                            ]:
                                column_type = "Bool"

                            # Ajouter la colonne si elle n'existe pas déjà
                            if normalized_label not in found_columns:
                                found_columns[normalized_label] = column_type

                            # Pour les types complexes, ajouter aussi une colonne JSON
                            if field["__typename"] in [
                                "CarteChamp",
                                "AddressChamp",
                                "SiretChamp",
                                "LinkedDropDownListChamp",
                                "MultipleDropDownListChamp",
                                "PieceJustificativeChamp",
                                "CommuneChamp",
                                "RNFChamp"
                            ]:
                                json_column = f"{normalized_label}_json"
                                if json_column not in found_columns:
                                    found_columns[json_column] = "Text"

        return found_columns

    # Explorer tous les champs du dossier
    found_columns = explore_champs(dossier_data.get("champs", []))

    # Explorer également les annotations
    if "annotations" in dossier_data:
        found_columns = explore_champs(
            dossier_data.get("annotations", []),
            found_columns
        )

    # Convertir le dictionnaire en liste de définitions de colonnes
    for col_id, col_type in found_columns.items():
        # Ne pas ajouter les colonnes qui existent déjà
        if not any(col["id"] == col_id for col in columns):
            columns.append({"id": col_id, "type": col_type})

    return columns


def detect_repetable_columns_from_multiple_dossiers(dossiers_data):
    """
    Fusionne les définitions de colonnes à partir de plusieurs dossiers.

    Args:
        dossiers_data: Liste des données de dossiers

    Returns:
        list: Liste fusionnée des définitions de colonnes
    """
    all_columns = {}

    # Collecter toutes les colonnes de tous les dossiers
    for dossier_data in dossiers_data:
        columns = detect_repetable_columns_in_dossier(dossier_data)
        for col in columns:
            col_id = col["id"]
            col_type = col["type"]

            if col_id in all_columns:
                # Si le type est différent, prioriser certains types
                existing_type = all_columns[col_id]
                if existing_type == "Text" and col_type != "Text":
                    all_columns[col_id] = col_type
                elif existing_type == "Int" and col_type in [
                    "Numeric",
                    "DateTime"
                ]:
                    all_columns[col_id] = col_type
            else:
                all_columns[col_id] = col_type

    # Convertir le dictionnaire en liste
    result = []
    for col_id, col_type in all_columns.items():
        result.append({"id": col_id, "type": col_type})

    # Ajouter explicitement les colonnes géographiques pour s'assurer qu'elles sont présentes
    geo_columns = [
        {"id": "field_name", "type": "Text"},
        {"id": "geo_id", "type": "Text"},
        {"id": "geo_source", "type": "Text"},
        {"id": "geo_description", "type": "Text"},
        {"id": "geo_type", "type": "Text"},
        {"id": "geo_coordinates", "type": "Text"},
        {"id": "geo_wkt", "type": "Text"},
        {"id": "geo_commune", "type": "Text"},
        {"id": "geo_numero", "type": "Text"},
        {"id": "geo_section", "type": "Text"},
        {"id": "geo_prefixe", "type": "Text"},
        {"id": "geo_surface", "type": "Numeric"}
    ]

    for geo_col in geo_columns:
        if not any(col["id"] == geo_col["id"] for col in result):
            result.append(geo_col)

    return result
