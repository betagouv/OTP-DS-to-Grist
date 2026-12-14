import json

import pytest
import requests
from unittest.mock import MagicMock, patch

from utils.timing import clear_timings, get_timings
from dn.exceptions import DemarcheNoAccessError, DnUnavailableError
from dn.client import (
    DEMARCHES_FALLBACK_429_DELAY,
    DEMARCHES_MAX_429_RETRIES,
    DEMARCHES_MAX_RANDOM_DELAY_SECONDS,
    get_clean_demarche_schema,
    get_deleted_dossiers,
    get_demandeur_type,
    get_demarche_groupe_numbers,
    get_demarche_instructeurs,
    get_groups,
    get_pj_ocr_columns,
    get_session_with_retries,
    iter_demarche_dossier_pages,
    iter_filtered_dossier_pages,
    require_demarche_access,
)


def _mock_response(status_code=200, json_data=None, headers=None):
    response = MagicMock()
    response.status_code = status_code
    response.json.return_value = json_data or {}
    response.headers = headers or {}
    if status_code >= 400:
        response.raise_for_status.side_effect = requests.HTTPError(
            f"{status_code} Error"
        )
    return response


def _http_failure_response():
    response = _mock_response(status_code=503)
    response.raise_for_status.side_effect = requests.HTTPError(
        "503 Service Unavailable"
    )
    return response


def _graphql_failure_response():
    return _mock_response(json_data={"errors": [{"message": "Erreur interne"}]})


def _http_response(status_code: int, body: dict | str) -> requests.Response:
    """Réponse HTTP réelle : raise_for_status et json() se comportent comme en production."""
    response = requests.Response()
    response.status_code = status_code
    response._content = (body if isinstance(body, str) else json.dumps(body)).encode()
    return response


class TestRequireDemarcheAccess:
    """Règle d'accès d'un jeton à une démarche : refus ou indisponibilité de DN"""

    @staticmethod
    def _access(post_result, api_token="token", demarche_number="123"):
        with patch("dn.client.requests.Session") as session_class:
            post = session_class.return_value.__enter__.return_value.post
            if isinstance(post_result, Exception):
                post.side_effect = post_result
            else:
                post.return_value = post_result
            return require_demarche_access(api_token, demarche_number), post

    def test_returns_the_demarche(self):
        demarche = {"id": "RD", "number": 123, "title": "Ma démarche"}

        result, post = self._access(
            _http_response(200, {"data": {"demarche": demarche}})
        )

        assert result == demarche
        assert post.call_args.kwargs["json"]["variables"] == {"demarcheNumber": 123}
        assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer token"

    @pytest.mark.parametrize(
        "response,message,detail",
        [
            (
                _http_response(200, {"data": {"demarche": None}}),
                "Démarche 123 non trouvée.",
                None,
            ),
            (
                _http_response(200, {"errors": [{"message": "Unauthorized"}]}),
                "Le jeton API ne permet pas d'accéder à cette démarche "
                "(jeton invalide ou expiré, ou démarche introuvable)",
                "Erreur API: Unauthorized",
            ),
            (
                _http_response(401, {"errors": [{"message": "Token expired"}]}),
                "Le jeton API Démarches numériques est expiré",
                "HTTP 401 - Token expired",
            ),
            (
                _http_response(403, {"errors": [{"message": "Forbidden"}]}),
                "Le jeton API ne permet pas d'accéder à cette démarche "
                "(jeton invalide ou expiré, ou démarche introuvable)",
                "HTTP 403 - Forbidden",
            ),
            (
                _http_response(404, "<html>"),
                "Le jeton API ne permet pas d'accéder à cette démarche "
                "(jeton invalide ou expiré, ou démarche introuvable)",
                "HTTP 404 - <html>",
            ),
        ],
    )
    def test_refusals_are_no_access(self, response, message, detail):
        with pytest.raises(DemarcheNoAccessError) as error:
            self._access(response)

        assert str(error.value) == message
        assert error.value.detail == detail

    @pytest.mark.parametrize(
        "post_result,message",
        [
            (
                requests.Timeout(),
                "Démarches numériques indisponible : délai dépassé",
            ),
            (
                requests.ConnectionError(),
                "Démarches numériques indisponible : connexion impossible",
            ),
            (_http_response(503, "<html>"), "Démarches numériques indisponible (HTTP 503)"),
            (_http_response(429, "<html>"), "Démarches numériques indisponible (HTTP 429)"),
            (
                _http_response(200, "<html>"),
                "Démarches numériques indisponible : connexion impossible",
            ),
            (_http_response(200, {}), "Démarches numériques a renvoyé une réponse inattendue"),
        ],
    )
    def test_dn_failures_are_unavailable(self, post_result, message):
        with pytest.raises(DnUnavailableError) as error:
            self._access(post_result)

        assert str(error.value) == message

    @pytest.mark.parametrize(
        "api_token,demarche_number,message",
        [
            ("token", "", "Numéro de démarche manquant"),
            ("token", "abc", "Numéro de démarche invalide : abc"),
            ("", "123", "Token API non fourni"),
        ],
    )
    def test_incomplete_input_sends_no_request(
        self, api_token, demarche_number, message
    ):
        """Sans jeton, pas de repli sur celui de l'environnement"""
        with patch("dn.client.requests.Session") as session_class:
            with pytest.raises(DemarcheNoAccessError, match=f"^{message}$"):
                require_demarche_access(api_token, demarche_number)

        session_class.assert_not_called()


class TestGetGroups:
    """Tests pour get_groups"""

    def test_missing_api_token_returns_empty(self):
        """Token manquant → retourne []"""
        assert get_groups(None, "123") == []
        assert get_groups("", "123") == []

    def test_missing_demarche_number_returns_empty(self):
        """Numéro de démarche manquant → retourne []"""
        assert get_groups("token", None) == []
        assert get_groups("token", "") == []

    @patch("dn.client.get_session_with_retries")
    def test_success_returns_groups(self, mock_session_factory):
        """Appel réussi → retourne liste de tuples (number, label)"""
        mock_response = _mock_response(
            json_data={
                "data": {
                    "demarche": {
                        "groupeInstructeurs": [
                            {"number": 1, "label": "Groupe A"},
                            {"number": 2, "label": "Groupe B"},
                        ]
                    }
                }
            }
        )
        mock_session = MagicMock()
        mock_session.post.return_value = mock_response
        mock_session_factory.return_value = mock_session

        result = get_groups("token123", "456")

        assert result == [(1, "Groupe A"), (2, "Groupe B")]
        mock_session.post.assert_called_once()

    @patch("dn.client.get_session_with_retries")
    def test_api_error_status_returns_empty(self, mock_session_factory):
        """Statut HTTP != 200 → retourne []"""
        mock_response = _mock_response(status_code=401)
        mock_session = MagicMock()
        mock_session.post.return_value = mock_response
        mock_session_factory.return_value = mock_session

        assert get_groups("token", "123") == []

    @patch("dn.client.get_session_with_retries")
    def test_graphql_errors_returns_empty(self, mock_session_factory):
        """Erreurs GraphQL dans la réponse → retourne []"""
        mock_response = _mock_response(json_data={"errors": [{"message": "Unauthorized"}]})
        mock_session = MagicMock()
        mock_session.post.return_value = mock_response
        mock_session_factory.return_value = mock_session

        assert get_groups("token", "123") == []

    @patch("dn.client.get_session_with_retries")
    def test_empty_demarche_returns_empty(self, mock_session_factory):
        """Démarche sans groupe instructeur → retourne []"""
        mock_response = _mock_response(
            json_data={"data": {"demarche": {"groupeInstructeurs": []}}}
        )
        mock_session = MagicMock()
        mock_session.post.return_value = mock_response
        mock_session_factory.return_value = mock_session

        assert get_groups("token", "123") == []

    @patch("dn.client.get_session_with_retries", side_effect=Exception("Network error"))
    def test_exception_returns_empty(self, mock_session_factory):
        """Exception quelconque → retourne []"""
        assert get_groups("token", "123") == []

    @patch("dn.client.get_session_with_retries")
    def test_graphql_errors_are_logged(self, mock_session_factory, capsys):
        """Erreurs GraphQL → les messages sont loggés (concis, sans le dict brut)"""
        mock_response = _mock_response(json_data={"errors": [{"message": "Unauthorized"}]})
        mock_session = MagicMock()
        mock_session.post.return_value = mock_response
        mock_session_factory.return_value = mock_session

        get_groups("token", "123")

        output = capsys.readouterr().out
        assert "Unauthorized" in output
        assert "{'message'" not in output

    @patch("dn.client.get_session_with_retries", side_effect=Exception("Network error"))
    def test_exception_is_logged(self, mock_session_factory, capsys):
        """Exception → l'erreur est loggée avant de retourner []"""
        get_groups("token", "123")

        assert "Network error" in capsys.readouterr().out

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "global-token")
    def test_request_uses_given_token_and_timeout(self, mock_session_factory):
        """La requête porte le token de la configuration, pas le token global."""
        session = MagicMock()
        session.post.return_value = _mock_response(
            json_data={"data": {"demarche": {"groupeInstructeurs": []}}}
        )
        mock_session_factory.return_value = session

        get_groups("token123", "456")

        kwargs = session.post.call_args.kwargs
        assert kwargs["headers"]["Authorization"] == "Bearer token123"
        assert kwargs["json"]["variables"] == {"demarcheNumber": 456}
        assert kwargs["timeout"] == 10

    @patch("dn.client.get_session_with_retries")
    def test_http_failure_is_logged(self, mock_session_factory, capsys):
        """Une erreur HTTP est loggée avant de retourner []."""
        session = MagicMock()
        session.post.return_value = _mock_response(status_code=401)
        mock_session_factory.return_value = session

        assert get_groups("token", "123") == []
        assert "401" in capsys.readouterr().out


@patch("dn.client.API_TOKEN", "test-token")
class TestGetDemarcheInstructeurs:
    """Tests pour get_demarche_instructeurs."""

    def _mock_session(self, status_code=200, json_data=None):
        response = MagicMock()
        response.status_code = status_code
        response.json.return_value = json_data or {}
        session = MagicMock()
        session.post.return_value = response
        return session

    @patch("dn.client.API_TOKEN", "test-token")
    @patch("dn.client.get_session_with_retries")
    def test_one_record_per_instructeur_and_groupe(self, mock_session_factory):
        """Chaque instructeur de chaque groupe donne une ligne portant son groupe."""
        mock_session_factory.return_value = self._mock_session(
            json_data={
                "data": {
                    "demarche": {
                        "groupeInstructeurs": [
                            {
                                "id": "G1",
                                "number": 1,
                                "label": "Groupe 1",
                                "instructeurs": [
                                    {"id": "I1", "email": "a@test.fr"},
                                    {"id": "I2", "email": "b@test.fr"},
                                ],
                            },
                            {
                                "id": "G2",
                                "number": 2,
                                "label": "Groupe 2",
                                "instructeurs": [{"id": "I1", "email": "a@test.fr"}],
                            },
                            {
                                "id": "G3",
                                "number": 3,
                                "label": "Vide",
                                "instructeurs": [],
                            },
                        ]
                    }
                }
            }
        )

        result = get_demarche_instructeurs(42)

        assert result == [
            {
                "groupe_instructeur_id": "G1",
                "groupe_instructeur_number": 1,
                "groupe_instructeur_label": "Groupe 1",
                "instructeur_id": "I1",
                "instructeur_email": "a@test.fr",
            },
            {
                "groupe_instructeur_id": "G1",
                "groupe_instructeur_number": 1,
                "groupe_instructeur_label": "Groupe 1",
                "instructeur_id": "I2",
                "instructeur_email": "b@test.fr",
            },
            {
                "groupe_instructeur_id": "G2",
                "groupe_instructeur_number": 2,
                "groupe_instructeur_label": "Groupe 2",
                "instructeur_id": "I1",
                "instructeur_email": "a@test.fr",
            },
        ]

    @patch("dn.client.API_TOKEN", "test-token")
    @patch("dn.client.get_session_with_retries")
    def test_request_uses_token_and_demarche_number(self, mock_session_factory):
        """La requête porte le token et le numéro de démarche."""
        session = self._mock_session(json_data={"data": {"demarche": {}}})
        mock_session_factory.return_value = session

        get_demarche_instructeurs(42)

        kwargs = session.post.call_args.kwargs
        assert kwargs["json"]["variables"] == {"demarcheNumber": 42}
        assert kwargs["headers"]["Authorization"] == "Bearer test-token"

    @patch("dn.client.get_session_with_retries")
    def test_http_failure_is_not_mistaken_for_no_instructeur(
        self, mock_session_factory
    ):
        """Une panne de l'API lève une exception au lieu de ressembler à une démarche sans instructeur."""
        session = MagicMock()
        session.post.return_value = _http_failure_response()
        mock_session_factory.return_value = session

        with pytest.raises(requests.HTTPError):
            get_demarche_instructeurs(42)

    @pytest.mark.parametrize(
        "error_message", ["Erreur interne", "Dossier masqué par les permissions"]
    )
    @patch("dn.client.get_session_with_retries")
    def test_graphql_failure_with_partial_data_raises(
        self, mock_session_factory, error_message
    ):
        """Une liste incomplète n'est pas transmise : elle ferait supprimer des instructeurs."""
        mock_session_factory.return_value = self._mock_session(
            json_data={
                "data": {
                    "demarche": {
                        "groupeInstructeurs": [
                            {
                                "id": "g1",
                                "number": 1,
                                "label": "Groupe 1",
                                "instructeurs": [{"id": "i1", "email": "a@b.fr"}],
                            }
                        ]
                    }
                },
                "errors": [{"message": error_message}],
            }
        )

        with pytest.raises(Exception) as error:
            get_demarche_instructeurs(42)

        assert error_message in (error.value.detail or "")

    @patch("dn.client.get_session_with_retries")
    def test_missing_token_raises_without_request(self, mock_session_factory):
        """Sans token, aucune requête n'est envoyée."""
        session = self._mock_session()
        mock_session_factory.return_value = session

        with patch("dn.client.API_TOKEN", ""), pytest.raises(ValueError):
            get_demarche_instructeurs(42)

        session.post.assert_not_called()

    @patch("dn.client.get_session_with_retries")
    def test_demarche_without_groupe_returns_empty(self, mock_session_factory):
        """Une démarche sans groupe instructeur donne une liste vide."""
        mock_session_factory.return_value = self._mock_session(
            json_data={"data": {"demarche": {"groupeInstructeurs": []}}}
        )

        assert get_demarche_instructeurs(42) == []

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_network_failure_raises(self, mock_session_factory):
        """Une panne réseau remonte à l'appelant."""
        session = self._mock_session()
        session.post.side_effect = requests.ConnectionError("réseau coupé")
        mock_session_factory.return_value = session

        with pytest.raises(requests.ConnectionError):
            get_demarche_instructeurs(42)

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_graphql_failure_without_data_raises(self, mock_session_factory):
        """Une erreur GraphQL sans données remonte à l'appelant."""
        mock_session_factory.return_value = self._mock_session(
            json_data={"data": None, "errors": [{"message": "Erreur interne"}]}
        )

        with pytest.raises(Exception):
            get_demarche_instructeurs(42)


@patch("dn.client.API_TOKEN", "test-token")
class TestGetPjOcrColumns:
    """Tests pour get_pj_ocr_columns"""

    @staticmethod
    def _session(mock_session_factory, response):
        session = MagicMock()
        session.post.return_value = response
        mock_session_factory.return_value = session
        return session

    @staticmethod
    def _response(dossiers_champs):
        return _mock_response(
            json_data={
                "data": {
                    "demarche": {
                        "dossiers": {
                            "nodes": [{"champs": champs} for champs in dossiers_champs]
                        }
                    }
                }
            }
        )

    @patch("dn.client.get_session_with_retries")
    def test_colonnes_des_pj_hors_fichiers(self, mock_session_factory):
        """Libellés et types DN, colonne des fichiers et champs non-PJ ignorés,
        PJ sans OCR -> liste vide"""
        response = self._response(
            [
                [
                    {
                        "__typename": "PieceJustificativeChamp",
                        "champDescriptorId": "pj_rib",
                        "columns": [
                            {"__typename": "AttachmentsColumn", "label": "RIB"},
                            {"__typename": "TextColumn", "label": "RIB – IBAN"},
                        ],
                    },
                    {"__typename": "TextChamp", "champDescriptorId": "txt"},
                ],
                [
                    {
                        "__typename": "PieceJustificativeChamp",
                        "champDescriptorId": "pj_autre",
                        "columns": [{"__typename": "AttachmentsColumn", "label": "PJ"}],
                    }
                ],
            ]
        )
        session = self._session(mock_session_factory, response)

        assert get_pj_ocr_columns(123) == {
            "pj_rib": [("RIB – IBAN", "TextColumn")],
            "pj_autre": [],
        }
        variables = session.post.call_args.kwargs["json"]["variables"]
        assert variables["demarcheNumber"] == 123

    @patch("dn.client.get_session_with_retries")
    def test_colonnes_des_blocs_repetables(self, mock_session_factory):
        """PJ situées dans les lignes d'un bloc répétable"""
        response = self._response(
            [
                [
                    {
                        "__typename": "RepetitionChamp",
                        "champDescriptorId": "bloc",
                        "rows": [
                            {"champs": []},
                            {
                                "champs": [
                                    {
                                        "__typename": "PieceJustificativeChamp",
                                        "champDescriptorId": "pj_avis",
                                        "columns": [
                                            {
                                                "__typename": "DecimalColumn",
                                                "label": "Avis – Nombre de parts",
                                            }
                                        ],
                                    }
                                ]
                            },
                        ],
                    }
                ]
            ]
        )
        self._session(mock_session_factory, response)

        assert get_pj_ocr_columns(123) == {
            "pj_avis": [("Avis – Nombre de parts", "DecimalColumn")]
        }

    @patch("dn.client.get_session_with_retries")
    def test_liste_non_vide_conservee_entre_dossiers(self, mock_session_factory):
        """Une liste vide sur un dossier n'écrase pas celle d'un autre dossier"""
        pj = {"__typename": "PieceJustificativeChamp", "champDescriptorId": "pj"}
        response = self._response(
            [
                [{**pj, "columns": [{"__typename": "TextColumn", "label": "PJ – A"}]}],
                [{**pj, "columns": []}],
            ]
        )
        self._session(mock_session_factory, response)

        assert get_pj_ocr_columns(123) == {"pj": [("PJ – A", "TextColumn")]}

    @patch("dn.client.get_session_with_retries")
    def test_aucun_dossier_retourne_vide(self, mock_session_factory):
        self._session(mock_session_factory, self._response([]))
        assert get_pj_ocr_columns(123) == {}

    @patch("dn.client.get_session_with_retries")
    def test_statut_http_en_erreur_retourne_vide(self, mock_session_factory, capsys):
        self._session(mock_session_factory, _mock_response(status_code=500))
        assert get_pj_ocr_columns(123) == {}
        assert "500" in capsys.readouterr().out

    @patch("dn.client.get_session_with_retries")
    def test_erreurs_graphql_retourne_vide(self, mock_session_factory, capsys):
        response = _mock_response(json_data={"errors": [{"message": "Boom"}]})
        self._session(mock_session_factory, response)
        assert get_pj_ocr_columns(123) == {}
        assert "Boom" in capsys.readouterr().out

    @patch("dn.client.get_session_with_retries", side_effect=Exception("Network"))
    def test_exception_retourne_vide(self, mock_session_factory, capsys):
        assert get_pj_ocr_columns(123) == {}
        assert "Network" in capsys.readouterr().out

    @patch("dn.client.get_session_with_retries")
    def test_requete_limitee_a_30_secondes(self, mock_session_factory):
        session = self._session(mock_session_factory, self._response([]))

        get_pj_ocr_columns(123)

        assert session.post.call_args.kwargs["timeout"] == 30

    @patch("dn.client.get_session_with_retries")
    def test_sans_token_retourne_vide_et_logue(self, mock_session_factory, capsys):
        self._session(mock_session_factory, _mock_response(status_code=401))

        with patch("dn.client.API_TOKEN", ""):
            assert get_pj_ocr_columns(123) == {}

        assert "ERREUR" in capsys.readouterr().out


class TestGetSessionWithRetries:
    """Tests pour get_session_with_retries (singleton)"""

    @patch("dn.client.build_rate_limited_session")
    def test_reuses_same_session(self, mock_builder):
        """La session est un singleton : deux appels → même objet"""
        mock_builder.return_value = MagicMock()
        with patch("dn.client._session", None):
            session1 = get_session_with_retries()
            session2 = get_session_with_retries()

        assert session1 is session2
        assert mock_builder.call_count == 1

    @patch("dn.client.build_rate_limited_session")
    def test_calls_builder_with_dn_rate_limits(self, mock_builder):
        """La session est construite avec les limites 429 de DN"""
        with patch("dn.client._session", None):
            get_session_with_retries()

        mock_builder.assert_called_once_with(
            max_retries=DEMARCHES_MAX_429_RETRIES,
            fallback_delay=DEMARCHES_FALLBACK_429_DELAY,
            max_random_delay=DEMARCHES_MAX_RANDOM_DELAY_SECONDS,
        )


class TestGetDeletedDossiers:
    """Tests pour get_deleted_dossiers"""

    @patch("dn.client.API_TOKEN", "")
    def test_missing_token_raises_value_error(self):
        """Token API non configuré → ValueError"""
        with pytest.raises(ValueError):
            get_deleted_dossiers(7)

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_merges_deleted_and_pending(self, mock_session_factory):
        """Réunit deletedDossiers (définitifs) et pendingDeletedDossiers (corbeille)"""
        deleted_resp = {
            "data": {
                "demarche": {
                    "deletedDossiers": {
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                        "nodes": [{"number": 1, "state": "supprime"}],
                    }
                }
            }
        }
        pending_resp = {
            "data": {
                "demarche": {
                    "pendingDeletedDossiers": {
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                        "nodes": [{"number": 2, "state": "en_construction"}],
                    }
                }
            }
        }
        mock_session = MagicMock()
        mock_session.post.side_effect = [
            _mock_response(json_data=deleted_resp),
            _mock_response(json_data=pending_resp),
        ]
        mock_session_factory.return_value = mock_session

        result = get_deleted_dossiers(7)

        assert [(d["number"], d["definitive"]) for d in result] == [
            (1, True),
            (2, False),
        ]
        assert mock_session.post.call_count == 2

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_deleted_pagination(self, mock_session_factory):
        """Pagination sur deletedDossiers puis pendingDeletedDossiers"""
        deleted_p1 = {
            "data": {
                "demarche": {
                    "deletedDossiers": {
                        "pageInfo": {"hasNextPage": True, "endCursor": "cur1"},
                        "nodes": [{"number": 1}],
                    }
                }
            }
        }
        deleted_p2 = {
            "data": {
                "demarche": {
                    "deletedDossiers": {
                        "pageInfo": {"hasNextPage": False, "endCursor": "cur2"},
                        "nodes": [{"number": 2}],
                    }
                }
            }
        }
        pending_resp = {
            "data": {
                "demarche": {
                    "pendingDeletedDossiers": {
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                        "nodes": [{"number": 3}],
                    }
                }
            }
        }
        mock_session = MagicMock()
        mock_session.post.side_effect = [
            _mock_response(json_data=deleted_p1),
            _mock_response(json_data=deleted_p2),
            _mock_response(json_data=pending_resp),
        ]
        mock_session_factory.return_value = mock_session

        result = get_deleted_dossiers(7)

        assert [d["number"] for d in result] == [1, 2, 3]
        assert mock_session.post.call_count == 3

    @staticmethod
    def _page(connection, numbers=(), has_next_page=False, end_cursor=None):
        return _mock_response(
            json_data={
                "data": {
                    "demarche": {
                        connection: {
                            "pageInfo": {
                                "hasNextPage": has_next_page,
                                "endCursor": end_cursor,
                            },
                            "nodes": [{"number": number} for number in numbers],
                        }
                    }
                }
            }
        )

    def _responses_failing_on(self, failing_connection, failure):
        """Réponses successives, dont seule la connexion donnée échoue."""
        if failing_connection == "deletedDossiers":
            return [failure]
        return [self._page("deletedDossiers"), failure]

    @pytest.mark.parametrize(
        "failing_connection", ["deletedDossiers", "pendingDeletedDossiers"]
    )
    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_http_failure_raises(self, mock_session_factory, failing_connection):
        """Une erreur HTTP sur l'une des deux connexions remonte à l'appelant."""
        session = MagicMock()
        session.post.side_effect = self._responses_failing_on(
            failing_connection, _http_failure_response()
        )
        mock_session_factory.return_value = session

        with pytest.raises(requests.HTTPError):
            get_deleted_dossiers(7)

    @pytest.mark.parametrize(
        "failing_connection", ["deletedDossiers", "pendingDeletedDossiers"]
    )
    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_graphql_errors_raise(self, mock_session_factory, failing_connection):
        """Une erreur GraphQL sur l'une des deux connexions remonte à l'appelant."""
        session = MagicMock()
        session.post.side_effect = self._responses_failing_on(
            failing_connection, _graphql_failure_response()
        )
        mock_session_factory.return_value = session

        with pytest.raises(Exception) as error:
            get_deleted_dossiers(7)

        assert "Erreur interne" in (error.value.detail or "")

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_pending_pagination(self, mock_session_factory):
        """Toutes les pages des suppressions en attente sont parcourues."""
        session = MagicMock()
        session.post.side_effect = [
            self._page("deletedDossiers"),
            self._page(
                "pendingDeletedDossiers", [1], has_next_page=True, end_cursor="cur1"
            ),
            self._page("pendingDeletedDossiers", [2]),
        ]
        mock_session_factory.return_value = session

        result = get_deleted_dossiers(7)

        assert [dossier["number"] for dossier in result] == [1, 2]
        assert session.post.call_args.kwargs["json"]["variables"]["after"] == "cur1"

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_deleted_since_only_limits_confirmed_deletions(self, mock_session_factory):
        """deleted_since ne s'applique qu'aux suppressions confirmées."""
        session = MagicMock()
        session.post.side_effect = [
            self._page("deletedDossiers", [1], has_next_page=True, end_cursor="cur1"),
            self._page("deletedDossiers", [2]),
            self._page("pendingDeletedDossiers", [3]),
        ]
        mock_session_factory.return_value = session

        get_deleted_dossiers(7, deleted_since="2024-01-01T00:00:00Z")

        confirmed = {
            "demarcheNumber": 7,
            "first": 100,
            "since": "2024-01-01T00:00:00Z",
        }
        assert [
            appel.kwargs["json"]["variables"] for appel in session.post.call_args_list
        ] == [
            {**confirmed, "after": None},
            {**confirmed, "after": "cur1"},
            {"demarcheNumber": 7, "first": 100, "after": None},
        ]

    @pytest.mark.parametrize("deleted_since", [None, ""])
    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_without_deleted_since_all_deletions_are_requested(
        self, mock_session_factory, deleted_since
    ):
        """Sans repère (absent ou vide), aucune borne n'est envoyée à DN."""
        session = MagicMock()
        session.post.side_effect = [
            self._page("deletedDossiers"),
            self._page("pendingDeletedDossiers"),
        ]
        mock_session_factory.return_value = session

        get_deleted_dossiers(7, deleted_since=deleted_since)

        first_call = session.post.call_args_list[0]
        assert first_call.kwargs["json"]["variables"]["since"] is None


def _dossier(number, **champs):
    """Dossier détaillé minimal, tel que renvoyé par la connexion paginée."""
    dossier = {
        "number": number,
        "state": "instruite",
        "dateDepot": "2024-01-01T00:00:00+01:00",
        "dateDerniereModification": "2024-02-01T00:00:00+01:00",
        "motivation": "because",
        "usager": {"email": "usager@example.com"},
        "champs": [],
        "annotations": [],
    }
    dossier.update(champs)
    return dossier


def _page(nodes, has_next_page=False, end_cursor=None, errors=None):
    payload = {
        "data": {
            "demarche": {
                "dossiers": {
                    "pageInfo": {
                        "hasNextPage": has_next_page,
                        "endCursor": end_cursor,
                    },
                    "nodes": nodes,
                }
            }
        }
    }
    if errors is not None:
        payload["errors"] = errors
    return _mock_response(json_data=payload)


class TestIterDemarcheDossierPages:
    """Tests pour iter_demarche_dossier_pages (pagination des dossiers détaillés)"""

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_missing_token_raises(self, _mock_session):
        """Token manquant → ValueError, aucune requête"""
        with patch("dn.client.API_TOKEN", ""):
            with pytest.raises(ValueError):
                list(iter_demarche_dossier_pages(123))
        _mock_session.assert_not_called()

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_yields_dossiers_page_by_page(self, mock_session):
        """Chaque page est rendue dès sa réception, avec le curseur de la page suivante"""
        session = MagicMock()
        session.post.side_effect = [
            _page([_dossier(1), _dossier(2)], has_next_page=True, end_cursor="c1"),
            _page([_dossier(3)], has_next_page=False, end_cursor="c2"),
        ]
        mock_session.return_value = session

        pages = list(iter_demarche_dossier_pages(123))

        assert [[dossier["number"] for dossier in page] for page in pages] == [
            [1, 2],
            [3],
        ]
        curseurs = [
            appel.kwargs["json"]["variables"]["afterCursor"]
            for appel in session.post.call_args_list
        ]
        assert curseurs == [None, "c1"]

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_query_requests_detailed_dossiers(self, mock_session):
        """La page est détaillée (champs, annotations, avis), sans filtre serveur"""
        session = MagicMock()
        session.post.return_value = _page([_dossier(1)])
        mock_session.return_value = session

        list(iter_demarche_dossier_pages(123))

        variables = session.post.call_args.kwargs["json"]["variables"]
        query = session.post.call_args.kwargs["json"]["query"]
        assert variables["includeChamps"] is True
        assert variables["includeAnotations"] is True
        assert variables["includeAvis"] is True
        assert "champs" in query and "annotations" in query
        assert "apiFilters" not in query

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_page_size_is_capped(self, mock_session):
        """La taille de page est transmise, bornée au maximum DN"""
        session = MagicMock()
        session.post.return_value = _page([_dossier(1)])
        mock_session.return_value = session

        list(iter_demarche_dossier_pages(123, page_size=500))

        assert session.post.call_args.kwargs["json"]["variables"]["first"] == 100

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_updated_since_is_transmitted(self, mock_session):
        """Le repère de reprise est transmis à l'API"""
        session = MagicMock()
        session.post.return_value = _page([_dossier(1)])
        mock_session.return_value = session

        list(iter_demarche_dossier_pages(123, updated_since="2024-06-01T00:00:00Z"))

        variables = session.post.call_args.kwargs["json"]["variables"]
        assert variables["updatedSince"] == "2024-06-01T00:00:00Z"

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_injected_session_is_used(self, mock_session):
        """La session injectée est utilisée telle quelle (pas de session globale)"""
        session = MagicMock()
        session.post.return_value = _page([_dossier(1)])

        list(iter_demarche_dossier_pages(123, session=session))

        session.post.assert_called_once()
        mock_session.assert_not_called()

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_display_only_champs_are_filtered(self, mock_session):
        """En-têtes de section et explications retirés des champs et annotations"""
        session = MagicMock()
        session.post.return_value = _page(
            [
                _dossier(
                    1,
                    champs=[
                        {"__typename": "TextChamp", "id": "c1"},
                        {"__typename": "HeaderSectionChamp", "id": "c2"},
                        {"__typename": "ExplicationChamp", "id": "c3"},
                    ],
                    annotations=[
                        {"__typename": "TextChamp", "id": "a1"},
                        {"__typename": "ExplicationChamp", "id": "a2"},
                    ],
                )
            ]
        )
        mock_session.return_value = session

        page = next(iter_demarche_dossier_pages(123))

        assert [champ["id"] for champ in page[0]["champs"]] == ["c1"]
        assert [annotation["id"] for annotation in page[0]["annotations"]] == ["a1"]

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    @patch("dn.client.log")
    def test_permission_errors_are_ignored(self, mock_log, mock_session):
        """Les dossiers masqués par les permissions n'interrompent pas la pagination"""
        session = MagicMock()
        session.post.side_effect = [
            _page(
                [_dossier(1)],
                has_next_page=True,
                end_cursor="c1",
                errors=[{"message": "Dossier 2 hidden due to permissions"}],
            ),
            _page([_dossier(3)], has_next_page=False, end_cursor="c2"),
        ]
        mock_session.return_value = session

        pages = list(iter_demarche_dossier_pages(123))

        assert [[dossier["number"] for dossier in page] for page in pages] == [[1], [3]]
        # Le dossier masqué est nommé dans les logs, sinon il disparaît sans trace
        messages = " ".join(str(call.args[0]) for call in mock_log.call_args_list)
        assert "Dossier 2 hidden due to permissions" in messages

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_non_permission_errors_raise(self, mock_session):
        """Une autre erreur GraphQL interrompt la pagination"""
        session = MagicMock()
        session.post.return_value = _mock_response(
            json_data={
                "data": {"demarche": None},
                "errors": [{"message": "Erreur interne du serveur"}],
            }
        )
        mock_session.return_value = session

        with pytest.raises(Exception) as error:
            list(iter_demarche_dossier_pages(123))

        assert "Erreur interne" in (error.value.detail or "")

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_inaccessible_demarche_yields_nothing(self, mock_session):
        """Démarche inaccessible (null) → aucune page, pas d'erreur"""
        session = MagicMock()
        session.post.return_value = _mock_response(json_data={"data": {"demarche": None}})
        mock_session.return_value = session

        assert list(iter_demarche_dossier_pages(123)) == []

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_single_page_stops_pagination(self, mock_session):
        """hasNextPage à false → une seule requête"""
        session = MagicMock()
        session.post.return_value = _page([_dossier(1)], has_next_page=False)
        mock_session.return_value = session

        assert len(list(iter_demarche_dossier_pages(123))) == 1
        session.post.assert_called_once()

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_empty_page_does_not_loop_forever(self, mock_session):
        """Page vide et curseur immobile → arrêt sans boucle infinie"""
        session = MagicMock()
        session.post.return_value = _page([], has_next_page=True, end_cursor=None)
        mock_session.return_value = session

        assert list(iter_demarche_dossier_pages(123)) == []
        assert session.post.call_count == 1

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_each_page_is_timed(self, mock_session):
        """Chaque requête de page alimente le résumé [API]"""
        session = MagicMock()
        session.post.side_effect = [
            _page([_dossier(1)], has_next_page=True, end_cursor="c1"),
            _page([_dossier(2)], has_next_page=False),
        ]
        mock_session.return_value = session

        clear_timings()
        try:
            list(iter_demarche_dossier_pages(123))
            pages = [
                t for t in get_timings() if t["function"] == "get_dossier_per_page"
            ]
        finally:
            clear_timings()

        assert [t["service"] for t in pages] == ["ds", "ds"]

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_without_server_filters_queries_demarche(self, mock_session):
        """Sans filtre serveur : racine démarche, statut et date de dépôt à null"""
        session = MagicMock()
        session.post.return_value = _page([_dossier(1)])
        mock_session.return_value = session

        list(iter_demarche_dossier_pages(123))

        query = session.post.call_args.kwargs["json"]["query"]
        variables = session.post.call_args.kwargs["json"]["variables"]
        assert "demarche(number: $demarcheNumber)" in query
        assert "groupeInstructeur(number:" not in query
        assert variables["demarcheNumber"] == 123
        assert "groupeNumber" not in variables
        assert variables["state"] is None
        assert variables["createdSince"] is None

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_groupe_number_queries_groupe_instructeur(self, mock_session):
        """Avec un groupe : racine groupeInstructeur, pagination lue sous cette racine"""
        session = MagicMock()
        session.post.side_effect = [
            _groupe_page([_dossier(1)], has_next_page=True, end_cursor="c1"),
            _groupe_page([_dossier(2)], has_next_page=False),
        ]
        mock_session.return_value = session

        pages = list(iter_demarche_dossier_pages(123, groupe_number=120382))

        assert [[dossier["number"] for dossier in page] for page in pages] == [[1], [2]]
        first_call = session.post.call_args_list[0].kwargs["json"]
        assert "groupeInstructeur(number: $groupeNumber)" in first_call["query"]
        assert "demarche(number:" not in first_call["query"]
        assert "champs" in first_call["query"] and "annotations" in first_call["query"]
        assert first_call["variables"]["groupeNumber"] == 120382
        assert "demarcheNumber" not in first_call["variables"]
        curseurs = [
            appel.kwargs["json"]["variables"]["afterCursor"]
            for appel in session.post.call_args_list
        ]
        assert curseurs == [None, "c1"]

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_state_and_created_since_are_transmitted(self, mock_session):
        """Le statut et la borne de dépôt sont transmis tels quels à l'API"""
        session = MagicMock()
        session.post.return_value = _page([_dossier(1)])
        mock_session.return_value = session

        list(
            iter_demarche_dossier_pages(
                123, state="en_instruction", created_since="2025-12-31T00:00:00Z"
            )
        )

        variables = session.post.call_args.kwargs["json"]["variables"]
        assert variables["state"] == "en_instruction"
        assert variables["createdSince"] == "2025-12-31T00:00:00Z"

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_inaccessible_groupe_yields_nothing(self, mock_session):
        """Groupe inaccessible (null) → aucune page, pas d'erreur"""
        session = MagicMock()
        session.post.return_value = _mock_response(
            json_data={"data": {"groupeInstructeur": None}}
        )
        mock_session.return_value = session

        assert list(iter_demarche_dossier_pages(123, groupe_number=1)) == []


def _groupe_page(nodes, has_next_page=False, end_cursor=None):
    payload = {
        "data": {
            "groupeInstructeur": {
                "dossiers": {
                    "pageInfo": {
                        "hasNextPage": has_next_page,
                        "endCursor": end_cursor,
                    },
                    "nodes": nodes,
                }
            }
        }
    }
    return _mock_response(json_data=payload)


def _groupes_response(numbers):
    groupes = [{"number": number} for number in numbers]
    return _mock_response(
        json_data={"data": {"demarche": {"groupeInstructeurs": groupes}}}
    )


def _sent_variables(session):
    return [appel.kwargs["json"]["variables"] for appel in session.post.call_args_list]


def _sent_queries(session):
    return [appel.kwargs["json"]["query"] for appel in session.post.call_args_list]


def _numbers(pages):
    return [[dossier["number"] for dossier in page] for page in pages]


class TestIterFilteredDossierPages:
    """Tests pour iter_filtered_dossier_pages (une pagination par couple groupe/statut)"""

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_without_filters_paginates_demarche_once(self, mock_session):
        """Ni groupe ni statut → une seule pagination sur la démarche"""
        session = MagicMock()
        session.post.side_effect = [
            _page([_dossier(1)], has_next_page=True, end_cursor="c1"),
            _page([_dossier(2)]),
        ]
        mock_session.return_value = session

        pages = list(iter_filtered_dossier_pages(123))

        assert _numbers(pages) == [[1], [2]]
        variables = _sent_variables(session)
        assert [v["demarcheNumber"] for v in variables] == [123, 123]
        assert all(v["state"] is None for v in variables)

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_one_pagination_per_groupe_and_state(self, mock_session):
        """Groupes × statuts → une sous-requête par couple, dans l'ordre"""
        session = MagicMock()
        session.post.side_effect = [
            _groupes_response([10, 20, 30]),
            _groupe_page([_dossier(1)]),
            _groupe_page([_dossier(2)]),
            _groupe_page([_dossier(3)]),
            _groupe_page([_dossier(4)]),
        ]
        mock_session.return_value = session

        pages = list(
            iter_filtered_dossier_pages(
                123, groupe_numbers=[10, 20], states=["en_instruction", "accepte"]
            )
        )

        assert _numbers(pages) == [[1], [2], [3], [4]]
        assert "groupeInstructeurs" in _sent_queries(session)[0]
        sent = [(v["groupeNumber"], v["state"]) for v in _sent_variables(session)[1:]]
        assert sent == [
            (10, "en_instruction"),
            (10, "accepte"),
            (20, "en_instruction"),
            (20, "accepte"),
        ]

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_states_without_groupe_query_demarche(self, mock_session):
        """Statuts sans groupe → racine démarche, une sous-requête par statut"""
        session = MagicMock()
        session.post.side_effect = [_page([_dossier(1)]), _page([_dossier(2)])]
        mock_session.return_value = session

        list(iter_filtered_dossier_pages(123, states=["accepte", "refuse"]))

        variables = _sent_variables(session)
        assert [v["state"] for v in variables] == ["accepte", "refuse"]
        assert all(v["demarcheNumber"] == 123 for v in variables)
        assert all("groupeNumber" not in v for v in variables)

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_dates_are_sent_to_every_subquery(self, mock_session):
        """Le repère de reprise et la borne de dépôt accompagnent chaque sous-requête"""
        session = MagicMock()
        session.post.side_effect = [
            _groupes_response([10, 20]),
            _groupe_page([_dossier(1)]),
            _groupe_page([]),
        ]
        mock_session.return_value = session

        list(
            iter_filtered_dossier_pages(
                123,
                groupe_numbers=[10, 20],
                updated_since="2026-10-01T00:00:00Z",
                created_since="2025-12-31T00:00:00Z",
            )
        )

        variables = _sent_variables(session)[1:]
        assert len(variables) == 2
        assert all(v["updatedSince"] == "2026-10-01T00:00:00Z" for v in variables)
        assert all(v["createdSince"] == "2025-12-31T00:00:00Z" for v in variables)

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_dossier_seen_in_another_subquery_is_skipped(self, mock_session):
        """Dossier ayant changé de statut pendant le parcours → rendu une seule fois"""
        session = MagicMock()
        session.post.side_effect = [
            _groupes_response([10]),
            _groupe_page([_dossier(1), _dossier(2)]),
            _groupe_page([_dossier(2), _dossier(3)]),
        ]
        mock_session.return_value = session

        pages = list(
            iter_filtered_dossier_pages(
                123, groupe_numbers=[10], states=["en_instruction", "accepte"]
            )
        )

        assert _numbers(pages) == [[1, 2], [3]]

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_dossier_repeated_on_next_page_is_skipped(self, mock_session):
        """Dossier décalé d'une page à l'autre → rendu une seule fois, page vide omise"""
        session = MagicMock()
        session.post.side_effect = [
            _page([_dossier(1), _dossier(2)], has_next_page=True, end_cursor="c1"),
            _page([_dossier(2)], has_next_page=True, end_cursor="c2"),
            _page([_dossier(3)]),
        ]
        mock_session.return_value = session

        pages = list(iter_filtered_dossier_pages(123))

        assert _numbers(pages) == [[1, 2], [3]]

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_error_in_a_subquery_is_raised(self, mock_session):
        """Erreur DN sur une sous-requête → propagée après les pages déjà rendues"""
        session = MagicMock()
        session.post.side_effect = [
            _groupes_response([10, 20]),
            _groupe_page([_dossier(1)]),
            _mock_response(
                json_data={
                    "data": {"groupeInstructeur": None},
                    "errors": [{"message": "Erreur interne du serveur"}],
                }
            ),
        ]
        mock_session.return_value = session

        pages = iter_filtered_dossier_pages(123, groupe_numbers=[10, 20])

        assert _numbers([next(pages)]) == [[1]]
        with pytest.raises(Exception) as error:
            next(pages)

        assert "Erreur interne" in (error.value.detail or "")

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    @patch("dn.client.log_error")
    def test_groupe_absent_from_demarche_is_skipped(self, mock_log_error, mock_session):
        """Groupe supprimé ou erroné → écarté et signalé, les autres sont parcourus"""
        session = MagicMock()
        session.post.side_effect = [
            _groupes_response([10, 30]),
            _groupe_page([_dossier(1)]),
            _groupe_page([_dossier(3)]),
        ]
        mock_session.return_value = session

        pages = list(iter_filtered_dossier_pages(123, groupe_numbers=[10, 99, 30]))

        assert _numbers(pages) == [[1], [3]]
        assert [v["groupeNumber"] for v in _sent_variables(session)[1:]] == [10, 30]
        assert "99" in mock_log_error.call_args.args[0]

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    @patch("dn.client.log_error")
    def test_no_groupe_left_queries_nothing(self, _mock_log_error, mock_session):
        """Aucun groupe filtré n'existe → aucune page, et surtout pas toute la démarche"""
        session = MagicMock()
        session.post.side_effect = [_groupes_response([10])]
        mock_session.return_value = session

        assert list(iter_filtered_dossier_pages(123, groupe_numbers=[99])) == []
        session.post.assert_called_once()

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_unreadable_groupes_raise_before_any_page(self, mock_session):
        """Liste des groupes illisible → exception, aucune page demandée"""
        session = MagicMock()
        session.post.side_effect = [
            _mock_response(json_data={"errors": [{"message": "Service indisponible"}]})
        ]
        mock_session.return_value = session

        with pytest.raises(Exception) as error:
            next(iter_filtered_dossier_pages(123, groupe_numbers=[10]))

        assert "Service indisponible" in (error.value.detail or "")
        session.post.assert_called_once()

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_without_groupe_filter_groupes_are_not_read(self, mock_session):
        """Sans filtre de groupe, la liste des groupes n'est pas demandée"""
        session = MagicMock()
        session.post.side_effect = [_page([_dossier(1)])]
        mock_session.return_value = session

        list(iter_filtered_dossier_pages(123, states=["accepte"]))

        assert all("groupeInstructeurs" not in q for q in _sent_queries(session))


class TestGetDemarcheGroupeNumbers:
    """Tests pour get_demarche_groupe_numbers"""

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_returns_all_groupe_numbers(self, mock_session):
        session = MagicMock()
        session.post.return_value = _groupes_response([10, 20])
        mock_session.return_value = session

        assert get_demarche_groupe_numbers(123) == {10, 20}
        query = session.post.call_args.kwargs["json"]["query"]
        # Sans argument `closed` : les groupes fermés sont aussi renvoyés
        assert "groupeInstructeurs {" in query
        assert session.post.call_args.kwargs["json"]["variables"] == {
            "demarcheNumber": 123
        }

    @patch("dn.client.get_session_with_retries")
    def test_missing_token_raises(self, mock_session):
        with patch("dn.client.API_TOKEN", ""):
            with pytest.raises(ValueError):
                get_demarche_groupe_numbers(123)
        mock_session.assert_not_called()

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_graphql_errors_raise(self, mock_session):
        """Contrairement à get_groups : une erreur n'est jamais une liste vide"""
        session = MagicMock()
        session.post.return_value = _mock_response(
            json_data={"errors": [{"message": "Unauthorized"}]}
        )
        mock_session.return_value = session

        with pytest.raises(Exception) as error:
            get_demarche_groupe_numbers(123)

        assert "Unauthorized" in (error.value.detail or "")

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_inaccessible_demarche_raises(self, mock_session):
        session = MagicMock()
        session.post.return_value = _mock_response(
            json_data={"data": {"demarche": None}}
        )
        mock_session.return_value = session

        with pytest.raises(Exception, match="inaccessible"):
            get_demarche_groupe_numbers(123)

    @patch("dn.client.get_session_with_retries")
    @patch("dn.client.API_TOKEN", "test-token")
    def test_http_error_raises(self, mock_session):
        response = _mock_response(status_code=503)
        response.raise_for_status.side_effect = Exception("503 Service Unavailable")
        session = MagicMock()
        session.post.return_value = response
        mock_session.return_value = session

        with pytest.raises(Exception, match="503"):
            get_demarche_groupe_numbers(123)


def _text_demarche():
    return {
        "title": "Test démarche",
        "activeRevision": {
            "id": "rev_1",
            "champDescriptors": [
                {"__typename": "TextChampDescriptor", "id": "d1", "label": "Nom"}
            ],
            "annotationDescriptors": [],
        },
    }


def _pj_demarche(label, descriptor_id="desc_pj"):
    demarche = _text_demarche()
    demarche["activeRevision"]["champDescriptors"] = [
        {
            "__typename": "PieceJustificativeChampDescriptor",
            "id": descriptor_id,
            "type": "piece_justificative",
            "label": label,
        }
    ]
    return demarche


def _block_pj_demarche():
    return {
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


# Les appels HTTP sont simulés au niveau de requests.Session.request, commun à
# toutes les requêtes GraphQL du module.
@patch("dn.client.API_TOKEN", "token")
@patch.object(requests.Session, "request")
class TestGetCleanDemarcheSchema:
    """Schéma d'une démarche nettoyé des champs sans données"""

    @patch(
        "dn.client.get_pj_ocr_columns",
        return_value={"desc_pj": [("RIB – IBAN", "TextColumn")]},
    )
    def test_colonnes_ocr_ajoutees_si_pj(self, mock_natures, mock_request):
        mock_request.return_value = _mock_response(
            json_data={"data": {"demarche": _pj_demarche("Coordonnées bancaires")}}
        )

        result = get_clean_demarche_schema(123)

        mock_natures.assert_called_once_with(123)
        assert result["pj_ocr_columns"] == {"desc_pj": [("RIB – IBAN", "TextColumn")]}

    @patch("dn.client.get_pj_ocr_columns", return_value={"desc_pj": []})
    def test_colonnes_ocr_ajoutees_si_pj_dans_un_bloc(self, mock_natures, mock_request):
        mock_request.return_value = _mock_response(
            json_data={"data": {"demarche": _block_pj_demarche()}}
        )

        result = get_clean_demarche_schema(123)

        mock_natures.assert_called_once_with(123)
        assert result["pj_ocr_columns"] == {"desc_pj": []}

    @patch("dn.client.get_pj_ocr_columns")
    def test_pas_d_appel_sans_pj(self, mock_natures, mock_request):
        mock_request.return_value = _mock_response(
            json_data={"data": {"demarche": _text_demarche()}}
        )

        result = get_clean_demarche_schema(123)

        mock_natures.assert_not_called()
        assert "pj_ocr_columns" not in result

    def test_erreur_de_permissions_ignoree(self, mock_request):
        """Une erreur GraphQL de permissions n'empêche pas de lire le schéma"""
        mock_request.return_value = _mock_response(
            json_data={
                "data": {"demarche": _text_demarche()},
                "errors": [{"message": "hidden due to permissions"}],
            }
        )

        result = get_clean_demarche_schema(123)

        assert result["title"] == "Test démarche"

    def test_autre_erreur_graphql_leve_une_exception(self, mock_request):
        mock_request.return_value = _mock_response(
            json_data={"data": None, "errors": [{"message": "Demarche introuvable"}]}
        )

        with pytest.raises(Exception) as error:
            get_clean_demarche_schema(123)

        assert "Demarche introuvable" in (error.value.detail or "")

    def test_seules_les_autres_erreurs_sont_signalees(self, mock_request):
        """Les erreurs de permissions sont retirées du message d'erreur"""
        mock_request.return_value = _mock_response(
            json_data={
                "data": None,
                "errors": [
                    {"message": "hidden due to permissions"},
                    {"message": "Demarche introuvable"},
                ],
            }
        )

        with pytest.raises(Exception) as error:
            get_clean_demarche_schema(123)

        assert str(error.value) == "Démarches numériques a renvoyé une erreur"
        assert error.value.detail == "Demarche introuvable"

    def test_requete_porte_le_token_et_le_numero_de_demarche(self, mock_request):
        mock_request.return_value = _mock_response(
            json_data={"data": {"demarche": _text_demarche()}}
        )

        get_clean_demarche_schema("123")

        kwargs = mock_request.call_args.kwargs
        assert kwargs["json"]["variables"] == {"demarcheNumber": 123}
        assert kwargs["headers"]["Authorization"] == "Bearer token"

    def test_demarche_absente_leve_une_exception(self, mock_request):
        mock_request.return_value = _mock_response(
            json_data={"data": {"demarche": None}}
        )

        with pytest.raises(Exception, match="Aucune donnée de démarche"):
            get_clean_demarche_schema(123)

    def test_revision_active_absente_leve_une_exception(self, mock_request):
        mock_request.return_value = _mock_response(
            json_data={"data": {"demarche": {"title": "Test", "activeRevision": None}}}
        )

        with pytest.raises(Exception, match="Aucune révision active"):
            get_clean_demarche_schema(123)

    def test_erreur_http_leve_une_exception(self, mock_request):
        response = _mock_response(json_data={})
        response.raise_for_status.side_effect = requests.HTTPError("500")
        mock_request.return_value = response

        with pytest.raises(requests.HTTPError):
            get_clean_demarche_schema(123)

    def test_sans_token_leve_une_erreur(self, mock_request):
        with (
            patch("dn.client.API_TOKEN", ""),
            pytest.raises(ValueError),
        ):
            get_clean_demarche_schema(123)

        mock_request.assert_not_called()

    def _demarche_avec_champs_sans_donnees(self):
        demarche = _text_demarche()
        demarche["activeRevision"]["champDescriptors"] += [
            {
                "__typename": "HeaderSectionChampDescriptor",
                "id": "d_titre",
                "label": "Section",
            },
            {
                "__typename": "ExplicationChampDescriptor",
                "id": "d_explication",
                "label": "Aide",
            },
        ]
        return demarche

    def test_champs_sans_donnees_retires(self, mock_request):
        """titres de section et explications absents du schéma rendu"""
        mock_request.return_value = _mock_response(
            json_data={"data": {"demarche": self._demarche_avec_champs_sans_donnees()}}
        )

        result = get_clean_demarche_schema(123)

        descriptors = result["activeRevision"]["champDescriptors"]
        assert [descriptor["id"] for descriptor in descriptors] == ["d1"]

    def test_ids_des_champs_sans_donnees_fournis(self, mock_request):
        """les ids des champs retirés sont fournis pour create_columns_from_schema"""
        mock_request.return_value = _mock_response(
            json_data={"data": {"demarche": self._demarche_avec_champs_sans_donnees()}}
        )

        result = get_clean_demarche_schema(123)

        assert result["metadata"]["no_data_ids"] == {"d_titre", "d_explication"}


@patch("dn.client.API_TOKEN", "token")
@patch.object(requests.Session, "request")
class TestGetDemandeurType:
    """Type de demandeur lu sur le premier dossier de la démarche"""

    def _reponse_demandeur(self, typename):
        return _mock_response(
            json_data={
                "data": {
                    "demarche": {
                        "dossiers": {
                            "nodes": [{"demandeur": {"__typename": typename}}]
                        }
                    }
                }
            }
        )

    def test_personne_physique(self, mock_request):
        mock_request.return_value = self._reponse_demandeur("PersonnePhysique")
        assert get_demandeur_type(123) == "PersonnePhysique"

    def test_personne_morale(self, mock_request):
        mock_request.return_value = self._reponse_demandeur("PersonneMorale")
        assert get_demandeur_type(123) == "PersonneMorale"

    def test_personne_morale_incomplete_traitee_comme_morale(self, mock_request):
        mock_request.return_value = self._reponse_demandeur("PersonneMoraleIncomplete")
        assert get_demandeur_type(123) == "PersonneMorale"

    def test_aucun_dossier_repli_sur_personne_morale(self, mock_request):
        mock_request.return_value = _mock_response(
            json_data={"data": {"demarche": {"dossiers": {"nodes": []}}}}
        )
        assert get_demandeur_type(123) == "PersonneMorale"

    def test_erreur_graphql_retourne_none(self, mock_request):
        mock_request.return_value = _mock_response(
            json_data={"data": None, "errors": [{"message": "Demarche introuvable"}]}
        )
        assert get_demandeur_type(123) is None

    def test_erreur_http_repli_sur_personne_morale(self, mock_request):
        response = _mock_response(json_data={})
        response.raise_for_status.side_effect = requests.HTTPError("500")
        mock_request.return_value = response
        assert get_demandeur_type(123) == "PersonneMorale"
