import datetime as dt
from unittest.mock import MagicMock, patch

import pytest
import requests

from grist.base_url import GristBaseUrlNotAllowedError
from grist.service_account import (
    ResolvedGristKey,
    ServiceAccountsNotEnabledError,
    check_grist_key,
    is_service_account_email,
    is_service_account_key,
    resolve_grist_api_key,
    service_account_expires_at,
    service_accounts_usable,
)
from grist.utils import GristKeyInsufficientAccessError, GristKeyNoAccessError


class TestIsServiceAccountEmail:
    """Tests unitaires pour is_service_account_email"""

    def test_service_account_tld(self):
        assert is_service_account_email("sa-1@serviceaccounts.invalid")

    def test_regular_user_email(self):
        assert not is_service_account_email("user@example.com")

    def test_missing_email(self):
        assert not is_service_account_email(None)

    def test_case_insensitive(self):
        assert is_service_account_email("SA-1@SERVICEACCOUNTS.INVALID")


class TestServiceAccountExpiresAt:
    """Tests unitaires pour service_account_expires_at"""

    def test_same_month_next_year_first_day(self):
        """2026-11-26 -> 2027-11-01 (premier jour du même mois, an + 1)"""
        assert (
            service_account_expires_at(dt.date(2026, 11, 26))
            == "2027-11-01T00:00:00.000Z"
        )

    def test_end_of_month(self):
        """2026-12-31 -> 2027-12-01"""
        assert (
            service_account_expires_at(dt.date(2026, 12, 31))
            == "2027-12-01T00:00:00.000Z"
        )

    def test_leap_day(self):
        """2028-02-29 -> 2029-02-01 (pas de calcul sur le jour du mois)"""
        assert (
            service_account_expires_at(dt.date(2028, 2, 29))
            == "2029-02-01T00:00:00.000Z"
        )

    def test_defaults_to_today(self):
        today = dt.date.today()
        expected = dt.date(today.year + 1, today.month, 1)
        assert service_account_expires_at() == f"{expected.isoformat()}T00:00:00.000Z"


def _http_error(status: int) -> requests.HTTPError:
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(response=response)


class TestIsServiceAccountKey:
    """Tests unitaires pour is_service_account_key"""

    def test_service_account_email(self):
        client = MagicMock()
        client.get_grist_user_email.return_value = "sa-1@serviceaccounts.invalid"
        with patch("grist.service_account.GristClient", return_value=client):
            assert is_service_account_key("https://grist.test", "sa-key") is True

    def test_user_email(self):
        client = MagicMock()
        client.get_grist_user_email.return_value = "user@example.com"
        with patch("grist.service_account.GristClient", return_value=client):
            assert is_service_account_key("https://grist.test", "user-key") is False


class TestServiceAccountsUsable:
    """Tests unitaires pour service_accounts_usable"""

    def test_service_account_key_always_usable(self):
        """Clé de compte de service -> utilisable, sans sonder l'instance."""
        client = MagicMock()
        client.get_grist_user_email.return_value = "sa-1@serviceaccounts.invalid"
        with patch("grist.service_account.GristClient", return_value=client):
            assert service_accounts_usable("https://grist.test", "sa-key") is True

        client.service_accounts_enabled.assert_not_called()

    def test_user_key_needs_enabled_service_accounts(self):
        """Clé utilisateur -> utilisable seulement si l'instance active les comptes de service."""
        client = MagicMock()
        client.get_grist_user_email.return_value = "user@example.com"
        client.service_accounts_enabled.return_value = False
        with patch("grist.service_account.GristClient", return_value=client):
            assert service_accounts_usable("https://grist.test", "user-key") is False

        client.service_accounts_enabled.return_value = True
        with patch("grist.service_account.GristClient", return_value=client):
            assert service_accounts_usable("https://grist.test", "user-key") is True


class TestCheckGristKey:
    """Tests unitaires pour check_grist_key (test de connexion Grist)"""

    def test_success(self):
        """Clé propriétaire + comptes de service OK -> succès avec le nom du doc"""
        with (
            patch(
                "grist.service_account.require_owner_access",
                return_value={"name": "Doc"},
            ),
            patch("grist.service_account.service_accounts_usable", return_value=True),
        ):
            success, message = check_grist_key("https://grist.test", "key", "doc123")

        assert success is True
        assert "Doc" in message

    def test_key_not_owner_fails(self):
        """Clé non propriétaire -> échec, sans sonder les comptes de service"""
        with (
            patch(
                "grist.service_account.require_owner_access",
                side_effect=GristKeyInsufficientAccessError("editors"),
            ),
            patch("grist.service_account.service_accounts_usable") as mock_usable,
        ):
            success, message = check_grist_key("https://grist.test", "key", "doc123")

        assert success is False
        assert message == "Accès propriétaire requis sur le document Grist"
        mock_usable.assert_not_called()

    def test_user_key_without_service_accounts_fails(self):
        """Clé utilisateur + instance sans comptes de service -> message explicite"""
        with (
            patch(
                "grist.service_account.require_owner_access",
                return_value={"name": "Doc"},
            ),
            patch("grist.service_account.service_accounts_usable", return_value=False),
        ):
            success, message = check_grist_key("https://grist.test", "user-key", "doc123")

        assert success is False
        assert "GRIST_ENABLE_SERVICE_ACCOUNTS" in message

    def test_base_url_outside_whitelist(self):
        """URL hors liste blanche -> échec, aucune requête émise"""
        with patch(
            "grist.service_account.require_owner_access",
            side_effect=GristBaseUrlNotAllowedError("URL non autorisée"),
        ):
            success, message = check_grist_key("https://grist.evil.example", "key", "d")

        assert success is False
        assert "non autorisée" in message

    def test_expired_service_account_key_fails_explicitly(self):
        """Clé de SA expirée (401) -> message de péremption explicite"""
        with (
            patch(
                "grist.service_account.require_owner_access",
                side_effect=GristKeyNoAccessError(),
            ),
            patch("grist.service_account.is_service_account_key", return_value=True),
        ):
            success, message = check_grist_key("https://grist.test", "sa-key", "d")

        assert success is False
        assert "expiré" in message

    def test_no_access_non_service_account_key(self):
        """401 sans être un compte de service -> message d'accès générique"""
        with (
            patch(
                "grist.service_account.require_owner_access",
                side_effect=GristKeyNoAccessError(),
            ),
            patch("grist.service_account.is_service_account_key", return_value=False),
        ):
            success, message = check_grist_key("https://grist.test", "key", "d")

        assert success is False
        assert message == "Clé API sans accès au document Grist"


class TestResolveGristApiKey:
    """Tests unitaires pour resolve_grist_api_key"""

    def _client(self, email: str | None) -> MagicMock:
        client = MagicMock()
        client.get_profile.return_value = {"email": email}
        return client

    def test_service_account_key_returned_as_is(self):
        """Clé de compte de service -> telle quelle, aucune création."""
        client = self._client("sa-1@serviceaccounts.invalid")
        with (
            patch("grist.service_account.GristClient", return_value=client),
            patch("grist.service_account.require_owner_access") as mock_owner,
        ):
            result = resolve_grist_api_key("https://grist.test", "sa-key", "doc123")

        assert result == ResolvedGristKey(
            "sa-key", "sa-1@serviceaccounts.invalid", False
        )
        # Mais l'accès propriétaire au document est quand même vérifié
        mock_owner.assert_called_once_with("https://grist.test", "sa-key", "doc123")
        client.create_service_account.assert_not_called()

    def test_service_account_key_without_owner_access_raises(self):
        """Clé de compte de service sans accès propriétaire -> erreur, pas de création."""
        client = self._client("sa-1@serviceaccounts.invalid")
        with (
            patch("grist.service_account.GristClient", return_value=client),
            patch("grist.service_account.require_owner_access") as mock_owner,
        ):
            mock_owner.side_effect = GristKeyInsufficientAccessError("editors")
            with pytest.raises(GristKeyInsufficientAccessError):
                resolve_grist_api_key("https://grist.test", "sa-key", "doc123")

        client.create_service_account.assert_not_called()

    def test_user_key_creates_service_account_and_grants_owner(self):
        """Clé utilisateur owner -> compte de service créé, attaché en owners."""
        client = self._client("user@example.com")
        client.create_service_account.return_value = {
            "login": "sa-7@serviceaccounts.invalid",
            "key": "key-sa-7",
        }
        with (
            patch("grist.service_account.GristClient", return_value=client),
            patch("grist.service_account.require_owner_access"),
        ):
            result = resolve_grist_api_key("https://grist.test", "user-key", "doc123")

        assert result.api_key == "key-sa-7"
        assert result.owner_email == "user@example.com"
        assert result.service_account_created

        label, description, expires_at = client.create_service_account.call_args.args
        assert label == "OTP-DS-to-Grist — user@example.com"
        assert "doc123" in description
        assert expires_at == service_account_expires_at(dt.date.today())
        client.update_doc_access.assert_called_once_with(
            {"sa-7@serviceaccounts.invalid": "owners"}
        )

    def test_user_key_requires_owner_access_before_creating(self):
        """Sans accès owners, aucun compte de service n'est créé."""
        client = self._client("user@example.com")
        with (
            patch("grist.service_account.GristClient", return_value=client),
            patch("grist.service_account.require_owner_access") as mock_owner,
        ):
            mock_owner.side_effect = RuntimeError("pas owners")
            with pytest.raises(RuntimeError, match="pas owners"):
                resolve_grist_api_key("https://grist.test", "user-key", "doc123")

        client.create_service_account.assert_not_called()

    def test_service_accounts_not_enabled_raises_clear_error(self):
        """404 sur /service-accounts -> erreur explicite, non relancée en HTTPError."""
        client = self._client("user@example.com")
        client.create_service_account.side_effect = _http_error(404)
        with (
            patch("grist.service_account.GristClient", return_value=client),
            patch("grist.service_account.require_owner_access"),
            pytest.raises(
                ServiceAccountsNotEnabledError, match="GRIST_ENABLE_SERVICE_ACCOUNTS"
            ),
        ):
            resolve_grist_api_key("https://grist.test", "user-key", "doc123")

    def test_other_http_error_is_reraised(self):
        """Une erreur HTTP autre que 404 n'est pas traduite."""
        client = self._client("user@example.com")
        client.create_service_account.side_effect = _http_error(500)
        with (
            patch("grist.service_account.GristClient", return_value=client),
            patch("grist.service_account.require_owner_access"),
            pytest.raises(requests.HTTPError),
        ):
            resolve_grist_api_key("https://grist.test", "user-key", "doc123")
