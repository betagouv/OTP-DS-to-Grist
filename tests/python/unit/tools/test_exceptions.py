"""Tests des exceptions des outils d'exploitation (`tools/exceptions.py`)."""

import pytest

from tools.exceptions import OTPToolsException, ScalingoError
from utils.exceptions import OTPException


class TestHierarchy:
    """`ScalingoError` hérite d'`OTPToolsException` et d'`OTPException`."""

    def test_scalingo_error_inherits_from_domain_root(self):
        assert issubclass(ScalingoError, OTPToolsException)
        assert issubclass(ScalingoError, OTPException)


class TestCatch:
    """Une erreur d'outil est attrapable par la racine du projet."""

    def test_otp_exception_catches_scalingo_error(self):
        with pytest.raises(OTPException):
            raise ScalingoError("commande en échec")
