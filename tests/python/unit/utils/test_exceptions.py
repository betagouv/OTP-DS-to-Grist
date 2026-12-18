"""Tests de la hiérarchie des exceptions communes (`utils/exceptions.py`)."""

import pytest

from utils.exceptions import (
    OTPException,
    OTPExternalAPIError,
    OTPRuntimeError,
    OTPValueError,
    EnvVariableMissingError,
)


class TestHierarchy:
    """Les classes communes héritent d'`OTPException`."""

    def test_common_exceptions_inherit_from_otp_exception(self):
        for cls in (OTPValueError, OTPRuntimeError, OTPExternalAPIError, EnvVariableMissingError):
            assert issubclass(cls, OTPException)

    def test_otp_value_error_keeps_value_error_contract(self):
        assert issubclass(OTPValueError, ValueError)

    def test_otp_runtime_error_keeps_runtime_error_contract(self):
        assert issubclass(OTPRuntimeError, RuntimeError)


class TestCatch:
    """Une exception du projet est attrapable par sa racine et sa catégorie."""

    def test_otp_exception_catches_every_common_exception(self):
        for cls in (OTPValueError, OTPRuntimeError, OTPExternalAPIError, EnvVariableMissingError):
            with pytest.raises(OTPException):
                raise cls("boom")

    def test_existing_value_error_except_still_catches(self):
        for cls in (OTPValueError, EnvVariableMissingError):
            with pytest.raises(ValueError):
                raise cls("boom")

    def test_existing_runtime_error_except_still_catches(self):
        with pytest.raises(RuntimeError):
            raise OTPRuntimeError("boom")


class TestDomainAndCategoryMultipleInheritance:
    """Une classe concrète de domaine hérite des deux axes (domaine × catégorie)."""

    def test_domain_exception_catches_domain_errors(self):
        class OTPGristException(OTPException):
            pass

        class GristKeyAccessError(OTPGristException, OTPExternalAPIError):
            pass

        for exc_type in (OTPException, OTPGristException, OTPExternalAPIError, Exception):
            with pytest.raises(exc_type):
                raise GristKeyAccessError("accès refusé")


class TestDetail:
    """Une exception porte un message clair (`str`) et le détail brut (`detail`)."""

    def test_str_returns_the_clear_message(self):
        error = OTPException("message clair", detail="raw english detail")

        assert str(error) == "message clair"

    def test_detail_keeps_the_raw_detail(self):
        error = OTPException("message clair", detail="raw english detail")

        assert error.detail == "raw english detail"

    def test_full_message_combines_clear_message_and_detail(self):
        error = OTPException("message clair", detail="raw english detail")

        assert error.full_message() == "message clair — détail : raw english detail"

    def test_without_detail(self):
        error = OTPException("boom")

        assert error.detail is None
        assert error.full_message() == "boom"

    def test_subclass_accepts_detail(self):
        error = EnvVariableMissingError("Variable manquante", detail="GRIST_API_KEY")

        assert str(error) == "Variable manquante"
        assert error.detail == "GRIST_API_KEY"
        assert error.full_message() == "Variable manquante — détail : GRIST_API_KEY"
