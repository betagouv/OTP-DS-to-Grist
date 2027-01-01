"""Test d'intégration de la pipeline de sync complète (périmètre Grist).

Ces tests exécutent réellement `process_demarche_for_grist_optimized` et
**n'affirment que l'état final du document Grist** : quel que soit le découpage
technique retenu (pagination, lots, requêtes), les mêmes dossiers doivent se
retrouver dans le document, avec les mêmes champs.

Le transport HTTP Grist est intercepté au seam `GristClient._get_session` et servi
par `FakeGristServer`, un serveur factice **persistant** : les écritures sont
conservées, l'état final est donc observable.

La couche DN est branchée sur `FakeDemarchesServer`, un faux serveur GraphQL DN
avec pagination par curseurs, via le seam `dn.client.get_session_with_retries` :
la vraie pagination DS est donc traversée. Ce faux serveur sert un dossier
"résumé" ou "détaillé" selon la query reçue, si bien qu'une requête qui
abandonnerait les détails se verrait dans l'état final Grist.

Sont mockés, pour isoler le périmètre : `get_clean_demarche_schema` (schéma DS),
`sync_instructeurs`, `check_deleted_dossiers`,
`get_demandeur_type` et `hide_columns_with_id` (dernière tâche de niveau
démarche, dont on vérifie seulement qu'elle est exécutée).

Aucun service externe (DN, Grist, DB) n'est requis.
"""

import json
import os
import re
from contextlib import ExitStack, contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.parse import urlparse

import pytest
import requests

import dn.client as dn_client_module
import sync.pipeline as pipeline
from grist import tables
from grist.client import GristClient
from grist.exceptions import GristReadError
from grist.columns import VIEW_FIELDS_TABLE, hide_columns_with_id
from grist.pages import (
    COLUMNS_TABLE,
    HTML_WIDGET_ID,
    PAGES_TABLE,
    PARENT_HTML_COLUMN,
    SECTIONS_TABLE,
    TABLES_TABLE,
    VIEWS_TABLE,
)
from sync.filters import build_filters_cache_key
from sync.incremental import SinceDates, dates_to_env
from utils.log import SYNC_ERRORS_PREFIX

BASE_URL = "https://grist.test"
DOC_ID = "doc123"
DEMARCHE_NUMBER = 12345
DOSSIERS_TABLE = "Demarche_12345_dossiers"
CHAMPS_TABLE = "Demarche_12345_champs"
ANNOTATIONS_TABLE = "Demarche_12345_annotations"
AVIS_TABLE = "Demarche_12345_avis"
SYNC_METADATA_TABLE = "Sync_metadata"  # table abandonnée (ticket 621)

# `.env` est chargé au import de `dn.client` : les variables de filtre sont
# neutralisées par défaut pour que le `.env` du poste n'altère pas les tests.
# `run_pipeline(filters=...)` permet de surcharger une partie de ces filtres.
EMPTY_FILTERS = {
    "DATE_DEPOT_DEBUT": "",
    "DATE_DEPOT_FIN": "",
    "STATUTS_DOSSIERS": "",
    "GROUPES_INSTRUCTEURS": "",
}


def build_response(payload, status=200):
    """Fabrique une vraie `requests.Response` avec le payload JSON voulu."""
    resp = requests.Response()
    resp.status_code = status
    resp._content = json.dumps(payload).encode("utf-8")
    resp.headers["Content-Type"] = "application/json"
    return resp


GRIST_MAX_BODY_BYTES = 1024 * 1024
"""Taille maximale d'un corps de requête acceptée par l'API Grist."""


def _payload_too_large(payload) -> bool:
    return len(json.dumps(payload).encode("utf-8")) > GRIST_MAX_BODY_BYTES


def _route_label(parts) -> str:
    """Route normalisée d'une requête, pour compter les appels dans les assertions.

    `/docs/{id}/sql` et `/docs/{id}/apply` sont ramenées à leur dernier segment,
    les routes de table conservant le nom de la table.
    """
    if parts[2:3] == ["tables"]:
        return "/".join(parts[2:])
    return parts[2] if len(parts) > 2 else "/".join(parts)


class FakeGristServer:
    """Mini serveur Grist en mémoire : tables, colonnes et **enregistrements**.

    Les POST/PATCH records sont conservés : `rows()` et `column()` exposent
    l'état final du document, ce qui permet d'affirmer qu'un dossier a bien
    été écrit (ou mis à jour) plutôt que de supposer que le code le fait.

    `initial_records` permet de pré-remplir une table (ex: un dossier déjà
    synchronisé).
    Format : {table_id: [{champ: valeur, ...}, ...]}

    `failing_reads` liste les tables dont la lecture des enregistrements échoue,
    comme un document saturé (400 [Sandbox] MemoryError) ; les écritures, elles,
    passent.

    `failing_writes` liste les tables dont l'écriture d'enregistrements (POST et
    PATCH) échoue en 500 ; modifiable entre deux runs pour simuler un retour à
    la normale.

    `refused_dossiers` liste, par table, les numéros de dossier que Grist
    refuse (400) : une écriture qui en contient un échoue, les autres passent,
    ce qui permet d'observer le repli ligne par ligne d'une mise à jour.

    `untied` garde, par table, les colonnes déliées de leur libellé
    (`PATCH /columns` avec `untieColIdFromLabel`) ; `created_tables`, les
    tables créées par `POST /tables`, dans l'ordre.

    Comme Grist, chaque table créée reçoit une vue et une page, ajoutée en bas
    à la racine, dans les méta-tables `_grist_Views`, `_grist_Pages` et
    `_grist_Tables`. `with_demarche_tables=False` part d'un document sans
    table de la démarche (première synchro) ; sinon ses tables dossiers et
    champs existent déjà, sans page (démarche synchronisée avant
    l'arborescence).
    """

    def __init__(
        self,
        initial_records=None,
        failing_reads=(),
        failing_writes=(),
        refused_dossiers=None,
        with_demarche_tables=True,
    ):
        self.tables = {}
        self.store = {}
        self._next_id = {}
        self.calls = []
        self.failing_reads = set(failing_reads)
        self.failing_writes = set(failing_writes)
        self.refused_dossiers = {
            table_id: {str(number) for number in numbers}
            for table_id, numbers in (refused_dossiers or {}).items()
        }
        self.untied = {}
        self.created_tables = []
        if with_demarche_tables:
            self._add_initial_tables()
        for table_id, records in (initial_records or {}).items():
            for fields in records:
                self._insert(table_id, fields)

    def _add_initial_tables(self):
        self.tables[DOSSIERS_TABLE] = {
            "id": "Id",
            "manualSort": "ManualSortPos",
            "dossier_id": "Text",
            "dossier_number": "Int",
            "state": "Text",
        }
        self.tables[CHAMPS_TABLE] = {
            "id": "Id",
            "dossier_number": "Int",
            "champ_id": "Text",
        }

    def _insert(self, table_id, fields):
        next_id = self._next_id.get(table_id, 0) + 1
        self._next_id[table_id] = next_id
        self.store.setdefault(table_id, {})[next_id] = dict(fields)
        return next_id

    def rows(self, table_id):
        """État final d'une table : champs des enregistrements, par ordre d'id."""
        return [dict(fields) for fields in self.store.get(table_id, {}).values()]

    def column(self, table_id, column_id):
        """Valeurs d'une colonne pour tous les enregistrements de la table."""
        return [
            fields[column_id] for fields in self.rows(table_id) if column_id in fields
        ]

    def seed_view_field(self, field_id, col_id, table_id, section_id=1):
        """Enregistre un champ comme visible dans une section de vue."""
        self.store.setdefault(VIEW_FIELDS_TABLE, {})[field_id] = {
            "sectionId": section_id,
            "fieldId": field_id,
            "colId": col_id,
            "tableId": table_id,
        }

    def view_fields(self):
        """Colonnes encore visibles dans les sections de vue, par ordre d'id."""
        return [
            fields["colId"]
            for _, fields in sorted(self.store.get(VIEW_FIELDS_TABLE, {}).items())
        ]

    def page_tree(self):
        """Arbre des pages : (nom de la vue, indentation, pliée), par pagePos."""
        views = self.store.get(VIEWS_TABLE, {})
        pages = sorted(
            self.store.get(PAGES_TABLE, {}).values(), key=lambda p: p["pagePos"]
        )
        return [
            (
                views[page["viewRef"]]["name"],
                page["indentation"],
                json.loads(page.get("options") or "{}").get("collapsed", False),
            )
            for page in pages
        ]

    def _add_table_meta(self, table_id, col_ids):
        """Vue, page en bas à la racine, lien table → vue, section de la page
        et colonnes, comme `AddTable`."""
        view_id = self._insert(VIEWS_TABLE, {"name": table_id})
        self._insert(
            PAGES_TABLE,
            {"viewRef": view_id, "indentation": 0, "pagePos": self._next_page_pos()},
        )
        table_ref = self._insert(
            TABLES_TABLE, {"tableId": table_id, "primaryViewId": view_id}
        )
        self._insert(
            SECTIONS_TABLE,
            {"parentId": view_id, "tableRef": table_ref, "parentKey": "record"},
        )
        for col_id in col_ids:
            self._insert(COLUMNS_TABLE, {"parentId": table_ref, "colId": col_id})

    def remove_table(self, table_id):
        """Supprime une table comme l'interface Grist : ses données, sa vue, sa
        page, sa section et ses colonnes."""
        tables = self.store[TABLES_TABLE]
        table_ref, table = next(
            (ref, t) for ref, t in tables.items() if t["tableId"] == table_id
        )
        view_id = table["primaryViewId"]
        del tables[table_ref]
        del self.store[VIEWS_TABLE][view_id]
        for meta_table, matches in (
            (PAGES_TABLE, lambda r: r["viewRef"] == view_id),
            (SECTIONS_TABLE, lambda r: r["tableRef"] == table_ref),
            (COLUMNS_TABLE, lambda r: r["parentId"] == table_ref),
        ):
            records = self.store.get(meta_table, {})
            for ref in [ref for ref, r in records.items() if matches(r)]:
                del records[ref]
        self.tables.pop(table_id)
        self.store.pop(table_id, None)

    def page_section(self, table_id):
        """Section affichée par la page de la table."""
        tables = self.store.get(TABLES_TABLE, {})
        table_ref, table = next(
            (ref, t) for ref, t in tables.items() if t["tableId"] == table_id
        )
        return next(
            section
            for section in self.store.get(SECTIONS_TABLE, {}).values()
            if section["parentId"] == table["primaryViewId"]
            and section["tableRef"] == table_ref
        )

    def column_ref(self, table_id, col_id):
        """Identifiant interne (`colRef`) d'une colonne."""
        tables = self.store.get(TABLES_TABLE, {})
        table_ref = next(ref for ref, t in tables.items() if t["tableId"] == table_id)
        return next(
            ref
            for ref, column in self.store.get(COLUMNS_TABLE, {}).items()
            if column["parentId"] == table_ref and column["colId"] == col_id
        )

    def _next_page_pos(self):
        positions = [p["pagePos"] for p in self.store.get(PAGES_TABLE, {}).values()]
        return max(positions, default=0) + 1

    def call_count(self, method, route):
        """Nombre d'appels `(méthode, route)` reçus, route normalisée."""
        return self.calls.count((method, route))

    def handle(self, method, url, payload=None):
        method = method.upper()
        parts = [p for p in urlparse(url).path.split("/") if p]
        self.calls.append((method, _route_label(parts)))
        return self._route(method, parts, payload)

    def _route(self, method, parts, payload):
        if parts[:2] != ["docs", DOC_ID]:
            raise AssertionError(f"Requête non prévue : {method} {parts}")

        if method == "GET" and parts == ["docs", DOC_ID]:
            return build_response({"name": "Doc de test", "id": DOC_ID})

        # `/sql` et `/apply` ne sont pas des routes de table : les actions
        # utilisateur (`BulkRemoveRecord`) passent par `/apply`.
        if method == "GET" and parts == ["docs", DOC_ID, "sql"]:
            return self._sql()

        if method == "POST" and parts == ["docs", DOC_ID, "apply"]:
            return self._apply(payload)

        if parts[:3] != ["docs", DOC_ID, "tables"]:
            raise AssertionError(f"Requête non prévue : {method} {parts}")

        if len(parts) == 3:
            if method == "GET":
                return build_response({"tables": [{"id": tid} for tid in self.tables]})
            if method == "POST":
                # Comme Grist : une table sans colonne est refusée à la validation
                if any(not table["columns"] for table in payload["tables"]):
                    return build_response(
                        {"error": "Invalid payload: columns[0] is not an object"},
                        status=400,
                    )
                for table in payload["tables"]:
                    self.tables[table["id"]] = {
                        col["id"]: col.get("type", "Text")
                        for col in table["columns"]
                    }
                    self._add_table_meta(
                        table["id"], [col["id"] for col in table["columns"]]
                    )
                    self.created_tables.append(table["id"])
                return build_response(
                    {"tables": [{"id": t["id"]} for t in payload["tables"]]}
                )
            raise AssertionError(f"Requête non prévue : {method} {parts}")

        table_id = parts[3]

        if method == "GET" and parts[4] == "columns":
            return build_response(
                {
                    "columns": [
                        {"id": cid, "type": ctype}
                        for cid, ctype in self.tables.get(table_id, {}).items()
                    ]
                }
            )

        if method == "POST" and parts[4:] == ["records", "delete"]:
            # Cette route n'est exposée par aucune surface d'API d'un document :
            # c'est `/apply` qui porte les actions utilisateur. Le 404 est le
            # comportement réel qui a fait passer le masquage par `/apply`.
            return build_response(
                {"error": f"not found: {'/'.join(parts[2:])}"}, status=404
            )

        if method == "GET" and parts[4:] == ["records"]:
            if table_id in self.failing_reads:
                return build_response(
                    {"error": "[Sandbox] MemoryError"}, status=400
                )
            return build_response(
                {
                    "records": [
                        {"id": record_id, "fields": dict(fields)}
                        for record_id, fields in sorted(
                            self.store.get(table_id, {}).items()
                        )
                    ]
                }
            )

        if method in ("POST", "PATCH") and parts[4:] == ["records"]:
            if table_id in self.failing_writes:
                return build_response({"error": "Erreur interne"}, status=500)
            refused = self.refused_dossiers.get(table_id, set())
            if any(
                str(record["fields"].get("dossier_number")) in refused
                for record in payload["records"]
            ):
                return build_response({"error": "Valeur refusée"}, status=400)
            # L'API Grist refuse au-delà de 1 Mio. Les corps ne sont pas
            # journalisés : seule la taille compte.
            if _payload_too_large(payload):
                return build_response({"error": "Request body too large"}, status=413)

        if method == "POST" and parts[4:] == ["records"]:
            return build_response(
                {
                    "records": [
                        {"id": self._insert(table_id, record["fields"])}
                        for record in payload["records"]
                    ]
                }
            )

        if method == "PATCH" and parts[4:] == ["records"]:
            for record in payload["records"]:
                stored = self.store.get(table_id, {}).get(record["id"])
                if stored is not None:
                    stored.update(record["fields"])
            return build_response(
                {"records": [{"id": record["id"]} for record in payload["records"]]}
            )

        if method == "POST" and len(parts) == 4:
            for table in payload["tables"]:
                self.tables[table["id"]] = {
                    col["id"]: col.get("type", "Text") for col in table["columns"]
                }
            return build_response({"tables": [{"id": t["id"]} for t in payload["tables"]]})

        if method == "POST" and parts[4] == "columns":
            for col in payload["columns"]:
                self.tables.setdefault(table_id, {})[col["id"]] = col.get("type", "Text")
            return build_response(
                {"columns": [{"id": col["id"]} for col in payload["columns"]]}
            )

        if method == "PATCH" and parts[4] == "columns":
            for col in payload["columns"]:
                if col["fields"].get("untieColIdFromLabel"):
                    self.untied.setdefault(table_id, set()).add(col["id"])
            return build_response({})

        raise AssertionError(f"Requête non prévue : {method} {parts}")

    def _sql(self):
        """`GET /sql` : l'état des champs de vue, en lecture seule.

        La requête SQL n'est pas interprétée — le filtre et la jointure sont
        vérifiés par les tests unitaires de `grist.columns` ; seule la route et
        son effet de bord (aucun) sont observés ici.
        """
        return build_response(
            {
                "records": [
                    {"id": field_id, "fields": dict(fields)}
                    for field_id, fields in sorted(
                        self.store.get(VIEW_FIELDS_TABLE, {}).items()
                    )
                ]
            }
        )

    def _apply(self, payload):
        """`POST /apply` : actions utilisateur sur les enregistrements.

        `pagePos` à None place la page en bas, comme Grist.
        """
        for action in payload or []:
            name, table_id, *args = action
            records = self.store.setdefault(table_id, {})
            if name == "BulkRemoveRecord":
                for record_id in args[0]:
                    records.pop(record_id, None)
            elif name == "RemoveRecord":
                records.pop(args[0], None)
            elif name == "AddRecord":
                fields = dict(args[1])
                if table_id == PAGES_TABLE and fields.get("pagePos") is None:
                    fields["pagePos"] = self._next_page_pos()
                self._insert(table_id, fields)
            elif name == "UpdateRecord":
                records[args[0]].update(args[1])
            elif name == "BulkUpdateRecord":
                record_ids, columns = args
                for index, record_id in enumerate(record_ids):
                    records[record_id].update(
                        {col: values[index] for col, values in columns.items()}
                    )
            else:
                raise AssertionError(f"Action non servie : {name}")
        return build_response({})


def make_schema():
    """Schéma DS minimal (2 champs textes : 1 champ, 1 annotation)."""
    return {
        "title": "Démarche test",
        "activeRevision": {
            "champDescriptors": [
                {
                    "__typename": "TextChampDescriptor",
                    "id": "desc_objet",
                    "type": "text",
                    "label": "Objet de la demande",
                    "description": "",
                    "required": False,
                }
            ],
            "annotationDescriptors": [
                {
                    "__typename": "TextChampDescriptor",
                    "id": "desc_annote",
                    "type": "text",
                    "label": "Annotation interne",
                    "description": "",
                    "required": False,
                }
            ],
        },
    }


def make_schema_with_repetable_block():
    """Schéma minimal avec un bloc répétable « Membres » (un champ texte)."""
    schema = make_schema()
    schema["activeRevision"]["champDescriptors"].append(
        {
            "__typename": "RepetitionChampDescriptor",
            "id": "desc_bloc",
            "type": "repetition",
            "label": "Membres",
            "description": "",
            "required": False,
            "champDescriptors": [
                {
                    "__typename": "TextChampDescriptor",
                    "id": "desc_nom",
                    "type": "text",
                    "label": "Nom",
                    "description": "",
                    "required": False,
                }
            ],
        }
    )
    return schema


def make_dossier(number, **overrides):
    """Dossier DS complet (format réel de l'API).

    `overrides` permet de faire varier un champ (statut, date de dépôt,
    groupe instructeur) dossier par dossier.
    """
    return {
        "id": f"dossier_{number}",
        "number": number,
        "state": "accepte",
        "dateDepot": "2024-01-01T00:00:00Z",
        "dateDerniereModification": "2024-01-01T00:00:00Z",
        "dateDerniereModificationChamps": None,
        "dateDerniereModificationAnnotations": None,
        "datePassageEnConstruction": None,
        "datePassageEnInstruction": None,
        "dateExpiration": None,
        "dateTraitement": None,
        "dateSuppressionParUsager": None,
        "dateAccuseLectureAgreement": None,
        "labels": [],
        "champs": [
            {
                "__typename": "TextChamp",
                "id": "id_objet",
                "champDescriptorId": "desc_objet",
                "label": "Objet de la demande",
                "stringValue": "Projet X",
                "updatedAt": "2024-01-01T00:00:00Z",
                "prefilled": False,
            }
        ],
        "annotations": [
            {
                "__typename": "TextChamp",
                "id": "id_annot",
                "champDescriptorId": "desc_annote",
                "label": "Annotation interne",
                "stringValue": "note",
                "updatedAt": "2024-01-01T00:00:00Z",
                "prefilled": False,
            }
        ],
        "avis": [
            {
                "id": f"avis_{number}",
                "question": "Question ?",
                "reponse": "Oui",
                "questionLabel": "Éligible ?",
                "questionAnswer": False,
                "attachments": [{"filename": "avis.pdf"}],
                "claimant": {"email": "instructeur@test.fr"},
                "expert": {"email": "expert@test.fr"},
                "dateQuestion": "2024-01-02T00:00:00Z",
                "dateReponse": "2024-01-03T00:00:00Z",
            }
        ],
        "usager": {"email": "test@test.fr"},
        "demandeur": None,
        "traitements": [],
        "instructeurs": [{"email": "inst@test.fr"}],
        **overrides,
    }


def dossiers_de_test(count):
    """Les `count` premiers dossiers, numérotés de 1 à `count`."""
    return [make_dossier(number) for number in range(1, count + 1)]


DETAIL_MARKER = "champs"
"""La query de résumé ne demande pas les `champs`, le fragment détaillé si."""

RESUME_KEYS = (
    "id",
    "number",
    "state",
    "archived",
    "prefilled",
    "dateDepot",
    "dateDerniereModification",
    "datePassageEnConstruction",
    "datePassageEnInstruction",
    "dateTraitement",
    "usager",
    "groupeInstructeur",
    "demandeur",
    "labels",
)


class FakeDemarchesServer:
    """Faux serveur GraphQL DN : sert la liste paginée des dossiers et, tant
    qu'elle est appelée, le détail unitaire.

    Les curseurs sont opaques (`cursor:<décalage>`) : le client doit les
    reprendre tels quels. La forme des dossiers servie dépend de la query
    reçue (résumé ou détail détaillé), si bien qu'une query paginée qui
    abandonnerait les détails se voit dans l'état final Grist.

    `page_in_error` (optionnel) fait répondre la page de ce numéro par une
    erreur GraphQL, comme une API DN qui tombe en cours de parcours.

    Filtres serveur reproduits comme DN : racine `groupeInstructeur` (dossiers
    du groupe), `state`, `createdSince` (borne incluse, ignoré dès que
    `updatedSince` est renseigné). `groupes` liste les groupes de la démarche
    (par défaut ceux des dossiers) ; `groupes_in_error` fait échouer leur lecture.
    Les variables de chaque page demandée sont conservées dans `list_requests`.
    """

    def __init__(
        self, dossiers, page_in_error=None, groupes=None, groupes_in_error=False
    ):
        self.dossiers = dossiers
        self.page_in_error = page_in_error
        self.groupes = (
            set(groupes)
            if groupes is not None
            else {
                d["groupeInstructeur"]["number"]
                for d in dossiers
                if d.get("groupeInstructeur")
            }
        )
        self.groupes_in_error = groupes_in_error
        self.list_requests = []

    def _offset(self, cursor):
        prefix, _, value = str(cursor).partition(":")
        assert prefix == "cursor" and value.isdigit(), f"Curseur inattendu : {cursor!r}"
        return int(value)

    def _page_size(self, query, variables):
        if variables.get("first") is not None:
            return int(variables["first"])
        found = re.search(r"first:\s*(\d+)", query)
        return int(found.group(1)) if found else 100

    def _server_filters(self, variables):
        dossiers = self.dossiers
        updated_since = variables.get("updatedSince")
        if updated_since:
            dossiers = [
                d
                for d in dossiers
                if d["dateDerniereModification"] > updated_since
            ]
        created_since = variables.get("createdSince")
        if created_since and not updated_since:
            dossiers = [d for d in dossiers if d["dateDepot"] >= created_since]
        groupe_number = variables.get("groupeNumber")
        if groupe_number is not None:
            dossiers = [
                d
                for d in dossiers
                if (d.get("groupeInstructeur") or {}).get("number") == groupe_number
            ]
        state = variables.get("state")
        if state:
            dossiers = [d for d in dossiers if d["state"] == state]
        return dossiers

    def _resume(self, dossier):
        return {key: dossier.get(key) for key in RESUME_KEYS}

    def handle(self, query, variables):
        if "dossiers(" in query:
            return self._paginated_list(query, variables)
        if "groupeInstructeurs" in query:
            return self._groupes_list()
        assert "dossier(number:" in query, f"Query DN non prévue : {query[:120]}"
        return self._dossier_unitaire(query, variables)

    def _dossier_unitaire(self, query, variables):
        number = variables.get("dossierNumber")
        dossier = next((d for d in self.dossiers if d["number"] == number), None)
        return build_response(
            {"data": {"dossier": dossier if dossier is None else self._forme(query, dossier)}}
        )

    def _groupes_list(self):
        if self.groupes_in_error:
            return build_response(
                {"data": None, "errors": [{"message": "Erreur interne du serveur DN"}]}
            )
        groupes = [{"number": number} for number in sorted(self.groupes)]
        return build_response({"data": {"demarche": {"groupeInstructeurs": groupes}}})

    def _paginated_list(self, query, variables):
        self.list_requests.append(dict(variables))
        groupe_number = variables.get("groupeNumber")
        if groupe_number is not None and groupe_number not in self.groupes:
            return build_response(
                {
                    "data": None,
                    "errors": [{"message": "Groupe instructeur introuvable"}],
                }
            )
        first = self._page_size(query, variables)
        after = variables.get("after", variables.get("afterCursor"))
        dossiers = self._server_filters(variables)
        start = 0 if after is None else self._offset(after)
        if self.page_in_error == start // max(first, 1) + 1:
            return build_response(
                {"errors": [{"message": "Erreur interne du serveur DN"}]}
            )
        window = dossiers[start : start + first]
        has_next = start + len(window) < len(dossiers)
        end_cursor = f"cursor:{start + len(window)}" if has_next else None

        nodes = [self._forme(query, dossier) for dossier in window]
        connection = {
            "pageInfo": {
                "hasPreviousPage": start > 0,
                "hasNextPage": has_next,
                "startCursor": f"cursor:{start}",
                "endCursor": end_cursor,
            },
            "nodes": nodes,
        }
        if variables.get("groupeNumber") is not None:
            root = {"groupeInstructeur": {"dossiers": connection}}
        else:
            root = {
                "demarche": {
                    "id": "demarche_1",
                    "number": DEMARCHE_NUMBER,
                    "title": "Démarche test",
                    "dossiers": connection,
                }
            }
        return build_response({"data": root})

    def _forme(self, query, dossier):
        return dict(dossier) if DETAIL_MARKER in query else self._resume(dossier)


class FakeDemarchesSession:
    """Session HTTP factice : ne sert que les POST GraphQL de `dn.client`."""

    def __init__(self, server):
        self.server = server

    def post(self, url, **kwargs):
        payload = kwargs.get("json") or {}
        return self.server.handle(
            payload.get("query", ""), payload.get("variables") or {}
        )


@contextmanager
def grist_transport(server):
    """`GristClient` branché sur `server` via le seam `GristClient._get_session`."""
    client = GristClient(BASE_URL, "api-key", DOC_ID)

    with ExitStack() as stack:
        session = MagicMock()
        for method in ("get", "post", "patch"):
            getattr(session, method).side_effect = (
                lambda *args, method=method, **kwargs: server.handle(
                    method, args[0], kwargs.get("json")
                )
            )
        stack.enter_context(
            patch.object(GristClient, "_get_session", return_value=session)
        )
        yield client


def run_pipeline(
    server,
    dn_server,
    filters=None,
    deletion_error=None,
    schema_error=None,
    schema=None,
    dates=SinceDates(),
    **pipeline_kwargs,
):
    """Exécute la pipeline contre `server` et renvoie `(résultat, mocks)`.

    La couche DN réelle est branchée sur `dn_server` (faux serveur GraphQL
    paginé) ; seule la dernière tâche de niveau démarche est observée.

    `filters` surcharge les variables de filtre neutralisées par défaut, afin
    que les tests n dépendent pas du `.env` du poste.

    `schema_error` fait échouer la récupération du schéma de la démarche ;
    `schema` remplace le schéma minimal de `make_schema`.

    `dates` sont les dates transmises par le processus parent (aucune par
    défaut : synchro complète). `mocks.next_dates` donne celles émises pour la
    synchronisation suivante, None si elles ne l'ont pas été.
    """
    with ExitStack() as stack, grist_transport(server) as client:
        stack.enter_context(
            patch.object(
                pipeline,
                "get_clean_demarche_schema",
                return_value=schema or make_schema(),
                side_effect=schema_error,
            )
        )
        stack.enter_context(
            patch.object(dn_client_module, "API_TOKEN", "jeton-de-test")
        )
        stack.enter_context(
            patch.object(
                dn_client_module,
                "get_session_with_retries",
                return_value=FakeDemarchesSession(dn_server),
            )
        )
        stack.enter_context(
            patch.dict(
                os.environ, {**EMPTY_FILTERS, **(filters or {}), **dates_to_env(dates)}
            )
        )
        stack.enter_context(
            patch.object(tables, "get_demandeur_type", return_value=None)
        )
        stack.enter_context(patch.object(pipeline, "sync_instructeurs"))
        stack.enter_context(
            patch.object(
                pipeline,
                "check_deleted_dossiers",
                return_value={"newly_marked": 0},
                side_effect=deletion_error,
            )
        )
        hiding = stack.enter_context(patch.object(pipeline, "hide_columns_with_id"))
        emit = stack.enter_context(
            patch.object(pipeline, "log_next_sync_date", wraps=pipeline.log_next_sync_date)
        )

        result = pipeline.process_demarche_for_grist_optimized(
            client,
            DEMARCHE_NUMBER,
            **pipeline_kwargs,
        )

    if emit.called:
        _, modified_since, deleted_since = emit.call_args.args
        next_dates = SinceDates(
            modified_dossiers_since=modified_since, deleted_dossiers_since=deleted_since
        )
    else:
        next_dates = None
    mocks = SimpleNamespace(hiding=hiding, next_dates=next_dates)
    return result, mocks


class TestSyncPipelineGrist:
    def test_process_demarche_pipeline_complete_writes_to_grist(self):
        """Une sync complète écrit le dossier, ses champs, son annotation et son
        avis, crée les tables attendues et émet les dates de la synchro suivante.
        """
        server = FakeGristServer()
        dn_server = FakeDemarchesServer([make_dossier(1)])

        result, mocks = run_pipeline(server, dn_server, parallel=False)

        assert result is True

        # Toutes les tables attendues existent
        assert DOSSIERS_TABLE in server.tables
        assert CHAMPS_TABLE in server.tables
        assert ANNOTATIONS_TABLE in server.tables
        assert "Demarche_12345_demandeurs" in server.tables
        assert "Demarche_12345_instructeurs" in server.tables
        assert AVIS_TABLE in server.tables
        # Les dates de la synchro incrémentale sont en base, plus dans Grist
        assert SYNC_METADATA_TABLE not in server.tables

        # Colonnes ajoutées via add_columns (évolution de schéma + id d'annotation)
        assert "suivi_par" in server.tables[DOSSIERS_TABLE]
        assert "objet_de_la_demande" in server.tables[CHAMPS_TABLE]
        assert "annotation_interne" in server.tables[ANNOTATIONS_TABLE]
        assert "annotation_interne_id" in server.tables[ANNOTATIONS_TABLE]

        # Les colonnes créées par la sync sont déliées de leur libellé : celles
        # des tables créées (create_table) comme celles ajoutées (add_columns)
        for table_id in (ANNOTATIONS_TABLE, AVIS_TABLE):
            assert server.untied[table_id] == set(server.tables[table_id])
        assert {"suivi_par"} <= server.untied[DOSSIERS_TABLE]
        assert {"objet_de_la_demande"} <= server.untied[CHAMPS_TABLE]

        # Le dossier est écrit avec les valeurs de la source
        dossiers = server.rows(DOSSIERS_TABLE)
        assert len(dossiers) == 1
        assert dossiers[0]["dossier_number"] == 1
        assert dossiers[0]["state"] == "accepte"
        assert dossiers[0]["suivi_par"] == "inst@test.fr"

        # Idem pour les champs, annotations et avis rattachés
        champs = server.rows(CHAMPS_TABLE)
        assert len(champs) == 1
        assert champs[0]["dossier_number"] == 1
        assert champs[0]["objet_de_la_demande"] == "Projet X"

        annotations = server.rows(ANNOTATIONS_TABLE)
        assert len(annotations) == 1
        assert annotations[0]["dossier_number"] == 1
        assert annotations[0]["annotation_interne"] == "note"
        assert annotations[0]["annotation_interne_id"] == "id_annot"

        avis = server.rows(AVIS_TABLE)
        assert len(avis) == 1
        assert avis[0]["dossier_number"] == 1
        assert avis[0]["avis_id"] == "avis_1"
        assert avis[0]["question"] == "Question ?"
        assert avis[0]["expert_email"] == "expert@test.fr"
        assert avis[0]["question_oui_non"] == "Éligible ?"
        assert avis[0]["reponse_oui_non"] == "Non"
        assert avis[0]["pieces_jointes"] == "avis.pdf"

        # Synchro réussie : les deux dates avancent
        assert mocks.next_dates.modified_dossiers_since is not None
        assert mocks.next_dates.deleted_dossiers_since is not None

        # Le masquage des colonnes `_id` est toujours exécuté en fin de sync
        mocks.hiding.assert_called_once()

    def test_pipeline_writes_dossier_status_dates(self):
        """Les dates de passage en construction, en instruction et de
        suppression par l'usager sont ajoutées à une table dossiers existante
        et écrites, au format UTC de Grist."""
        server = FakeGristServer()
        dn_server = FakeDemarchesServer(
            [
                make_dossier(
                    1,
                    datePassageEnConstruction="2024-01-02T10:00:00+01:00",
                    datePassageEnInstruction="2024-01-03T10:00:00Z",
                    dateSuppressionParUsager="2024-01-04T10:00:00Z",
                )
            ]
        )

        result, _ = run_pipeline(server, dn_server, parallel=False)

        assert result is True
        dossier = server.rows(DOSSIERS_TABLE)[0]
        assert dossier["date_passage_en_construction"] == "2024-01-02T09:00:00Z"
        assert dossier["date_passage_en_instruction"] == "2024-01-03T10:00:00Z"
        assert dossier["date_suppression_par_usager"] == "2024-01-04T10:00:00Z"

    def test_restored_dossier_is_no_longer_marked_deleted(self):
        """Un dossier marqué supprimé que DN renvoie à nouveau a été restauré :
        ses colonnes de suppression sont vidées, celles d'un dossier toujours à
        la corbeille (absent de la liste de DN) sont conservées.

        Régression : `dossiers_supprimes_DN` et `date_suppression` restaient
        renseignées après la restauration."""

        def trashed(number):
            return {
                "dossier_number": number,
                tables.DELETED_COLUMN_ID: True,
                tables.DELETION_STATE_COLUMN_ID: tables.DELETION_STATE_TRASH,
                tables.DELETION_DATE_COLUMN_ID: "2024-01-01T00:00:00Z",
                tables.DELETION_REASON_COLUMN_ID: "user_request",
            }

        server = FakeGristServer(
            initial_records={DOSSIERS_TABLE: [trashed(1), trashed(2)]}
        )
        dn_server = FakeDemarchesServer(
            [make_dossier(1, dateDerniereModification="2024-01-03T00:00:00Z")]
        )

        result, _ = run_pipeline(
            server,
            dn_server,
            parallel=False,
            dates=SinceDates("2024-01-02T00:00:00Z", "2024-01-02T00:00:00Z"),
        )

        assert result is True
        restored, still_trashed = server.rows(DOSSIERS_TABLE)
        assert {
            column_id: restored[column_id] for column_id in tables.NOT_DELETED_FIELDS
        } == tables.NOT_DELETED_FIELDS
        assert still_trashed == trashed(2)

    def test_pipeline_sends_sync_log_values_line(self, capsys):
        """Le pipeline émet une ligne SYNC_LOG_VALUES unique portant la durée et les
        dates de la synchro suivante — parsée côté parent par `parse_output`."""
        server = FakeGristServer()
        dn_server = FakeDemarchesServer([make_dossier(1)])

        result, _ = run_pipeline(server, dn_server, parallel=False)
        captured = capsys.readouterr()

        assert result is True
        lines = [
            line
            for line in captured.out.splitlines()
            if line.startswith("SYNC_LOG_VALUES: ")
        ]
        assert len(lines) == 1
        values = json.loads(lines[0][len("SYNC_LOG_VALUES: ") :])
        assert values["duration_seconds"] >= 0
        assert re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", values["modified_dossiers_since"]
        )
        assert values["deleted_dossiers_since"] == values["modified_dossiers_since"]

    def test_full_sync_requests_every_dossier(self):
        """Sans date transmise par le parent (synchro complète : filtres
        modifiés, démarche modifiée…), tous les dossiers sont demandés à DN,
        y compris ceux modifiés avant la dernière synchro.

        Régression : un delta `updatedSince` appliqué malgré tout, qui
        ignorerait à jamais les dossiers nouvellement éligibles.
        """
        server = FakeGristServer()
        dn_server = FakeDemarchesServer(
            [
                make_dossier(1, dateDerniereModification="2024-07-01T00:00:00Z"),
                make_dossier(2, dateDerniereModification="2024-05-01T00:00:00Z"),
            ]
        )

        result, _ = run_pipeline(server, dn_server, parallel=False)

        assert result is True
        assert sorted(server.column(DOSSIERS_TABLE, "dossier_number")) == [1, 2]
        assert [v["updatedSince"] for v in dn_server.list_requests] == [None]

    def test_pipeline_updates_existing_dossier_without_duplicate(self):
        """Un dossier déjà présent dans le document est mis à jour, pas dupliqué."""
        server = FakeGristServer(
            initial_records={
                DOSSIERS_TABLE: [
                    {
                        "dossier_id": "dossier_1",
                        "dossier_number": 1,
                        "state": "en_instruction",
                    }
                ]
            }
        )
        dn_server = FakeDemarchesServer([make_dossier(1)])

        result, _ = run_pipeline(server, dn_server, parallel=False)

        assert result is True

        rows = server.rows(DOSSIERS_TABLE)
        assert len(rows) == 1
        assert rows[0]["state"] == "accepte"
        assert rows[0]["suivi_par"] == "inst@test.fr"

    def test_dn_pagination_writes_every_dossier(self):
        """201 dossiers servis par l'API DN en plusieurs pages : l'état final
        Grist doit contenir chaque dossier une seule fois, avec ses champs,
        annotations et avis.

        Régression : dossier perdu ou dupliqué à la frontière des pages, ou
        query paginée qui ne demanderait plus les détails des dossiers.
        """
        numbers = list(range(1, 202))
        dn_server = FakeDemarchesServer(dossiers_de_test(201))
        server = FakeGristServer()

        result, mocks = run_pipeline(server, dn_server, parallel=False)

        assert result is True
        assert mocks.next_dates.modified_dossiers_since is not None

        # L'égalité des listes (et non des sets) garantit l'absence de doublon
        assert sorted(server.column(DOSSIERS_TABLE, "dossier_number")) == numbers
        assert set(server.column(CHAMPS_TABLE, "dossier_number")) == set(numbers)
        assert set(server.column(ANNOTATIONS_TABLE, "dossier_number")) == set(numbers)
        assert set(server.column(AVIS_TABLE, "dossier_number")) == set(numbers)
        assert len(set(server.column(AVIS_TABLE, "avis_id"))) == len(numbers)

    def test_dn_filters_keep_expected_dossiers_across_pages(self):
        """Le filtrage de la production ne doit faire perdre aucun dossier
        éligible, et les bornes de dates restent inclusives.

        Scénario : la première page est presque entièrement écartée, les pages
        suivantes contiennent les dossiers éligibles et trois cas limites (un
        statut non filtré, un groupe non filtré, une date trop tardive).

        Régression : dossier sauté parce qu'il se trouvait après une zone
        filtrée, ou borne de date devenue exclusive.
        """
        numbers = list(range(1, 202))
        start, end = "2024-03-01", "2024-06-19"
        out_of_period = "2024-01-05T09:00:00Z"  # avant DATE_DEPOT_DEBUT
        in_period = "2024-06-15T09:00:00Z"
        after_end = "2024-06-20T09:00:00Z"  # après DATE_DEPOT_FIN

        dossiers = [
            make_dossier(
                number,
                dateDepot=in_period,
                groupeInstructeur={"id": "groupe_1", "number": 1, "label": "G1"},
            )
            for number in numbers
        ]
        # Page 1 : tous hors période, sauf le dossier 50 exactement sur la borne
        for dossier in dossiers[:100]:
            dossier["dateDepot"] = out_of_period
        dossiers[49]["dateDepot"] = start + "T00:00:00Z"
        # Un statut non filtré, un groupe non filtré, une date trop tardive
        dossiers[119]["state"] = "refuse"
        dossiers[129]["groupeInstructeur"] = {
            "id": "groupe_2",
            "number": 2,
            "label": "G2",
        }
        dossiers[150]["dateDepot"] = after_end
        # Le dossier 201 est déposé le jour même de la borne haute : conservé
        dossiers[200]["dateDepot"] = end + "T23:30:00Z"

        # Sont attendus : le dossier 50 (borne basse inclusive) et 201 (borne
        # haute inclusive), tous les dossiers 101 à 200 sauf 120 (statut),
        # 130 (groupe) et 151 (borne haute).
        expected = {50, 201} | (set(range(101, 201)) - {120, 130, 151})

        dn_server = FakeDemarchesServer(dossiers)
        server = FakeGristServer()

        result, mocks = run_pipeline(
            server,
            dn_server,
            filters={
                "DATE_DEPOT_DEBUT": start,
                "DATE_DEPOT_FIN": end,
                "STATUTS_DOSSIERS": "accepte",
                "GROUPES_INSTRUCTEURS": "1",
            },
            parallel=False,
        )

        assert result is True
        assert set(server.column(DOSSIERS_TABLE, "dossier_number")) == expected
        assert mocks.next_dates.modified_dossiers_since is not None

    def test_dn_applies_groupe_state_and_date_filters(self):
        """Les filtres de groupe, de statut et de date de début sont envoyés à
        DN : seuls les dossiers éligibles sont demandés, sans en perdre aucun.

        Scénario : sync complète filtrée sur le groupe 1, deux statuts et une
        date de début. Une sous-requête par statut sur la racine du groupe,
        avec la date de début moins un jour de marge.

        Régression : filtres de nouveau appliqués côté client seulement
        (pages entières téléchargées), ou dossier éligible perdu en route.
        """
        groupe_1 = {"id": "groupe_1", "number": 1, "label": "G1"}
        groupe_2 = {"id": "groupe_2", "number": 2, "label": "G2"}
        in_period = "2024-03-15T09:00:00Z"
        dossiers = [
            make_dossier(1, groupeInstructeur=groupe_1, dateDepot=in_period),
            make_dossier(2, groupeInstructeur=groupe_1, dateDepot=in_period),
            make_dossier(
                3, groupeInstructeur=groupe_1, dateDepot=in_period, state="refuse"
            ),
            make_dossier(4, groupeInstructeur=groupe_2, dateDepot=in_period),
            make_dossier(
                5, groupeInstructeur=groupe_1, dateDepot="2024-01-05T09:00:00Z"
            ),
            make_dossier(
                6,
                groupeInstructeur=groupe_1,
                dateDepot=in_period,
                state="en_instruction",
            ),
        ]
        dn_server = FakeDemarchesServer(dossiers)
        server = FakeGristServer()

        result, _ = run_pipeline(
            server,
            dn_server,
            filters={
                "DATE_DEPOT_DEBUT": "2024-03-01",
                "STATUTS_DOSSIERS": "accepte,en_instruction",
                "GROUPES_INSTRUCTEURS": "1",
            },
            parallel=False,
        )

        assert result is True
        assert set(server.column(DOSSIERS_TABLE, "dossier_number")) == {1, 2, 6}
        requests_sent = dn_server.list_requests
        assert [(v.get("groupeNumber"), v["state"]) for v in requests_sent] == [
            (1, "accepte"),
            (1, "en_instruction"),
        ]
        assert all(v["createdSince"] == "2024-02-29T00:00:00Z" for v in requests_sent)

    def test_groupe_absent_from_demarche_does_not_block_sync(self):
        """Un groupe configuré qui n'existe plus est ignoré : les autres groupes
        sont synchronisés et la synchro reste réussie.

        Régression : une erreur DN sur le groupe disparu interromprait toute la
        pagination à chaque run, avec un repère de reprise bloqué.
        """
        groupe_1 = {"id": "groupe_1", "number": 1, "label": "G1"}
        dn_server = FakeDemarchesServer(
            [make_dossier(1, groupeInstructeur=groupe_1)], groupes=[1]
        )
        server = FakeGristServer()

        result, mocks = run_pipeline(
            server,
            dn_server,
            filters={"GROUPES_INSTRUCTEURS": "99,1"},
            parallel=False,
        )

        assert result is True
        assert server.column(DOSSIERS_TABLE, "dossier_number") == [1]
        assert [v["groupeNumber"] for v in dn_server.list_requests] == [1]
        assert mocks.next_dates.modified_dossiers_since is not None

    def test_unreadable_groupes_keep_resume_marker(self):
        """Si la liste des groupes ne peut pas être lue, rien n'est écrit et le
        repère de reprise ne bouge pas.

        Régression : une liste vide prise pour « aucun groupe », qui ferait
        avancer le repère sans avoir synchronisé les dossiers filtrés.
        """
        filters = {"GROUPES_INSTRUCTEURS": "1"}
        dates = SinceDates(
            modified_dossiers_since="2023-01-01T00:00:00Z",
            deleted_dossiers_since="2023-01-01T00:00:00Z",
        )
        server = FakeGristServer()
        groupe_1 = {"id": "groupe_1", "number": 1, "label": "G1"}
        dn_server = FakeDemarchesServer(
            [make_dossier(1, groupeInstructeur=groupe_1)], groupes_in_error=True
        )

        _, mocks = run_pipeline(
            server, dn_server, filters=filters, dates=dates, parallel=False
        )

        assert server.column(DOSSIERS_TABLE, "dossier_number") == []
        assert dn_server.list_requests == []
        assert mocks.next_dates == dates

    def test_incremental_sync_filters_date_debut_after_reception(self):
        """En synchro incrémentale, la date de début n'est pas envoyée à DN (qui
        l'ignorerait à côté d'`updatedSince`) : elle est appliquée à réception.

        Régression : dossier déposé avant la borne mais modifié récemment
        réintégré dans le document.
        """
        filters = {"DATE_DEPOT_DEBUT": "2024-01-10"}
        cursor_initial = "2024-01-15T00:00:00Z"
        dates = SinceDates(
            modified_dossiers_since=cursor_initial,
            deleted_dossiers_since=cursor_initial,
        )
        server = FakeGristServer()
        recent = "2024-02-01T00:00:00Z"
        dn_server = FakeDemarchesServer(
            [
                # Déposé avant la borne, modifié après le repère : reçu puis écarté
                make_dossier(
                    1,
                    dateDepot="2024-01-01T09:00:00Z",
                    dateDerniereModification=recent,
                ),
                # Éligible et modifié après le repère : synchronisé
                make_dossier(
                    2,
                    dateDepot="2024-01-20T09:00:00Z",
                    dateDerniereModification=recent,
                ),
            ]
        )

        result, _ = run_pipeline(
            server, dn_server, filters=filters, dates=dates, parallel=False
        )

        assert result is True
        assert server.column(DOSSIERS_TABLE, "dossier_number") == [2]
        assert [v["createdSince"] for v in dn_server.list_requests] == [None]
        assert [v["updatedSince"] for v in dn_server.list_requests] == [cursor_initial]

    def test_dn_page_error_keeps_resume_marker(self):
        """Une page perdue en cours de parcours ne doit pas faire avancer le
        repère de reprise, sinon ses dossiers ne seraient jamais réintégrés.

        Scénario : 201 dossiers, l'API DN échoue sur la page 2. Les dossiers de la
        page 1 doivent être dans le document, ceux des pages suivantes absents, et
        les deux dates de la synchro suivante inchangées.

        Régression : un repère avancé malgré la page perdue, qui effacerait
        définitivement les dossiers non reçus de l'API.
        """
        dates = SinceDates(
            modified_dossiers_since="2023-01-01T00:00:00Z",
            deleted_dossiers_since="2023-01-01T00:00:00Z",
        )
        server = FakeGristServer()
        dn_server = FakeDemarchesServer(dossiers_de_test(201), page_in_error=2)

        result, mocks = run_pipeline(server, dn_server, dates=dates, parallel=False)

        # Les pages lues sont écrites, la page perdue et les suivantes sont absentes
        assert result is True
        assert server.column(DOSSIERS_TABLE, "dossier_number") == list(range(1, 101))
        assert set(server.column(CHAMPS_TABLE, "dossier_number")) == set(range(1, 101))
        assert mocks.next_dates == dates

    def test_dossier_error_does_not_lose_other_dossiers(self):
        """Un dossier impossible à préparer ne doit pas faire perdre les autres.

        Régression : le dossier en échec et toute sa page perdus, ou une synchro
        déclarée réussie alors qu'un dossier n'a pas été écrit.
        """
        server = FakeGristServer()
        dn_server = FakeDemarchesServer(dossiers_de_test(10))
        real_preparation = pipeline.dossier_to_flat_data

        def preparation_that_breaks_dossier_5(dossier, *args, **kwargs):
            if dossier.get("number") == 5:
                raise RuntimeError("extraction impossible")
            return real_preparation(dossier, *args, **kwargs)

        with patch.object(
            pipeline,
            "dossier_to_flat_data",
            side_effect=preparation_that_breaks_dossier_5,
        ):
            result, mocks = run_pipeline(server, dn_server, parallel=False)

        assert result is True
        expected = [1, 2, 3, 4, 6, 7, 8, 9, 10]
        assert sorted(server.column(DOSSIERS_TABLE, "dossier_number")) == expected
        assert set(server.column(CHAMPS_TABLE, "dossier_number")) == set(expected)
        # Dossier en échec : la synchro complète inachevée ne laisse pas de date
        assert mocks.next_dates == SinceDates()

    def test_oversized_dossier_does_not_block_other_dossiers(self):
        """Un dossier dont la ligne dépasse à elle seule la limite de taille de
        Grist ne doit pas priver les autres de leurs champs.

        Scénario : 21 dossiers, le dernier porte une réponse de 1,5 Mo. Grist ne
        peut pas l'accueillir ; les 20 autres doivent conserver leurs champs, et
        la page doit être poursuivie (annotations et avis présents pour tous).

        Régression : le refus d'une ligne fait perdre les champs de toute la page,
        ou interrompt la synchro avant les tables suivantes.
        """
        dossiers = dossiers_de_test(21)
        dossiers[20]["champs"][0]["stringValue"] = "x" * 1_500_000
        server = FakeGristServer()
        dn_server = FakeDemarchesServer(dossiers)

        result, mocks = run_pipeline(server, dn_server, parallel=False)

        assert result is True
        assert server.column(DOSSIERS_TABLE, "dossier_number") == list(range(1, 22))
        # Le dossier hors norme perd sa ligne de champs, les 20 autres non
        assert server.column(CHAMPS_TABLE, "dossier_number") == list(range(1, 21))
        assert set(server.column(ANNOTATIONS_TABLE, "dossier_number")) == set(
            range(1, 22)
        )
        assert set(server.column(AVIS_TABLE, "dossier_number")) == set(range(1, 22))
        # Refusé à chaque run, le dossier hors norme ne bloque pas les dates de
        # la synchro suivante (il n'est pas compté en échec)
        assert mocks.next_dates.modified_dossiers_since is not None

    def test_page_over_the_size_limit_is_fully_written(self):
        """Une page dont les enregistrements dépassent la limite de taille de
        Grist doit être intégralement écrite, sans troncature.

        Scénario : 300 dossiers de 12 Ko, soit une page au-delà du Mio accepté par
        Grist. Les trois pages doivent être présentes, valeurs complètes.

        Régression : l'envoi d'un corps trop gros est refusé par Grist, et les
        champs de la page sont perdus.
        """
        long_value = "x" * 12_000
        dossiers = dossiers_de_test(300)
        for dossier in dossiers:
            dossier["champs"][0]["stringValue"] = long_value
        numbers = list(range(1, 301))
        server = FakeGristServer()
        dn_server = FakeDemarchesServer(dossiers)

        result, _ = run_pipeline(server, dn_server, parallel=False)

        assert result is True
        assert sorted(server.column(DOSSIERS_TABLE, "dossier_number")) == numbers
        assert sorted(server.column(CHAMPS_TABLE, "dossier_number")) == numbers
        assert set(server.column(ANNOTATIONS_TABLE, "dossier_number")) == set(numbers)
        # Aucune valeur tronquée par un envoi refusé
        assert set(server.column(CHAMPS_TABLE, "objet_de_la_demande")) == {long_value}


class TestGristReadError:
    """Lecture Grist en échec : aucune écriture en doublon, aucune date émise
    pour la synchro suivante (qui repartira des mêmes), erreur remontée à
    l'appelant pour un code de sortie dédié."""

    DATES = SinceDates(
        modified_dossiers_since="2023-01-01T00:00:00Z",
        deleted_dossiers_since="2023-01-01T00:00:00Z",
    )

    def _server(self, failing_reads):
        return FakeGristServer(
            initial_records={
                DOSSIERS_TABLE: [
                    {"dossier_id": "dossier_1", "dossier_number": 1, "state": "en_instruction"}
                ],
            },
            failing_reads=failing_reads,
        )

    def test_preload_read_error_writes_nothing(self, capsys):
        """Constat 1 (doc ADN, 24-27/09) : la lecture de la table dossiers
        renvoie 400 alors que les écritures passent.

        Régression : la lecture en échec prise pour une table vide, le dossier
        déjà présent recréé en doublon et le repère de reprise avancé.
        """
        server = self._server(failing_reads={DOSSIERS_TABLE})
        dn_server = FakeDemarchesServer(dossiers_de_test(2))

        with pytest.raises(GristReadError) as error:
            run_pipeline(server, dn_server, dates=self.DATES, parallel=False)

        assert error.value.table_id == DOSSIERS_TABLE
        assert server.column(DOSSIERS_TABLE, "dossier_number") == [1]
        for table_id in (DOSSIERS_TABLE, CHAMPS_TABLE, ANNOTATIONS_TABLE):
            assert server.call_count("POST", f"tables/{table_id}/records") == 0
            assert server.call_count("PATCH", f"tables/{table_id}/records") == 0
        assert "SYNC_LOG_VALUES: " not in capsys.readouterr().out

    def test_read_error_during_run_is_not_swallowed(self, capsys):
        """Lecture en échec en cours de run (avis) : l'erreur interrompt la
        synchro au lieu d'être avalée, aucun avis créé, aucune date émise."""
        server = self._server(failing_reads={AVIS_TABLE})
        dn_server = FakeDemarchesServer(dossiers_de_test(2))

        with pytest.raises(GristReadError) as error:
            run_pipeline(server, dn_server, dates=self.DATES, parallel=False)

        assert error.value.table_id == AVIS_TABLE
        assert server.rows(AVIS_TABLE) == []
        assert "SYNC_LOG_VALUES: " not in capsys.readouterr().out


class TestResumeMarkerOnFailedDossiers:
    """Un dossier en échec sur n'importe quelle table bloque les dates de la
    synchro suivante, pour être redemandé à DN au run suivant ; une
    vérification des suppressions en échec bloque la date des suppressions."""

    CURSOR = "2023-01-01T00:00:00Z"
    DATES = SinceDates(modified_dossiers_since=CURSOR, deleted_dossiers_since=CURSOR)

    def test_avis_failure_keeps_marker(self):
        """Échec d'écriture des avis : les autres tables sont écrites, les
        dates restent en place pour que les avis soient redemandés à DN."""
        server = FakeGristServer(failing_writes={AVIS_TABLE})
        dn_server = FakeDemarchesServer([make_dossier(1)])

        result, mocks = run_pipeline(
            server, dn_server, dates=self.DATES, parallel=False
        )

        assert result is True
        assert server.column(DOSSIERS_TABLE, "dossier_number") == [1]
        assert server.rows(AVIS_TABLE) == []
        assert mocks.next_dates == self.DATES

    def test_champs_failure_keeps_marker_then_next_run_recovers(self):
        """Échec d'écriture sur la table champs seule : dates inchangées ; au
        run suivant, depuis ces dates, les champs sont écrits.

        Régression : seul l'échec de la table dossiers était compté, la date
        avancée, et les champs manquants n'étaient plus jamais redemandés à DN.
        """
        server = FakeGristServer(failing_writes={CHAMPS_TABLE})
        dn_server = FakeDemarchesServer(dossiers_de_test(3))

        _, mocks = run_pipeline(server, dn_server, dates=self.DATES, parallel=False)

        assert server.column(DOSSIERS_TABLE, "dossier_number") == [1, 2, 3]
        assert server.rows(CHAMPS_TABLE) == []
        assert mocks.next_dates == self.DATES

        server.failing_writes.clear()
        _, mocks = run_pipeline(
            server, dn_server, dates=mocks.next_dates, parallel=False
        )

        assert server.column(DOSSIERS_TABLE, "dossier_number") == [1, 2, 3]
        assert sorted(server.column(CHAMPS_TABLE, "dossier_number")) == [1, 2, 3]
        assert mocks.next_dates.modified_dossiers_since != self.CURSOR

    def test_deletion_check_failure_keeps_only_deleted_marker(self):
        """Vérification des suppressions en échec : seule la date des
        suppressions est conservée, celle des dossiers modifiés avance.

        Régression : la date des suppressions enregistrée avant la
        vérification, qui avançait même quand elle échouait ; les suppressions
        de la fenêtre n'étaient plus jamais redemandées à DN.
        """
        _, mocks = run_pipeline(
            FakeGristServer(),
            FakeDemarchesServer(dossiers_de_test(2)),
            deletion_error=RuntimeError("API DN indisponible"),
            dates=self.DATES,
            parallel=False,
        )

        assert mocks.next_dates.deleted_dossiers_since == self.CURSOR
        assert mocks.next_dates.modified_dossiers_since != self.CURSOR

    def test_deletion_check_success_advances_both_markers(self):
        """Vérification des suppressions réussie : les deux dates avancent."""
        _, mocks = run_pipeline(
            FakeGristServer(),
            FakeDemarchesServer(dossiers_de_test(2)),
            dates=self.DATES,
            parallel=False,
        )

        assert mocks.next_dates.deleted_dossiers_since != self.CURSOR
        assert mocks.next_dates.modified_dossiers_since != self.CURSOR

    def test_annotations_failure_keeps_marker(self):
        """Échec d'écriture sur la table annotations : dates inchangées."""
        _, mocks = run_pipeline(
            FakeGristServer(failing_writes={ANNOTATIONS_TABLE}),
            FakeDemarchesServer(dossiers_de_test(2)),
            dates=self.DATES,
            parallel=False,
        )

        assert mocks.next_dates == self.DATES

    def test_all_dossiers_failed_still_returns_true(self):
        """Tous les dossiers sélectionnés en échec : la synchro va à son terme
        et se déclare réussie, le repère de reprise étant conservé.
        """
        server = FakeGristServer()
        dn_server = FakeDemarchesServer(dossiers_de_test(3))

        with patch.object(
            pipeline, "dossier_to_flat_data", side_effect=RuntimeError("extraction")
        ):
            result, _ = run_pipeline(server, dn_server, parallel=False)

        assert result is True
        assert server.rows(DOSSIERS_TABLE) == []


class TestTableSetupFailure:
    """Schéma ou création des tables en échec : la synchro échoue, sans chemin
    de secours qui créerait des tables par une autre voie.
    """

    def test_schema_unavailable_fails_sync(self):
        """schéma DN indisponible -> échec, aucune table créée ni écrite"""
        server = FakeGristServer()
        dn_server = FakeDemarchesServer([make_dossier(1)])
        initial_tables = set(server.tables)

        result, _ = run_pipeline(
            server,
            dn_server,
            schema_error=RuntimeError("schéma indisponible"),
            parallel=False,
        )

        assert result is False
        assert set(server.tables) == initial_tables
        assert server.rows(DOSSIERS_TABLE) == []

    def test_table_creation_error_fails_sync(self):
        """création des tables en échec -> échec, aucune table créée ni écrite"""
        server = FakeGristServer()
        dn_server = FakeDemarchesServer([make_dossier(1)])
        initial_tables = set(server.tables)

        with patch.object(
            pipeline,
            "ensure_sync_table_structure",
            side_effect=RuntimeError("création impossible"),
        ):
            result, _ = run_pipeline(server, dn_server, parallel=False)

        assert result is False
        assert set(server.tables) == initial_tables
        assert server.rows(DOSSIERS_TABLE) == []


class TestSyncErrorsEmitted:
    """Ligne SYNC_ERRORS émise en fin de synchro : première erreur source de
    chaque dossier en échec, et erreurs générales."""

    @staticmethod
    def _sync_errors(capsys) -> dict:
        lines = [
            line
            for line in capsys.readouterr().out.splitlines()
            if line.startswith(SYNC_ERRORS_PREFIX)
        ]
        assert len(lines) == 1
        return json.loads(lines[0][len(SYNC_ERRORS_PREFIX):])

    def test_seul_le_dossier_refuse_est_en_echec(self, capsys):
        """Mise à jour par lot refusée à cause d'un dossier : le repli ligne par
        ligne écrit les autres, seul le dossier refusé est en échec, avec la
        réponse de Grist qui le concerne.

        Régression : tous les dossiers du lot étaient comptés en échec.
        """
        server = FakeGristServer(
            initial_records={
                CHAMPS_TABLE: [{"dossier_number": number} for number in (1, 2, 3)]
            },
            refused_dossiers={CHAMPS_TABLE: {2}},
        )

        run_pipeline(server, FakeDemarchesServer(dossiers_de_test(3)), parallel=False)

        output_errors = self._sync_errors(capsys)
        assert [d["dossier"] for d in output_errors["dossiers"]] == ["2"]
        assert output_errors["dossiers"][0]["message"] == (
            f"Mise à jour dans {CHAMPS_TABLE} : 400 - Valeur refusée"
        )
        assert output_errors["dossiers_total"] == 1

    def test_creation_refusee_chaque_dossier_avec_la_reponse_du_lot(self, capsys):
        server = FakeGristServer(failing_writes={CHAMPS_TABLE})

        run_pipeline(server, FakeDemarchesServer(dossiers_de_test(3)), parallel=False)

        output_errors = self._sync_errors(capsys)
        assert sorted(d["dossier"] for d in output_errors["dossiers"]) == [
            "1",
            "2",
            "3",
        ]
        assert {d["message"] for d in output_errors["dossiers"]} == {
            f"Création dans {CHAMPS_TABLE} : 500 - Erreur interne"
        }

    def test_premiere_erreur_du_dossier_conservee(self, capsys):
        """Dossier en échec sur deux tables : seule la première erreur est gardée"""
        server = FakeGristServer(failing_writes={CHAMPS_TABLE, ANNOTATIONS_TABLE})

        run_pipeline(server, FakeDemarchesServer(dossiers_de_test(1)), parallel=False)

        (dossier,) = self._sync_errors(capsys)["dossiers"]
        assert dossier["message"].startswith(f"Création dans {CHAMPS_TABLE}")

    def test_erreur_generale(self, capsys):
        """Erreur sans lien avec un dossier : dans les erreurs générales"""
        run_pipeline(
            FakeGristServer(),
            FakeDemarchesServer(dossiers_de_test(1)),
            deletion_error=RuntimeError("API DN indisponible"),
            parallel=False,
        )

        output_errors = self._sync_errors(capsys)
        assert output_errors["dossiers"] == []
        assert [error["message"] for error in output_errors["general"]] == [
            "Erreur vérification dossiers supprimés : API DN indisponible"
        ]

    def test_rien_n_est_emis_sans_erreur(self, capsys):
        run_pipeline(
            FakeGristServer(), FakeDemarchesServer(dossiers_de_test(1)), parallel=False
        )

        assert SYNC_ERRORS_PREFIX not in capsys.readouterr().out


class TestPageTree:
    """Pages de la démarche rangées sous la page parente « N° <numéro> »."""

    def test_first_sync_files_every_demarche_page(self):
        """première synchro : page parente pliée, toutes les pages de la
        démarche dessous, y compris la table avis créée en cours de route"""
        server = FakeGristServer(with_demarche_tables=False)
        dn_server = FakeDemarchesServer([make_dossier(1)])

        result, _ = run_pipeline(server, dn_server, parallel=False)

        assert result is True
        assert server.page_tree() == [
            ("N° 12345", 0, True),
            (DOSSIERS_TABLE, 1, False),
            (CHAMPS_TABLE, 1, False),
            (ANNOTATIONS_TABLE, 1, False),
            ("Demarche_12345_demandeurs", 1, False),
            ("Demarche_12345_instructeurs", 1, False),
            (AVIS_TABLE, 1, False),
        ]
        assert "Demarche_12345" in server.tables

    def test_parent_page_shows_html_widget(self):
        """page parente : une ligne de HTML, affichée par le widget « HTML
        viewer » relié à sa colonne Html (le contenu n'est pas vérifié)"""
        server = FakeGristServer(with_demarche_tables=False)

        result, _ = run_pipeline(
            server, FakeDemarchesServer([make_dossier(1)]), parallel=False
        )

        assert result is True
        [row] = server.rows("Demarche_12345")
        assert row[PARENT_HTML_COLUMN]
        section = server.page_section("Demarche_12345")
        assert section["parentKey"] == "custom"
        custom_view = json.loads(json.loads(section["options"])["customView"])
        assert custom_view["widgetId"] == HTML_WIDGET_ID
        assert custom_view["columnsMapping"] == {
            PARENT_HTML_COLUMN: server.column_ref("Demarche_12345", PARENT_HTML_COLUMN)
        }

    def test_repetable_block_page_filed_under_parent(self):
        """la table d'un bloc répétable est rangée comme les autres"""
        schema = make_schema_with_repetable_block()
        server = FakeGristServer(with_demarche_tables=False)
        dn_server = FakeDemarchesServer([make_dossier(1)])

        result, _ = run_pipeline(server, dn_server, schema=schema, parallel=False)

        assert result is True
        repetable_pages = [
            (name, indentation)
            for name, indentation, _ in server.page_tree()
            if name.startswith("Demarche_12345_repetable_")
        ]
        assert repetable_pages == [("Demarche_12345_repetable_membres", 1)]

    def test_avis_table_recreated_after_deletion_filed_under_parent(self):
        """table avis supprimée dans Grist puis recréée par une synchro : sa
        page revient sous la page parente, pas en bas de la liste"""
        server = FakeGristServer(with_demarche_tables=False)
        run_pipeline(server, FakeDemarchesServer([make_dossier(1)]), parallel=False)
        server.remove_table(AVIS_TABLE)

        # Dossier modifié après la première synchro : repris par le delta
        recent = "2099-01-01T00:00:00Z"
        result, _ = run_pipeline(
            server,
            FakeDemarchesServer([make_dossier(1, dateDerniereModification=recent)]),
            parallel=False,
        )

        assert result is True
        assert server.page_tree() == [
            ("N° 12345", 0, True),
            (DOSSIERS_TABLE, 1, False),
            (CHAMPS_TABLE, 1, False),
            (ANNOTATIONS_TABLE, 1, False),
            ("Demarche_12345_demandeurs", 1, False),
            ("Demarche_12345_instructeurs", 1, False),
            (AVIS_TABLE, 1, False),
        ]

    def test_demarche_synced_before_tree_keeps_root_pages(self):
        """démarche déjà synchronisée sans page parente : aucune page parente,
        les nouvelles pages restent à la racine"""
        server = FakeGristServer()
        dn_server = FakeDemarchesServer([make_dossier(1)])

        result, _ = run_pipeline(server, dn_server, parallel=False)

        assert result is True
        assert "Demarche_12345" not in server.tables
        assert all(indentation == 0 for _, indentation, _ in server.page_tree())
        assert not any(name.startswith("N° ") for name, _, _ in server.page_tree())


REPETABLE_TABLE = "Demarche_12345_repetable_membres"


def first_sync_columns():
    """Colonnes de chaque table après une première synchro, sur un document vide."""
    server = FakeGristServer(with_demarche_tables=False)
    run_pipeline(
        server,
        FakeDemarchesServer([make_dossier(1)]),
        schema=make_schema_with_repetable_block(),
        parallel=False,
    )
    return {table_id: set(columns) for table_id, columns in server.tables.items()}


class TestSyncTableStructure:
    """Création des tables manquantes et complétion des tables existantes."""

    @pytest.mark.parametrize(
        "table_id, kept_column",
        [
            (CHAMPS_TABLE, "dossier_number"),
            (ANNOTATIONS_TABLE, "dossier_number"),
            (REPETABLE_TABLE, "dossier_number"),
            ("Demarche_12345_demandeurs", "dossier_number"),
            ("Demarche_12345_instructeurs", "groupe_instructeur_id"),
            (AVIS_TABLE, "dossier_number"),
        ],
    )
    def test_existing_table_gets_missing_columns(self, table_id, kept_column):
        """une table existante incomplète est complétée, sans être recréée"""
        expected = first_sync_columns()[table_id]
        server = FakeGristServer()
        server.tables[table_id] = {kept_column: "Int"}

        result, _ = run_pipeline(
            server,
            FakeDemarchesServer([make_dossier(1)]),
            schema=make_schema_with_repetable_block(),
            parallel=False,
        )

        assert result is True
        assert set(server.tables[table_id]) == expected
        assert table_id not in server.created_tables

    def test_existing_table_found_whatever_the_case(self):
        """une table existante écrite dans une autre casse est réutilisée"""
        server = FakeGristServer()
        server.tables["demarche_12345_instructeurs"] = {
            "groupe_instructeur_id": "Text"
        }

        result, _ = run_pipeline(server, FakeDemarchesServer([make_dossier(1)]))

        assert result is True
        assert "Demarche_12345_instructeurs" not in server.created_tables

    def test_no_annotation_no_annotations_table(self):
        """démarche sans annotation -> pas de table des annotations"""
        schema = make_schema()
        schema["activeRevision"]["annotationDescriptors"] = []
        server = FakeGristServer(with_demarche_tables=False)

        result, _ = run_pipeline(
            server,
            FakeDemarchesServer([make_dossier(1, annotations=[])]),
            schema=schema,
            parallel=False,
        )

        assert result is True
        assert ANNOTATIONS_TABLE not in server.tables

    def test_avis_table_created_at_first_avis_only(self):
        """pas d'avis -> pas de table avis ; elle apparaît au premier avis"""
        server = FakeGristServer(with_demarche_tables=False)

        run_pipeline(
            server,
            FakeDemarchesServer([make_dossier(1, avis=[])]),
            parallel=False,
        )
        assert AVIS_TABLE not in server.tables

        # Dossier modifié après la première synchro : repris par le delta
        recent = "2099-01-01T00:00:00Z"
        run_pipeline(
            server,
            FakeDemarchesServer(
                [make_dossier(2, dateDerniereModification=recent)]
            ),
            parallel=False,
        )
        assert AVIS_TABLE in server.tables
        assert len(server.rows(AVIS_TABLE)) == 1


def make_member_row(row_id, name):
    """Ligne du bloc répétable « Membres »."""
    return {
        "id": row_id,
        "champs": [
            {
                "__typename": "TextChamp",
                "id": f"champ_{row_id}",
                "champDescriptorId": "desc_nom",
                "label": "Nom",
                "stringValue": name,
            }
        ],
    }


def make_members_block(*rows):
    """Champ répétable « Membres » d'un dossier."""
    return {
        "__typename": "RepetitionChamp",
        "id": "champ_bloc",
        "champDescriptorId": "desc_bloc",
        "label": "Membres",
        "rows": list(rows),
    }


class TestRepetableBlocks:
    """Lignes des blocs répétables, issues de la préparation des dossiers."""

    def _run(self, server, *dossiers, **kwargs):
        return run_pipeline(
            server,
            FakeDemarchesServer(list(dossiers)),
            schema=make_schema_with_repetable_block(),
            **kwargs,
        )

    @pytest.mark.parametrize("parallel", [True, False])
    def test_rows_written(self, parallel):
        """chaque ligne du bloc est écrite dans la table du bloc"""
        server = FakeGristServer(with_demarche_tables=False)

        result, _ = self._run(
            server,
            make_dossier(
                1,
                champs=[
                    make_members_block(
                        make_member_row("l1", "Ada"), make_member_row("l2", "Alan")
                    )
                ],
            ),
            make_dossier(2, champs=[make_members_block(make_member_row("l3", "Grace"))]),
            parallel=parallel,
        )

        assert result is True
        assert sorted(server.column(REPETABLE_TABLE, "nom")) == ["Ada", "Alan", "Grace"]

    def test_existing_table_gets_territory_sub_columns(self):
        """table créée avant les sous-colonnes -> complétée, et remplie à la
        synchro complète sans recréer la ligne"""
        commune = {
            "__typename": "CommuneChamp",
            "id": "champ_commune",
            "champDescriptorId": "desc_commune",
            "label": "Commune",
            "stringValue": "Auch (32000)",
            "commune": {"name": "Auch", "code": "32013", "postalCode": "32000"},
            "departement": {"name": "Gers", "code": "32"},
        }
        schema = make_schema_with_repetable_block()
        schema["activeRevision"]["champDescriptors"][-1]["champDescriptors"].append(
            {
                "__typename": "CommuneChampDescriptor",
                "id": "desc_commune",
                "type": "communes",
                "label": "Commune",
            }
        )
        row = make_member_row("l1", "Ada")
        row["champs"].append(commune)
        server = FakeGristServer(with_demarche_tables=False)
        server.tables[REPETABLE_TABLE] = dict.fromkeys(
            ("dossier_number", "block_id", "block_row_index", "block_row_id")
            + ("nom", "commune"),
            "Text",
        )
        server._insert(
            REPETABLE_TABLE,
            {"dossier_number": 1, "block_row_id": "l1", "commune": "Auch (32013), Gers"},
        )

        result, _ = run_pipeline(
            server,
            FakeDemarchesServer([make_dossier(1, champs=[make_members_block(row)])]),
            schema=schema,
            parallel=False,
        )

        assert result is True
        assert REPETABLE_TABLE not in server.created_tables
        assert server.column(REPETABLE_TABLE, "commune") == ["Auch (32000), Gers"]
        assert server.column(REPETABLE_TABLE, "commune_code_insee") == ["32013"]
        assert server.column(REPETABLE_TABLE, "commune_code_departement") == ["32"]

    def test_emptied_block_purge_requested(self):
        """bloc vidé dans DN -> la suppression de ses lignes est demandée à Grist"""
        server = FakeGristServer(with_demarche_tables=False)
        filled = make_members_block(make_member_row("l1", "Ada"))
        self._run(server, make_dossier(1, champs=[filled]), parallel=False)
        assert len(server.rows(REPETABLE_TABLE)) == 1

        self._run(server, make_dossier(1, champs=[make_members_block()]), parallel=False)

        # Le faux serveur ne connaît pas `records/delete` : seul l'appel est vérifié
        assert (
            server.call_count("POST", f"tables/{REPETABLE_TABLE}/records/delete") == 1
        )

    def test_dossier_flattened_once(self):
        """un dossier n'est mis à plat qu'une fois par synchro"""
        server = FakeGristServer(with_demarche_tables=False)
        block = make_members_block(make_member_row("l1", "Ada"))

        with patch.object(
            pipeline, "dossier_to_flat_data", wraps=pipeline.dossier_to_flat_data
        ) as flatten:
            self._run(server, make_dossier(1, champs=[block]), parallel=False)

        assert flatten.call_count == 1

    def test_unreadable_dossier_does_not_stop_sync(self, capsys):
        """dossier illisible -> lui seul est en échec, ses lignes Grist sont gardées"""
        server = FakeGristServer(with_demarche_tables=False)
        kept = make_members_block(make_member_row("l2", "Alan"))
        self._run(server, make_dossier(2, champs=[kept]), parallel=False)
        capsys.readouterr()

        unreadable_row = {
            "id": "l2",
            "champs": [
                {
                    "__typename": "RNFChamp",
                    "id": "champ_rnf",
                    "champDescriptorId": "desc_nom",
                    "label": "Nom",
                    "stringValue": "",
                    "rnf": {"title": "Fondation", "address": None},
                }
            ],
        }
        result, mocks = self._run(
            server,
            make_dossier(1, champs=[make_members_block(make_member_row("l1", "Ada"))]),
            make_dossier(2, champs=[make_members_block(unreadable_row)]),
            parallel=False,
        )

        assert result is True
        assert sorted(server.column(REPETABLE_TABLE, "nom")) == ["Ada", "Alan"]
        line = next(
            line
            for line in capsys.readouterr().out.splitlines()
            if line.startswith(SYNC_ERRORS_PREFIX)
        )
        errors = json.loads(line[len(SYNC_ERRORS_PREFIX) :])
        assert [error["dossier"] for error in errors["dossiers"]] == ["2"]
        assert errors["general"] == []
        # Le repère n'avance pas : le dossier en échec sera redemandé
        assert mocks.next_dates.modified_dossiers_since is None


class TestHiddenIdColumns:
    """Le masquage passe par `/apply` : `records/delete` n'existe pas.

    Le faux serveur répond 404 sur `records/delete` comme Grist, et n'y supprime
    rien : le masquage ne peut donc aboutir qu'en passant par `/apply`.
    """

    def _server_with_views(self):
        server = FakeGristServer()
        server.seed_view_field(65, "dossier_id", DOSSIERS_TABLE)
        server.seed_view_field(66, "state", DOSSIERS_TABLE)
        server._insert(DOSSIERS_TABLE, {"dossier_id": "abc", "state": "accepte"})
        return server

    def test_hides_id_columns_via_apply(self):
        """Les colonnes `_id` sortent des sections de vue, colonne et données intactes."""
        server = self._server_with_views()

        with grist_transport(server) as client:
            hidden = hide_columns_with_id(client)

        assert hidden == 1
        # La section de vue ne liste plus que le champ métier
        assert server.view_fields() == ["state"]
        # La colonne et sa valeur existent toujours dans le document
        assert "dossier_id" in server.tables[DOSSIERS_TABLE]
        assert server.column(DOSSIERS_TABLE, "dossier_id") == ["abc"]

    def test_hiding_in_one_call_per_direction(self):
        """Une seule lecture SQL et une seule écriture, même avec 3 colonnes."""
        server = self._server_with_views()
        server.seed_view_field(67, "champs_id", CHAMPS_TABLE)
        server.seed_view_field(68, "group_instructeur_id", DOSSIERS_TABLE)

        with grist_transport(server) as client:
            assert hide_columns_with_id(client) == 3

        assert server.call_count("GET", "sql") == 1
        assert server.call_count("POST", "apply") == 1
        assert (
            server.call_count("POST", f"tables/{VIEW_FIELDS_TABLE}/records/delete") == 0
        )
        assert server.view_fields() == ["state"]

    def test_route_records_delete_absente(self):
        """Le 404 de `records/delete` est reproduit, et rien n'est supprimé."""
        server = self._server_with_views()

        with grist_transport(server) as client:
            response = client.delete_records(VIEW_FIELDS_TABLE, [65])

        assert response.status_code == 404
        assert server.view_fields() == ["dossier_id", "state"]
