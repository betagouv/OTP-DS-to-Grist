from unittest.mock import MagicMock, patch

import pytest

from dn.extract import PJ_OCR_VALUE_KEYS, extract_repetable_blocks
from grist.exceptions import GristReadError, GristWriteError
from grist.tables import (
    DELETED_COLUMN_ID,
    DELETION_DATE_COLUMN_ID,
    DELETION_REASON_COLUMN_ID,
    DELETION_STATE_COLUMN_ID,
    PJ_OCR_GRIST_TYPES,
    TERRITORY_SUFFIXES,
    create_columns_from_schema,
    ensure_sync_table_structure,
    upsert_avis_records,
)


class TestEnsureSyncTableStructure:
    """Tests unitaires pour la fonction imbriquée add_missing_columns
    via ensure_sync_table_structure"""

    def setup_method(self):
        self.client = MagicMock()
        self.client.base_url = "https://grist.example.com"
        self.client.doc_id = "doc1"
        self.client.headers = {}
        self.client.list_tables = MagicMock(
            return_value={"tables": [{"id": "Demarche_123_dossiers"}]}
        )
        self.client.create_table = MagicMock(
            return_value={"tables": [{"id": "creee", "columns": []}]}
        )

    def _column_types(self):
        return {
            "dossier": [{"id": "nouveau_col", "type": "Text"}],
            "champs": [{"id": "existant", "type": "Text"}],
            "annotations": [{"id": "dossier_number", "type": "Int"}],
        }

    def test_adds_only_missing_columns(self):
        """seules les colonnes manquantes de la table dossiers sont POSTées"""
        self.client.get_columns.return_value = {"existant": "Text"}
        post_response = MagicMock()
        post_response.status_code = 200
        self.client.add_columns.return_value = post_response
        with patch(
            "grist.tables.get_demandeur_type", return_value="PersonneMorale"
        ) as mock_demandeur:
            result = ensure_sync_table_structure(
                self.client, 123, self._column_types()
            )
        assert result["dossiers"] == "Demarche_123_dossiers"
        self.client.add_columns.assert_called_once()
        assert self.client.add_columns.call_args.args[0] == "Demarche_123_dossiers"
        assert self.client.add_columns.call_args.args[1] == [
            {"id": "nouveau_col", "type": "Text"}
        ]
        mock_demandeur.assert_called_once_with(123)

    def test_add_columns_error_raises(self):
        """ajout de colonnes en échec -> GristWriteError, la synchro s'arrête"""
        self.client.get_columns.return_value = {"existant": "Text"}
        self.client.add_columns.return_value.status_code = 502

        with pytest.raises(GristWriteError):
            ensure_sync_table_structure(self.client, 123, self._column_types())

    def test_get_error_no_post(self):
        """GET en échec -> aucun POST de colonnes"""
        self.client.get_columns.return_value = {}
        with patch("grist.tables.get_demandeur_type", return_value="PersonneMorale"):
            result = ensure_sync_table_structure(
                self.client, 123, self._column_types()
            )
        assert result["dossiers"] == "Demarche_123_dossiers"
        self.client.add_columns.assert_not_called()


RIB_SUFFIXES = ["titulaire", "iban", "bic", "nom_de_la_banque"]

# Sous-colonnes renvoyées par DN selon la nature (libellés et types repris des
# définitions DN : PieceJustificativeTypeDeChamp#columns et locales).
_DN_ADDRESS = [
    ("Code postal (5 chiffres)", "TextColumn"),
    ("Commune", "TextColumn"),
    ("Département", "EnumColumn"),
    ("Région", "EnumColumn"),
]
_DN_OCR_SUBCOLUMNS = {
    "RIB": [
        ("Titulaire", "TextColumn"),
        ("IBAN", "TextColumn"),
        ("BIC", "TextColumn"),
        ("Nom de la Banque", "TextColumn"),
    ],
    "JUSTIFICATIF_DOMICILE": [
        ("Bénéficiaire", "TextColumn"),
        ("Adresse", "TextColumn"),
        ("Date d’émission", "DateColumn"),
        *_DN_ADDRESS,
    ],
    "AVIS_IMPOT": [
        ("Déclarant 1", "TextColumn"),
        ("Déclarant 2", "TextColumn"),
        ("Référence de l’avis", "TextColumn"),
        ("Année des revenus", "IntegerColumn"),
        ("Nombre de parts", "DecimalColumn"),
        ("Revenu fiscal de référence", "IntegerColumn"),
        ("Date de mise en recouvrement", "DateColumn"),
        *_DN_ADDRESS,
    ],
}


def _dn_ocr_columns(label, nature):
    """Sous-colonnes OCR telles que renvoyées par get_pj_ocr_columns"""
    return [
        (f"{label} – {sub_label}", dn_type)
        for sub_label, dn_type in _DN_OCR_SUBCOLUMNS.get(nature, [])
    ]


def _make_pj_schema(label, descriptor_id="desc_pj", pj_ocr_columns=None):
    schema = {
        "title": "Test démarche",
        "activeRevision": {
            "id": "rev_1",
            "champDescriptors": [
                {
                    "__typename": "PieceJustificativeChampDescriptor",
                    "id": descriptor_id,
                    "type": "piece_justificative",
                    "label": label,
                    "description": "",
                    "required": False,
                }
            ],
            "annotationDescriptors": [],
        },
    }
    if pj_ocr_columns is not None:
        schema["pj_ocr_columns"] = pj_ocr_columns
    return schema


def _champ_column_ids(schema):
    column_types, _ = create_columns_from_schema(schema)
    return {col["id"] for col in column_types["champs"]}


class TestCreateColumnsFromSchemaDossier:
    """Colonnes fixes de la table dossiers"""

    def test_colonnes_de_suppression_avec_libelle_et_type(self):
        """Les colonnes de suppression portent leur libellé et leur type dans
        `fields`, seuls lus par Grist, et le type au premier niveau, lu à
        l'écriture des dossiers."""
        column_types, _ = create_columns_from_schema(_make_pj_schema("Pièce"))
        by_id = {col["id"]: col for col in column_types["dossier"]}

        assert {
            column_id: (by_id[column_id]["type"], by_id[column_id]["fields"])
            for column_id in (
                DELETED_COLUMN_ID,
                DELETION_STATE_COLUMN_ID,
                DELETION_DATE_COLUMN_ID,
                DELETION_REASON_COLUMN_ID,
            )
        } == {
            DELETED_COLUMN_ID: (
                "Bool",
                {"type": "Bool", "label": "Dossiers supprimés DN"},
            ),
            DELETION_STATE_COLUMN_ID: (
                "Text",
                {"type": "Text", "label": "État de suppression"},
            ),
            DELETION_DATE_COLUMN_ID: (
                "DateTime",
                {"type": "DateTime", "label": "Date de suppression"},
            ),
            DELETION_REASON_COLUMN_ID: (
                "Text",
                {"type": "Text", "label": "Raison de suppression"},
            ),
        }


class TestCreateColumnsFromSchemaRib:
    """Tests sur la création des sous-colonnes OCR RIB dans create_columns_from_schema"""

    def test_nature_rib_sans_mot_cle_cree_les_sous_colonnes(self):
        """Régression #556 : un RIB libellé sans « rib »/« iban » n'avait aucune colonne"""
        schema = _make_pj_schema(
            "Coordonnées bancaires",
            pj_ocr_columns={"desc_pj": _dn_ocr_columns("Coordonnées bancaires", "RIB")},
        )
        ids = _champ_column_ids(schema)
        assert {f"coordonnees_bancaires_{s}" for s in RIB_SUFFIXES} <= ids
        assert "coordonnees_bancaires" in ids

    def test_pj_sans_ocr_ne_cree_pas_de_sous_colonnes(self):
        """Les colonnes renvoyées par DN font foi sur le libellé"""
        schema = _make_pj_schema("RIB scanné", pj_ocr_columns={"desc_pj": []})
        ids = _champ_column_ids(schema)
        assert ids == {"dossier_number", "champ_id", "rib_scanne"}

    def test_sans_dossier_repli_sur_mot_cle(self):
        """Démarche sans dossier : repli sur le libellé"""
        ids = _champ_column_ids(_make_pj_schema("RIB du demandeur"))
        assert {f"rib_du_demandeur_{s}" for s in RIB_SUFFIXES} <= ids

    def test_sans_dossier_ni_mot_cle_pas_de_sous_colonnes(self):
        ids = _champ_column_ids(_make_pj_schema("Coordonnées bancaires"))
        assert ids == {"dossier_number", "champ_id", "coordonnees_bancaires"}

    def test_colonnes_d_une_autre_pj_ignorees(self):
        """Les colonnes connues pour un autre descripteur ne s'appliquent pas"""
        schema = _make_pj_schema("RIB du demandeur", pj_ocr_columns={"autre_desc": []})
        ids = _champ_column_ids(schema)
        assert {f"rib_du_demandeur_{s}" for s in RIB_SUFFIXES} <= ids


class TestCreateColumnsFromSchemaPjOcr:
    """Tests sur les sous-colonnes OCR des autres natures de pièces justificatives"""

    def _ocr_types(self, label, nature):
        schema = _make_pj_schema(
            label, pj_ocr_columns={"desc_pj": _dn_ocr_columns(label, nature)}
        )
        column_types, _ = create_columns_from_schema(schema)
        return {
            col["id"]: col["fields"]["type"]
            for col in column_types["champs"]
            if col["id"] not in {"dossier_number", "champ_id", "justificatif", "avis"}
        }

    def test_justificatif_domicile(self):
        assert self._ocr_types("Justificatif", "JUSTIFICATIF_DOMICILE") == {
            "justificatif_beneficiaire": "Text",
            "justificatif_adresse": "Text",
            "justificatif_date_d_emission": "Date",
            "justificatif_code_postal_5_chiffres": "Text",
            "justificatif_commune": "Text",
            "justificatif_departement": "Text",
            "justificatif_region": "Text",
        }

    def test_avis_impot(self):
        assert self._ocr_types("Avis", "AVIS_IMPOT") == {
            "avis_declarant_1": "Text",
            "avis_declarant_2": "Text",
            "avis_reference_de_l_avis": "Text",
            "avis_annee_des_revenus": "Int",
            "avis_nombre_de_parts": "Numeric",
            "avis_revenu_fiscal_de_reference": "Int",
            "avis_date_de_mise_en_recouvrement": "Date",
            "avis_code_postal_5_chiffres": "Text",
            "avis_commune": "Text",
            "avis_departement": "Text",
            "avis_region": "Text",
        }

    def test_libelle_affiche_comme_dn(self):
        schema = _make_pj_schema(
            "Avis", pj_ocr_columns={"desc_pj": _dn_ocr_columns("Avis", "AVIS_IMPOT")}
        )
        column_types, _ = create_columns_from_schema(schema)
        labels = {
            col["fields"]["label"] for col in column_types["champs"] if "fields" in col
        }
        assert "Avis – Nombre de parts" in labels

    def test_sans_dossier_pas_de_repli_hors_rib(self):
        """Le repli sur le libellé ne vaut que pour le RIB"""
        ids = _champ_column_ids(_make_pj_schema("Avis d'impôt"))
        assert ids == {"dossier_number", "champ_id", "avis_d_impot"}

    def test_libelles_suivis_depuis_dn(self):
        """Libellé ou nature inconnus du code : repris tels que DN les renvoie"""
        schema = _make_pj_schema(
            "Facture",
            pj_ocr_columns={
                "desc_pj": [
                    ("Facture – Montant TTC", "DecimalColumn"),
                    ("Facture – Échéance", "DateColumn"),
                ]
            },
        )
        column_types, _ = create_columns_from_schema(schema)
        fields = {
            col["id"]: col["fields"]
            for col in column_types["champs"]
            if "fields" in col
        }
        assert fields["facture_montant_ttc"] == {
            "type": "Numeric",
            "label": "Facture – Montant TTC",
        }
        assert fields["facture_echeance"]["type"] == "Date"

    def test_types_non_lus_par_l_extraction_ignores(self):
        """Sous-colonne d'un type que dn.extract ne lit pas -> pas de colonne"""
        schema = _make_pj_schema(
            "Avis", pj_ocr_columns={"desc_pj": [("Avis – Coché", "BooleanColumn")]}
        )
        assert _champ_column_ids(schema) == {"dossier_number", "champ_id", "avis"}

    def test_types_grist_alignes_sur_l_extraction(self):
        """Chaque type lu par dn.extract a un type Grist, et inversement"""
        assert PJ_OCR_GRIST_TYPES.keys() == PJ_OCR_VALUE_KEYS.keys()


def _make_block_pj_schema(pj_ocr_columns=None):
    schema = {
        "title": "Test démarche",
        "activeRevision": {
            "id": "rev_1",
            "champDescriptors": [
                {
                    "__typename": "RepetitionChampDescriptor",
                    "id": "desc_bloc",
                    "type": "repetition",
                    "label": "Foyer",
                    "champDescriptors": [
                        {
                            "__typename": "PieceJustificativeChampDescriptor",
                            "id": "desc_pj",
                            "type": "piece_justificative",
                            "label": "Avis",
                        }
                    ],
                }
            ],
            "annotationDescriptors": [],
        },
    }
    if pj_ocr_columns is not None:
        schema["pj_ocr_columns"] = pj_ocr_columns
    return schema


class TestCreateColumnsFromSchemaPjOcrBlocs:
    """Tests sur les sous-colonnes OCR des pièces justificatives des blocs répétables"""

    def _block_types(self, schema):
        column_types, _ = create_columns_from_schema(schema)
        block = column_types["repetable_blocks"]["foyer"]
        return {col["id"]: col["type"] for col in block["columns"]}

    def test_avis_impot_dans_un_bloc(self):
        types = self._block_types(
            _make_block_pj_schema({"desc_pj": _dn_ocr_columns("Avis", "AVIS_IMPOT")})
        )
        assert types["avis"] == "Text"
        assert types["avis_nombre_de_parts"] == "Numeric"
        assert types["avis_revenu_fiscal_de_reference"] == "Int"
        assert types["avis_date_de_mise_en_recouvrement"] == "Date"
        assert types["avis_region"] == "Text"

    def test_pj_sans_ocr_dans_un_bloc(self):
        types = self._block_types(_make_block_pj_schema({"desc_pj": []}))
        assert not [col for col in types if col.startswith("avis_")]


class TestCreateColumnsFromSchemaTerritories:
    """Tests sur les sous-colonnes des champs territoriaux"""

    def _descriptors(self):
        return [
            {"__typename": f"{typename}Descriptor", "id": label, "label": label}
            for typename, label in [
                ("CommuneChamp", "Commune"),
                ("PaysChamp", "Pays"),
                ("RegionChamp", "Région"),
                ("DepartementChamp", "Département"),
                ("CommuneChamp", "Commune "),
                ("TextChamp", "Pays nom"),
            ]
        ]

    def _block(self, descriptors, family="champDescriptors"):
        block = {
            "__typename": "RepetitionChampDescriptor",
            "id": "desc_bloc",
            "label": "Lieux",
            "champDescriptors": descriptors,
        }
        column_types, _ = create_columns_from_schema({"activeRevision": {family: [block]}})
        return next(iter(column_types["repetable_blocks"].values()))

    @pytest.mark.parametrize("family", ["champDescriptors", "annotationDescriptors"])
    def test_block_has_the_sub_columns_of_the_champs_table(self, family):
        """bloc répétable -> mêmes sous-colonnes et libellés que la table des champs"""
        descriptors = self._descriptors()[:-1]
        champs = create_columns_from_schema(
            {"activeRevision": {"champDescriptors": descriptors}}
        )[0]["champs"]
        expected = {
            col["id"]: col["fields"]
            for col in champs
            if " - " in col.get("fields", {}).get("label", "")
        }
        assert len(expected) == 5 + 2 + 2 + 2 + 5

        columns = self._block(descriptors, family)["columns"]
        assert {col["id"]: col["fields"] for col in columns if "fields" in col} == expected

    def test_existing_block_columns_keep_their_id(self):
        """champ nommé comme une sous-colonne -> il garde sa colonne, la
        sous-colonne est suffixée"""
        block = self._block(self._descriptors())
        assert block["descriptor_columns"]["Pays nom"] == {None: "pays_nom"}
        assert block["descriptor_columns"]["Pays"] == {
            None: "pays",
            "nom": "pays_nom_1",
            "code": "pays_code",
        }

    def test_suffixes_match_extraction(self):
        """chaque sous-colonne créée est remplie par dn.extract, et inversement"""
        territory = {"name": "N", "code": "C", "postalCode": "P"}
        for descriptor_type, suffixes in TERRITORY_SUFFIXES.items():
            typename = descriptor_type.removesuffix("Descriptor")
            objects = dict.fromkeys(
                ("commune", "pays", "region", "departement"), territory
            )
            champ = {"__typename": typename, "id": "c", "label": "L", **objects}
            block = {
                "__typename": "RepetitionChamp",
                "label": "B",
                "rows": [{"id": "r", "champs": [champ]}],
            }
            row = extract_repetable_blocks({"number": 1, "champs": [block]})[0]
            assert tuple(row.fields[0].sub_values) == suffixes


class TestUpsertAvisRecords:
    """Tests unitaires pour upsert_avis_records"""

    TABLE_ID = "Demarche_123_avis"

    def setup_method(self):
        self.client = MagicMock()
        self.client.get_records.return_value.status_code = 200
        self.client.get_records.return_value.json.return_value = {"records": []}
        self.client.post_records.return_value.status_code = 201
        self.client.patch_records.return_value.status_code = 200

    def _mock_existing(self, existing_records):
        self.client.get_records.return_value.status_code = 200
        self.client.get_records.return_value.json.return_value = {
            "records": existing_records
        }

    def test_creates_and_updates_by_avis_id(self):
        """upsert : existants mis à jour, nouveaux créés, indexé par avis_id"""
        existing = [
            {"id": 100, "fields": {"avis_id": 10}},
            {"id": 200, "fields": {"avis_id": 20}},
        ]
        self._mock_existing(existing)

        avis_10 = {"avis_id": 10, "title": "A"}
        avis_30 = {"avis_id": 30, "title": "B"}
        avis_20 = {"avis_id": 20, "title": "C"}

        nb_created, nb_updated = upsert_avis_records(
            self.client, self.TABLE_ID, [avis_10, avis_30, avis_20]
        )

        assert (nb_created, nb_updated) == (1, 2)
        self.client.get_records.assert_called_once_with(self.TABLE_ID)
        self.client.post_records.assert_called_once_with(
            self.TABLE_ID, [{"fields": avis_30}]
        )
        self.client.patch_records.assert_called_once_with(
            self.TABLE_ID,
            [
                {"id": 100, "fields": avis_10},
                {"id": 200, "fields": avis_20},
            ],
        )

    def test_creates_all_when_no_existing(self):
        """aucun existant -> tout en création, pas de PATCH"""
        avis = [{"avis_id": 1}, {"avis_id": 2}]

        nb_created, nb_updated = upsert_avis_records(
            self.client, self.TABLE_ID, avis
        )

        assert (nb_created, nb_updated) == (2, 0)
        self.client.post_records.assert_called_once()
        self.client.patch_records.assert_not_called()

    def test_updates_all_when_all_exist(self):
        """tout existant -> pas de POST, PATCH uniquement"""
        existing = [
            {"id": 100, "fields": {"avis_id": 1}},
            {"id": 200, "fields": {"avis_id": 2}},
        ]
        self._mock_existing(existing)
        avis = [{"avis_id": 1}, {"avis_id": 2}]

        nb_created, nb_updated = upsert_avis_records(
            self.client, self.TABLE_ID, avis
        )

        assert (nb_created, nb_updated) == (0, 2)
        self.client.post_records.assert_not_called()
        self.client.patch_records.assert_called_once()

    def test_get_http_error_raises_without_writing(self):
        """GET en échec -> GristReadError, aucun avis recréé en doublon"""
        self.client.get_records.return_value.status_code = 500
        self.client.get_records.return_value.text = "boom"
        avis = [{"avis_id": 1}]

        with pytest.raises(GristReadError):
            upsert_avis_records(self.client, self.TABLE_ID, avis)

        self.client.post_records.assert_not_called()
        self.client.patch_records.assert_not_called()

    def test_avis_without_avis_id_are_created(self):
        """un avis sans avis_id (entrant) est créé ; un existant sans avis_id n'est pas indexé"""
        existing = [
            {"id": 100, "fields": {"title": "sans id"}},
            {"id": 200, "fields": {"avis_id": 5}},
        ]
        self._mock_existing(existing)
        sans_id = {"title": "nouveau sans id"}
        avis_5 = {"avis_id": 5}

        nb_created, nb_updated = upsert_avis_records(
            self.client, self.TABLE_ID, [sans_id, avis_5]
        )

        assert (nb_created, nb_updated) == (1, 1)
        self.client.post_records.assert_called_once_with(
            self.TABLE_ID, [{"fields": sans_id}]
        )
        self.client.patch_records.assert_called_once_with(
            self.TABLE_ID, [{"id": 200, "fields": avis_5}]
        )

    def test_empty_avis_no_post_no_patch(self):
        """aucun avis -> GET quand même, pas de POST ni PATCH"""
        nb_created, nb_updated = upsert_avis_records(self.client, self.TABLE_ID, [])

        assert (nb_created, nb_updated) == (0, 0)
        self.client.get_records.assert_called_once()
        self.client.post_records.assert_not_called()
        self.client.patch_records.assert_not_called()

    @pytest.mark.parametrize("method", ["post_records", "patch_records"])
    def test_write_http_error_raises(self, method):
        """POST ou PATCH en échec -> GristWriteError, jamais un succès muet"""
        self._mock_existing([{"id": 100, "fields": {"avis_id": 1}}])
        getattr(self.client, method).return_value.status_code = 502

        with pytest.raises(GristWriteError):
            upsert_avis_records(
                self.client, self.TABLE_ID, [{"avis_id": 1}, {"avis_id": 2}]
            )
