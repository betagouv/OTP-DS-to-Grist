"""Tests des exceptions du domaine Grist (`grist/exceptions.py`)."""

from unittest.mock import Mock

import pytest

from grist.exceptions import (
    OTPGristException,
    GristApplyRefusedError,
    GristBaseUrlImmutableError,
    GristBaseUrlNotAllowedError,
    GristBaseUrlWhitelistError,
    GristDocumentIdMissingError,
    GristInvalidColumnError,
    GristKeyAccessError,
    GristKeyInsufficientAccessError,
    GristKeyNoAccessError,
    GristPageNotFoundError,
    GristReadError,
    GristUnavailableError,
    ServiceAccountsNotEnabledError,
)
from utils.exceptions import (
    OTPException,
    OTPExternalAPIError,
    OTPRuntimeError,
    OTPValueError,
)


class TestHierarchy:
    """Les exceptions Grist héritent d'`OTPGristException` et d'`OTPException`."""

    def test_domain_classes_inherit_from_domain_root(self):
        for cls in (
            GristReadError,
            GristKeyAccessError,
            ServiceAccountsNotEnabledError,
            GristBaseUrlNotAllowedError,
            GristBaseUrlImmutableError,
        ):
            assert issubclass(cls, OTPGristException)
            assert issubclass(cls, OTPException)

    def test_key_subclasses_inherit_from_key_access_error(self):
        assert issubclass(GristKeyNoAccessError, GristKeyAccessError)
        assert issubclass(GristKeyInsufficientAccessError, GristKeyAccessError)
        assert issubclass(GristUnavailableError, GristKeyAccessError)

    def test_external_api_errors_inherit_from_otp_external_api_error(self):
        for cls in (GristReadError, GristKeyAccessError, ServiceAccountsNotEnabledError):
            assert issubclass(cls, OTPExternalAPIError)

    def test_base_url_errors_keep_value_error_contract(self):
        for cls in (
            GristBaseUrlNotAllowedError,
            GristBaseUrlImmutableError,
            GristBaseUrlWhitelistError,
            GristDocumentIdMissingError,
            GristInvalidColumnError,
        ):
            assert issubclass(cls, OTPValueError)
            assert issubclass(cls, ValueError)

    def test_page_not_found_keeps_runtime_error_contract(self):
        assert issubclass(GristPageNotFoundError, OTPRuntimeError)
        assert issubclass(GristPageNotFoundError, RuntimeError)

    def test_apply_refused_is_external_api_error(self):
        assert issubclass(GristApplyRefusedError, OTPExternalAPIError)


class TestCatch:
    """Attrapage par la racine du projet, le domaine et la catégorie."""

    def test_otp_exception_catches_grist_errors(self):
        with pytest.raises(OTPException):
            raise GristUnavailableError()

    def test_external_api_error_catches_grist_errors(self):
        with pytest.raises(OTPExternalAPIError):
            raise GristKeyNoAccessError(403, "forbidden")

    def test_existing_value_error_except_still_catches_base_url_errors(self):
        with pytest.raises(ValueError):
            raise GristBaseUrlNotAllowedError("https://evil.example")


class TestGristReadError:
    """Le constructeur historique (table_id, response) est conservé."""

    def _response(self, status_code=500, payload=None, text=""):
        response = Mock()
        response.status_code = status_code
        if payload is not None:
            response.json.return_value = payload
            response.text = str(payload)
        else:
            response.json.side_effect = ValueError("not json")
            response.text = text
        return response

    def test_attributes_and_error_field(self):
        error = GristReadError("Dossiers", self._response(500, {"error": "boom"}))
        assert error.table_id == "Dossiers"
        assert error.status_code == 500
        assert str(error) == "Grist n'a pas pu lire la table Dossiers"
        assert error.detail == "500 : boom"

    def test_falls_back_to_body_text(self):
        error = GristReadError("Dossiers", self._response(503, text="indisponible"))
        assert str(error) == "Grist n'a pas pu lire la table Dossiers"
        assert "indisponible" in error.detail
