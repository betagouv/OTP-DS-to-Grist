"""Tests des exceptions du domaine DN (`dn/exceptions.py`)."""

import pytest

from dn.client import (  # ré-export : les imports historiques restent valides
    DemarcheAccessError,
    DemarcheNoAccessError,
    DnGraphQLError,
    DnUnavailableError,
)
from dn.exceptions import OTPDNException
from utils.exceptions import OTPException, OTPExternalAPIError


class TestHierarchy:
    """Les exceptions DN héritent d'`OTPDNException` et d'`OTPException`."""

    def test_domain_classes_inherit_from_domain_root(self):
        for cls in (DemarcheAccessError, DnGraphQLError):
            assert issubclass(cls, OTPDNException)
            assert issubclass(cls, OTPException)

    def test_subclasses_inherit_from_domain_root(self):
        assert issubclass(DemarcheNoAccessError, DemarcheAccessError)
        assert issubclass(DnUnavailableError, DemarcheAccessError)

    def test_external_api_errors_inherit_from_otp_external_api_error(self):
        for cls in (DemarcheAccessError, DnGraphQLError):
            assert issubclass(cls, OTPExternalAPIError)


class TestCatch:
    """Attrapage par la racine du projet et par la catégorie externe."""

    def test_otp_exception_catches_dn_errors(self):
        with pytest.raises(OTPException):
            raise DemarcheNoAccessError("refusé")

    def test_external_api_error_catches_dn_errors(self):
        with pytest.raises(OTPExternalAPIError):
            raise DnUnavailableError("indisponible")


class TestDnGraphQLError:
    """Le constructeur historique (messages) est conservé."""

    def test_messages_attribute_and_message(self):
        error = DnGraphQLError(["a", "b"])
        assert error.messages == ["a", "b"]
        assert str(error) == "GraphQL errors: a, b"
