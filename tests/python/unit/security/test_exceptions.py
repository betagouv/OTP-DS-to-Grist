"""Tests des exceptions du domaine sécurité (`security/exceptions.py`)."""

import pytest

from security.exceptions import (
    OTPSecurityException,
    WidgetTokenError,
    WidgetTokenInvalidError,
    WidgetTokenUnavailableError,
)
from utils.exceptions import OTPException


class TestHierarchy:
    """Les exceptions widget héritent d'`OTPSecurityException`."""

    def test_widget_token_error_inherits_from_domain_root(self):
        assert issubclass(WidgetTokenError, OTPSecurityException)
        assert issubclass(WidgetTokenError, OTPException)

    def test_subclasses_inherit_from_widget_token_error(self):
        assert issubclass(WidgetTokenInvalidError, WidgetTokenError)
        assert issubclass(WidgetTokenUnavailableError, WidgetTokenError)


class TestCatch:
    """Une erreur widget est attrapable par la racine du projet et du domaine."""

    def test_otp_exception_catches_widget_token_errors(self):
        with pytest.raises(OTPException):
            raise WidgetTokenInvalidError("refusé")

    def test_domain_root_catches_widget_token_errors(self):
        with pytest.raises(OTPSecurityException):
            raise WidgetTokenUnavailableError("réseau")
