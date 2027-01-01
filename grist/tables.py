"""
Structure des tables Grist d'une démarche synchronisée : définitions de
colonnes à partir du schéma DN nettoyé, puis création et complétion des
tables (dossiers, champs, annotations, blocs répétables, demandeurs,
instructeurs, avis).
"""

from typing import Any

from dn.client import get_demandeur_type
from dn.extract import get_no_data_descriptor_ids, pj_ocr_sub_label
from grist.client import GristClient
from grist.exceptions import GristReadError, GristWriteError
from grist.utils import normalize_column_name
from utils.log import log, log_error

# Type de colonne Grist pour chaque type de sous-colonne OCR DN. Mêmes types
# que ceux lus à l'extraction des valeurs (vérifié par les tests).
PJ_OCR_GRIST_TYPES = {
    "TextColumn": "Text",
    "EnumColumn": "Text",
    "DateColumn": "Date",
    "IntegerColumn": "Int",
    "DecimalColumn": "Numeric",
}

# Repli quand aucun dossier de l'échantillon ne contient la PJ : seules les
# sous-colonnes RIB sont créées, si le libellé évoque un RIB. Les autres
# natures le seront à la première synchro qui trouve un dossier.
PJ_OCR_RIB_FALLBACK = [
    ("Titulaire", "TextColumn"),
    ("IBAN", "TextColumn"),
    ("BIC", "TextColumn"),
    ("Nom de la Banque", "TextColumn"),
]

# Colonnes de la table dossiers remplies par la tâche des dossiers supprimés
# (`sync.tasks.deleted_dossiers`) et vidées par l'écriture des dossiers.
DELETED_COLUMN_ID = "dossiers_supprimes_DN"
DELETION_STATE_COLUMN_ID = "etat_suppression"
DELETION_DATE_COLUMN_ID = "date_suppression"
DELETION_REASON_COLUMN_ID = "raison_suppression"

# Valeurs de `etat_suppression` (vide pour un dossier non supprimé)
DELETION_STATE_TRASH = "À la corbeille"
DELETION_STATE_DEFINITIVE = "Supprimé définitivement"

# DN ne liste parmi les dossiers que ceux visibles par l'administration : en
# recevoir un prouve qu'il n'est pas, ou plus (restauration), supprimé.
NOT_DELETED_FIELDS = {
    DELETED_COLUMN_ID: False,
    DELETION_STATE_COLUMN_ID: None,
    DELETION_DATE_COLUMN_ID: None,
    DELETION_REASON_COLUMN_ID: None,
}

# Colonnes posées à la création des tables champs et annotations : les
# colonnes du schéma, sans type obligatoire, sont ajoutées ensuite.
CHAMPS_CREATION_COLUMNS = [
    {"id": "dossier_number", "type": "Int"},
    {"id": "champ_id", "type": "Text"},
]
ANNOTATIONS_CREATION_COLUMNS = [{"id": "dossier_number", "type": "Int"}]

# Type de colonne Grist des types de champ DN, hors types texte
CHAMP_GRIST_TYPES = {
    "number": "Numeric",
    "integer_number": "Int",
    "decimal_number": "Numeric",
    "date": "Date",
    "datetime": "DateTime",
    "yes_no": "Bool",
    "checkbox": "Bool",
}

# Sous-colonnes des champs territoriaux, suffixées au nom de la colonne du
# champ. Mêmes sous-libellés que ceux de l'extraction (vérifié par les tests).
TERRITORY_SUFFIXES = {
    "CommuneChampDescriptor": (
        "nom",
        "code_postal",
        "departement",
        "code_insee",
        "code_departement",
    ),
    "PaysChampDescriptor": ("nom", "code"),
    "RegionChampDescriptor": ("nom", "code"),
    "DepartementChampDescriptor": ("nom", "code"),
}

# Colonnes communes aux tables des blocs répétables
REPETABLE_BASE_COLUMNS = [
    {"id": "dossier_number", "type": "Int"},
    {"id": "block_id", "type": "Text"},
    {"id": "block_row_index", "type": "Int"},
    {"id": "block_row_id", "type": "Text"},
]

# Colonnes d'un bloc répétable contenant un champ carte (une ligne par zone)
REPETABLE_GEO_COLUMNS = [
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
    {"id": "geo_surface", "type": "Numeric"},
]

# ========================================
# CRÉATION DES COLONNES DEMANDEURS
# ========================================


def create_demandeurs_pp_columns():
    """
    Crée les colonnes pour la table demandeurs (PersonnePhysique)

    Returns:
        list: Définitions des colonnes Grist
    """
    return [
        {"id": "dossier_number", "type": "Int"},
        {"id": "type", "type": "Text"},
        {"id": "civilite", "type": "Text"},
        {"id": "nom", "type": "Text"},
        {"id": "prenom", "type": "Text"},
        {"id": "email", "type": "Text"},
        {"id": "usager_email", "type": "Text"},
        {"id": "prenom_mandataire", "type": "Text"},
        {"id": "nom_mandataire", "type": "Text"},
        {"id": "depose_par_un_tiers", "type": "Bool"},
        {"id": "connection_usager", "type": "Text"},
    ]


def create_demandeurs_pm_columns():
    """
    Crée les colonnes pour la table demandeurs (PersonneMorale)
    avec tous les champs enrichis SIRENE

    Returns:
        list: Définitions des colonnes Grist
    """
    return [
        # Métadonnées
        {"id": "dossier_number", "type": "Int"},
        {"id": "type", "type": "Text"},
        {"id": "usager_email", "type": "Text"},
        # Identifiants de base
        {"id": "siret", "type": "Text"},
        {"id": "siren", "type": "Text"},
        {"id": "siege_social", "type": "Bool"},
        {"id": "naf", "type": "Text"},
        {"id": "libelle_naf", "type": "Text"},
        # Entreprise (champs enrichis SIRENE)
        {"id": "raison_sociale", "type": "Text"},
        {"id": "nom_commercial", "type": "Text"},
        {"id": "forme_juridique", "type": "Text"},
        {"id": "forme_juridique_code", "type": "Text"},
        {"id": "capital_social", "type": "Text"},
        {"id": "code_effectif_entreprise", "type": "Text"},
        {"id": "numero_tva_intracommunautaire", "type": "Text"},
        {"id": "date_creation", "type": "Date"},
        {"id": "etat_administratif", "type": "Text"},
        # Association (si applicable)
        {"id": "rna", "type": "Text"},
        {"id": "titre_association", "type": "Text"},
        {"id": "objet_association", "type": "Text"},
        {"id": "date_creation_association", "type": "Date"},
        {"id": "date_declaration_association", "type": "Date"},
        {"id": "date_publication_association", "type": "Date"},
        # Adresse enrichie
        {"id": "adresse_label", "type": "Text"},
        {"id": "adresse_type", "type": "Text"},
        {"id": "street_address", "type": "Text"},
        {"id": "street_number", "type": "Text"},
        {"id": "street_name", "type": "Text"},
        {"id": "code_postal", "type": "Text"},
        {"id": "ville", "type": "Text"},
        {"id": "code_insee_ville", "type": "Text"},
        {"id": "departement", "type": "Text"},
        {"id": "code_departement", "type": "Text"},
        {"id": "region", "type": "Text"},
        {"id": "code_region", "type": "Text"},
        {"id": "connection_usager", "type": "Text"},
    ]


def create_demandeurs_columns(demarche_number: int):
    """
    Crée les colonnes pour la table demandeurs selon le type détecté

    Args:
        demarche_number: Numéro de la démarche

    Returns:
        tuple: (list colonnes, str type_detecte)
    """
    demandeur_type = get_demandeur_type(demarche_number)

    if demandeur_type == "PersonnePhysique":
        return create_demandeurs_pp_columns(), demandeur_type

    # PersonneMorale ou None (défaut)
    return create_demandeurs_pm_columns(), demandeur_type


def create_instructeurs_columns():
    """
    Crée les colonnes pour la table instructeurs (niveau démarche)
    1 ligne = 1 instructeur dans 1 groupe

    Returns:
        list: Définitions des colonnes Grist
    """
    return [
        # Groupe instructeur
        {"id": "groupe_instructeur_id", "type": "Text"},
        {"id": "groupe_instructeur_number", "type": "Int"},
        {"id": "groupe_instructeur_label", "type": "Text"},
        # Instructeur
        {"id": "instructeur_id", "type": "Text"},
        {"id": "instructeur_email", "type": "Text"},
    ]


def create_avis_columns():
    return [
        {"id": "dossier_number", "type": "Int"},
        {"id": "avis_id", "type": "Text"},
        {"id": "instructeur_email", "type": "Text"},
        {"id": "expert_email", "type": "Text"},
        {"id": "date_question", "type": "Text"},
        {"id": "date_reponse", "type": "Text"},
        {"id": "question", "type": "Text"},
        {"id": "reponse", "type": "Text"},
        {"id": "question_oui_non", "type": "Text"},
        {"id": "reponse_oui_non", "type": "Text"},
        {"id": "pieces_jointes", "type": "Text"},
    ]


# ========================================
# FONCTIONS EXISTANTES - CORRIGÉES
# ========================================


def create_columns_from_schema(demarche_schema, demarche_number=None):
    """
    Crée les définitions de colonnes à partir du schéma de la démarche,
    en filtrant les champs sans données (HeaderSection, Explication)

     CORRIGÉ :
    - Les PieceJustificativeChamp sont traités AVANT le filtrage
    - Gestion des doublons de noms de colonnes avec suffixes numériques
    - Tables séparées par bloc répétable
    - FORMAT FIELDS pour les colonnes dynamiques

    FONCTION EXISTANTE - GARDÉE POUR COMPATIBILITÉ

    Args:
        demarche_schema: Schéma nettoyé de la démarche (champs sans données retirés)

    Returns:
        tuple: (dict définitions des colonnes, set IDs sans données)
    """

    #  NOUVEAU : Logging optionnel
    if demarche_number:
        log(f"Création des colonnes pour la démarche {demarche_number}")

    #  RÉCUPÉRER LES IDs DEPUIS LES MÉTADONNÉES SI DISPONIBLES
    if (
        "metadata" in demarche_schema
        and "no_data_ids" in demarche_schema["metadata"]
    ):
        problematic_ids = demarche_schema["metadata"]["no_data_ids"]
        log(
            f"Identificateurs de {len(problematic_ids)} descripteurs sans données (depuis métadonnées)"
        )
    else:
        # Fallback : essayer de les extraire du schéma (déjà nettoyé = 0)
        problematic_ids = get_no_data_descriptor_ids(demarche_schema)
        log(
            f"Identificateurs de {len(problematic_ids)} descripteurs sans données à filtrer"
        )

    # Colonnes fixes pour la table des dossiers
    dossier_columns = [
        {"id": "dossier_id", "type": "Text"},
        {"id": "dossier_number", "type": "Int"},
        {"id": "state", "type": "Text"},
        # Dates du cycle de vie, dans l'ordre des statuts
        {"id": "date_depot", "type": "DateTime"},
        {"id": "date_passage_en_construction", "type": "DateTime"},
        {"id": "date_passage_en_instruction", "type": "DateTime"},
        {"id": "date_traitement", "type": "DateTime"},
        {"id": "date_expiration", "type": "DateTime"},
        {"id": "date_suppression_par_usager", "type": "DateTime"},
        _labeled_column(DELETED_COLUMN_ID, "Bool", "Dossiers supprimés DN"),
        _labeled_column(DELETION_STATE_COLUMN_ID, "Text", "État de suppression"),
        _labeled_column(DELETION_DATE_COLUMN_ID, "DateTime", "Date de suppression"),
        _labeled_column(DELETION_REASON_COLUMN_ID, "Text", "Raison de suppression"),
        {"id": "date_derniere_modification", "type": "DateTime"},
        {"id": "date_derniere_correction_en_attente", "type": "DateTime"},
        {"id": "date_derniere_modification_champs", "type": "DateTime"},
        {"id": "date_derniere_modification_annotations", "type": "DateTime"},
        {"id": "motivation", "type": "Text"},
        {"id": "label_names", "type": "Text"},
        {"id": "labels_json", "type": "Text"},
        {"id": "suivi_par", "type": "Text"},
        {"id": "date_accuse_lecture", "type": "DateTime"},
        {"id": "correction_instructeur", "type": "Text"},
    ]

    # Colonnes de base pour la table des champs
    champ_columns = [
        {"id": "dossier_number", "type": "Int"},
        {"id": "champ_id", "type": "Text"},
    ]

    # Colonnes de base pour la table des annotations
    annotation_columns = [
        {"id": "dossier_number", "type": "Int"},
    ]

    # Variables pour suivre la présence de blocs répétables et champs carto
    has_repetable_blocks = False
    repetable_blocks = {}
    has_carto_fields = False
    descriptor_to_column_id = {}  # {descriptor_id: colonne_id_suffixée stable}
    pj_ocr_columns = demarche_schema.get("pj_ocr_columns") or {}

    # Traiter les descripteurs de champs
    if demarche_schema.get("activeRevision") and demarche_schema["activeRevision"].get(
        "champDescriptors"
    ):
        for descriptor in demarche_schema["activeRevision"]["champDescriptors"]:
            champ_type = descriptor.get("type")
            champ_label = descriptor.get("label")

            # CORRECTION MAJEURE : Traiter les PieceJustificativeChamp AVANT le filtrage
            if descriptor.get("__typename") == "PieceJustificativeChampDescriptor":
                normalized_label = normalize_column_name(champ_label)

                for column_id, column_type, label in _pj_ocr_columns(
                    descriptor, pj_ocr_columns
                ):
                    if not any(col["id"] == column_id for col in champ_columns):
                        champ_columns.append(
                            {
                                "id": column_id,
                                "fields": {"type": column_type, "label": label},
                            }
                        )

                # Ajouter aussi la colonne principale pour le nom du fichier
                #  GESTION DES DOUBLONS
                base_label = normalized_label
                counter = 1
                while any(col["id"] == normalized_label for col in champ_columns):
                    normalized_label = f"{base_label}_{counter}"
                    counter += 1

                champ_columns.append(
                    {
                        "id": normalized_label,
                        "fields": {"type": "Text", "label": champ_label},
                    }
                )

            # Maintenant filtrer les types problématiques
            if (
                descriptor["__typename"]
                in ["HeaderSectionChampDescriptor", "ExplicationChampDescriptor"]
                or descriptor.get("type") in ["header_section", "explication"]
                or descriptor.get("id") in problematic_ids
            ):
                continue

            # Traitement spécial pour les blocs répétables
            if (
                descriptor.get("__typename") == "RepetitionChampDescriptor"
                and "champDescriptors" in descriptor
            ):
                has_repetable_blocks = True

                #  NOUVEAU : Créer une entrée par bloc
                block_label = descriptor.get("label")
                normalized_block_label = normalize_column_name(block_label)

                block = _repetable_block(block_label, descriptor, pj_ocr_columns)
                repetable_blocks[normalized_block_label] = block
                has_carto_fields = has_carto_fields or block["has_carto_fields"]

            # Détecter les champs cartographiques au niveau principal
            elif champ_type == "carte":
                has_carto_fields = True

            # Ajouter le champ normalisé à la table des champs
            # MAIS PAS pour les PieceJustificativeChamp car déjà traités ci-dessus
            # NI pour les RepetitionChamp (données stockées dans leur table dédiée)
            if descriptor.get("__typename") not in [
                "PieceJustificativeChampDescriptor",
                "RepetitionChampDescriptor",
            ]:
                normalized_label = normalize_column_name(champ_label)
                column_type = _grist_column_type(champ_type)

                #  GESTION DES DOUBLONS
                base_label = normalized_label
                counter = 1
                while any(col["id"] == normalized_label for col in champ_columns):
                    normalized_label = f"{base_label}_{counter}"
                    counter += 1

                descriptor_to_column_id[descriptor.get("id")] = normalized_label
                champ_columns.append(
                    {
                        "id": normalized_label,
                        "fields": {"type": column_type, "label": champ_label},
                    }
                )

            # Sous-colonnes des champs territoriaux (commune, pays…)
            for suffix in TERRITORY_SUFFIXES.get(descriptor.get("__typename"), ()):
                champ_columns.append(
                    {
                        "id": _free_column_id(
                            f"{normalize_column_name(champ_label)}_{suffix}",
                            champ_columns,
                        ),
                        "fields": {"type": "Text", "label": f"{champ_label} - {suffix}"},
                    }
                )

    # Traiter les descripteurs d'annotations
    if demarche_schema.get("activeRevision") and demarche_schema["activeRevision"].get(
        "annotationDescriptors"
    ):
        for descriptor in demarche_schema["activeRevision"]["annotationDescriptors"]:
            # Ignorer les types problématiques
            if (
                descriptor["__typename"]
                in ["HeaderSectionChampDescriptor", "ExplicationChampDescriptor"]
                or descriptor.get("type") in ["header_section", "explication"]
                or descriptor.get("id") in problematic_ids
            ):
                continue

            champ_type = descriptor.get("type")
            champ_label = descriptor.get("label")

            if (
                descriptor.get("__typename") == "RepetitionChampDescriptor"
                and "champDescriptors" in descriptor
            ):
                has_repetable_blocks = True

                # Préfixe pour les blocs d'annotations
                block_label = f"annotation_{descriptor.get('label')}"
                normalized_block_label = normalize_column_name(block_label)

                block = _repetable_block(block_label, descriptor, pj_ocr_columns)
                repetable_blocks[normalized_block_label] = block
                has_carto_fields = has_carto_fields or block["has_carto_fields"]
                continue  # Passer au descripteur suivant

            # Pour les annotations simples (non répétables)
            # Pour les annotations, enlever le préfixe "annotation_" pour le nom de colonne
            if champ_label.startswith("annotation_"):
                annotation_label = normalize_column_name(
                    champ_label[11:]
                )  # enlever "annotation_"
                display_label = champ_label[11:]  # Label sans préfixe pour affichage
            else:
                annotation_label = normalize_column_name(champ_label)
                display_label = champ_label

            column_type = _grist_column_type(champ_type)

            #  GESTION DES DOUBLONS pour annotations
            base_label = annotation_label
            counter = 1
            while any(col["id"] == annotation_label for col in annotation_columns):
                annotation_label = f"{base_label}_{counter}"
                counter += 1

            descriptor_to_column_id[descriptor.get("id")] = annotation_label
            annotation_columns.append(
                {
                    "id": annotation_label,
                    "fields": {"type": column_type, "label": display_label},
                }
            )

    # Préparer le résultat
    result = {
        "dossier": dossier_columns,
        "champs": champ_columns,
        "annotations": annotation_columns,
        "has_repetable_blocks": has_repetable_blocks,
        "has_carto_fields": has_carto_fields,
        "descriptor_to_column_id": descriptor_to_column_id,
    }

    if has_repetable_blocks:
        result["repetable_blocks"] = (
            repetable_blocks  # NOUVEAU : dict au lieu d'une liste
        )

    return result, problematic_ids


def ensure_sync_table_structure(
    client: GristClient, demarche_number: int | str, column_types: dict[str, Any]
) -> dict[str, Any]:
    """
    Tables dans lesquelles écrit la synchronisation d'une démarche : chacune
    est créée si elle manque, sinon complétée des colonnes ajoutées au
    schéma, sans toucher aux données. Renvoie l'id de chaque table.

    La table des annotations n'est créée que si la démarche en a, la table
    des avis seulement au premier avis rencontré.
    """
    log(
        f"Mise à jour des tables Grist pour la démarche {demarche_number} d'après le schéma..."
    )
    existing_ids = _get_existing_table_ids(client)
    prefix = f"Demarche_{demarche_number}"

    result: dict[str, Any] = {
        "dossiers": _ensure_table_structure(
            client,
            existing_ids,
            f"{prefix}_dossiers",
            column_types["dossier"],
            demarche_number=demarche_number,
        ),
        "champs": _ensure_table_structure(
            client,
            existing_ids,
            f"{prefix}_champs",
            column_types["champs"],
            demarche_number=demarche_number,
            creation_columns=CHAMPS_CREATION_COLUMNS,
        ),
    }

    annotations_table_id = f"{prefix}_annotations"
    # dossier_number est toujours présente : au-delà, la démarche a des annotations
    if (
        annotations_table_id.lower() in existing_ids
        or len(column_types["annotations"]) > 1
    ):
        result["annotations"] = _ensure_table_structure(
            client,
            existing_ids,
            annotations_table_id,
            column_types["annotations"],
            demarche_number=demarche_number,
            creation_columns=ANNOTATIONS_CREATION_COLUMNS,
        )
    else:
        log(f"Aucune annotation - table {annotations_table_id} non créée")

    if column_types.get("has_repetable_blocks", False):
        result["repetable_blocks"] = {
            block_key: _ensure_table_structure(
                client,
                existing_ids,
                f"{prefix}_repetable_{block_key}",
                block_info["columns"],
                demarche_number=demarche_number,
            )
            for block_key, block_info in column_types.get(
                "repetable_blocks", {}
            ).items()
        }

    demandeurs_columns, demandeur_type = create_demandeurs_columns(demarche_number)
    log(f"Type de demandeur: {demandeur_type} - {len(demandeurs_columns)} colonnes")
    result["demandeurs"] = _ensure_table_structure(
        client,
        existing_ids,
        f"{prefix}_demandeurs",
        demandeurs_columns,
        demarche_number=demarche_number,
    )
    result["demandeur_type"] = demandeur_type

    result["instructeurs"] = _ensure_table_structure(
        client,
        existing_ids,
        f"{prefix}_instructeurs",
        create_instructeurs_columns(),
        demarche_number=demarche_number,
    )

    avis_table_id = existing_ids.get(_get_avis_table_id(demarche_number).lower())
    if avis_table_id:
        _add_missing_columns(client, avis_table_id, create_avis_columns())
    else:
        log("Table avis non créée (sera créée au premier avis détecté)")
    result["avis"] = avis_table_id

    log("Mise à jour des tables terminée avec succès")

    return result


def create_avis_table(client: GristClient, demarche_number: int | str) -> str:
    """Crée la table des avis de la démarche, au premier avis rencontré."""
    result = client.create_demarche_table(
        demarche_number, _get_avis_table_id(demarche_number), create_avis_columns()
    )

    return result["tables"][0]["id"]


def upsert_avis_records(
    client: GristClient, table_id: str, all_avis_records: list[dict[str, Any]]
) -> tuple[int, int]:
    """
    Insère ou met à jour des avis dans une table Grist, par upsert sur avis_id.

    Args:
        client: Instance de GristClient
        table_id: ID de la table Grist des avis
        all_avis_records: Liste des dicts d'avis à écrire

    Returns:
        tuple[int, int]: (nb créés, nb mis à jour)
    """
    log(f"  Upsert de {len(all_avis_records)} avis...")

    # Récupérer existants pour upsert par avis_id
    existing_avis = {}
    response = client.get_records(table_id)
    if response.status_code != 200:
        raise GristReadError(table_id, response)
    for record in response.json().get("records", []):
        avis_id = record.get("fields", {}).get("avis_id")
        if avis_id:
            existing_avis[avis_id] = record.get("id")

    to_create = []
    to_update = []
    for avis in all_avis_records:
        avis_id = avis.get("avis_id")
        if avis_id in existing_avis:
            to_update.append({"id": existing_avis[avis_id], "fields": avis})
        else:
            to_create.append(avis)

    if to_create:
        response = client.post_records(table_id, [{"fields": r} for r in to_create])
        if response.status_code not in (200, 201):
            raise GristWriteError(table_id, response)
        log(f"   {len(to_create)} avis créé(s)")
    if to_update:
        response = client.patch_records(table_id, to_update)
        if response.status_code not in (200, 201):
            raise GristWriteError(table_id, response)
        log(f"   {len(to_update)} avis mis à jour")

    return len(to_create), len(to_update)


# --- Helpers privés (module) ---


def _grist_column_type(champ_type: str | None) -> str:
    """Type de colonne Grist d'un type de champ DN, texte par défaut."""
    return CHAMP_GRIST_TYPES.get(champ_type, "Text")


def _free_column_id(column_id: str, columns: list[dict[str, Any]]) -> str:
    """`column_id`, suffixé par `_1`, `_2`… s'il est déjà pris dans `columns`."""
    taken_ids = {col["id"] for col in columns}
    free_id = column_id
    counter = 1
    while free_id in taken_ids:
        free_id = f"{column_id}_{counter}"
        counter += 1
    return free_id


def _repetable_block(
    block_label: str,
    descriptor: dict[str, Any],
    pj_ocr_columns: dict[str, list[tuple[str, str]]],
) -> dict[str, Any]:
    """
    Table d'un bloc répétable : ses colonnes, et celles de chaque champ.

    `descriptor_columns` donne, par id de descripteur, la colonne de la valeur
    (clé None) et des sous-colonnes (clé : sous-libellé, ou id de colonne pour
    l'OCR des pièces justificatives).
    """
    columns = [dict(column) for column in REPETABLE_BASE_COLUMNS]
    descriptor_columns: dict[str, dict[str | None, str]] = {}
    inner_descriptors = descriptor["champDescriptors"]

    for inner in inner_descriptors:
        column_id = _free_column_id(normalize_column_name(inner.get("label")), columns)
        columns.append({"id": column_id, "type": _grist_column_type(inner.get("type"))})
        champ_columns = descriptor_columns.setdefault(inner.get("id"), {})
        champ_columns[None] = column_id

        if inner.get("__typename") == "PieceJustificativeChampDescriptor":
            for ocr_id, ocr_type, _ in _pj_ocr_columns(inner, pj_ocr_columns):
                champ_columns[ocr_id] = ocr_id
                if not any(col["id"] == ocr_id for col in columns):
                    columns.append({"id": ocr_id, "type": ocr_type})

    has_carto_fields = any(inner.get("type") == "carte" for inner in inner_descriptors)
    if has_carto_fields:
        for geo_column in REPETABLE_GEO_COLUMNS:
            if not any(col["id"] == geo_column["id"] for col in columns):
                columns.append(dict(geo_column))

    # Ajoutées en dernier : les colonnes des tables existantes gardent leur id
    for inner in inner_descriptors:
        label = inner.get("label")
        for suffix in TERRITORY_SUFFIXES.get(inner.get("__typename"), ()):
            column_id = _free_column_id(
                f"{normalize_column_name(label)}_{suffix}", columns
            )
            columns.append(_labeled_column(column_id, "Text", f"{label} - {suffix}"))
            descriptor_columns[inner.get("id")][suffix] = column_id

    return {
        "original_label": block_label,
        "columns": columns,
        "descriptor_columns": descriptor_columns,
        "has_carto_fields": has_carto_fields,
    }


def _pj_ocr_columns(
    descriptor: dict[str, Any], pj_ocr_columns: dict[str, list[tuple[str, str]]]
) -> list[tuple[str, str, str]]:
    """
    Sous-colonnes OCR d'une pièce justificative : (id de colonne, type Grist,
    libellé affiché).

    Les libellés et types viennent des sous-colonnes OCR lues sur les
    dossiers. L'id est le nom normalisé de "<libellé du champ>
    <sous-libellé>". Les types que l'extraction ne sait pas lire sont
    ignorés.
    """
    champ_label = descriptor.get("label") or ""
    dn_columns = pj_ocr_columns.get(descriptor.get("id"))
    if dn_columns is None:
        label = champ_label.lower()
        is_rib = "rib" in label or "iban" in label
        sub_labels = PJ_OCR_RIB_FALLBACK if is_rib else []
    else:
        sub_labels = [
            (pj_ocr_sub_label(dn_label), dn_type) for dn_label, dn_type in dn_columns
        ]

    return [
        (
            normalize_column_name(f"{champ_label} {sub_label}"),
            PJ_OCR_GRIST_TYPES[dn_type],
            f"{champ_label} – {sub_label}",
        )
        for sub_label, dn_type in sub_labels
        if dn_type in PJ_OCR_GRIST_TYPES
    ]


def _get_existing_table_ids(client: GristClient) -> dict[str, str]:
    """Ids des tables du document, indexés en minuscules : Grist ne distingue
    pas deux tables par la casse."""
    return {
        table["id"].lower(): table["id"]
        for table in client.list_tables().get("tables", [])
    }


def _get_avis_table_id(demarche_number: int | str) -> str:
    return f"Demarche_{demarche_number}_avis"


def _ensure_table_structure(
    client: GristClient,
    existing_ids: dict[str, str],
    table_id: str,
    columns: list[dict[str, Any]],
    demarche_number: int | str | None = None,
    creation_columns: list[dict[str, Any]] | None = None,
) -> str:
    """
    Table créée si elle manque, sinon complétée des colonnes manquantes ;
    renvoie son id réel.

    `creation_columns` remplace `columns` à la création, qui sont ajoutées
    ensuite. Avec `demarche_number`, la table est rangée sous la page de la
    démarche.
    """
    existing_id = existing_ids.get(table_id.lower())
    if existing_id:
        log(f"Table existante trouvée: {existing_id}")
        _add_missing_columns(client, existing_id, columns)
        return existing_id

    initial_columns = creation_columns if creation_columns is not None else columns
    if demarche_number is None:
        created = client.create_table(table_id, initial_columns)
    else:
        created = client.create_demarche_table(
            demarche_number, table_id, initial_columns
        )
    created_id = created["tables"][0]["id"]

    if creation_columns is not None:
        _add_missing_columns(client, created_id, columns)

    return created_id


def _add_missing_columns(
    client: GristClient, table_id: str, columns: list[dict[str, Any]]
) -> None:
    """Ajoute à la table les colonnes de `columns` qu'elle n'a pas encore."""
    existing_columns = client.get_columns(table_id)
    if not existing_columns:
        log_error(
            f"Erreur lors de la récupération des colonnes pour la table {table_id}"
        )
        return

    missing_columns = [col for col in columns if col["id"] not in existing_columns]
    if not missing_columns:
        return

    log(f"Ajout de {len(missing_columns)} colonnes manquantes à la table {table_id}")
    add_response = client.add_columns(table_id, missing_columns)
    if add_response.status_code != 200:
        # Sans la colonne, ses valeurs seraient écartées de l'écriture
        raise GristWriteError(table_id, add_response)
    log("Colonnes ajoutées avec succès")


def _labeled_column(column_id: str, column_type: str, label: str) -> dict[str, Any]:
    """
    Colonne fixe avec un libellé. Grist lit le type et le libellé dans
    `fields` ; le `type` de premier niveau sert à l'écriture des dossiers.
    """
    return {
        "id": column_id,
        "type": column_type,
        "fields": {"type": column_type, "label": label},
    }
