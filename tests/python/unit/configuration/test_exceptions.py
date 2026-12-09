"""Tests des exceptions du domaine configuration (`configuration/exceptions.py`)."""

import pytest

from configuration.exceptions import (
    OTPConfigurationException,
    ConfigEncryptionError,
    ConfigEnvMissingError,
    ConfigIncompleteError,
    ConfigNotFoundError,
    ConfigPersistenceError,
)
from utils.exceptions import OTPException, OTPValueError


class TestHierarchy:
    """Les exceptions configuration héritent d'`OTPConfigurationException`."""

    def test_domain_classes_inherit_from_domain_root(self):
        for cls in (
            ConfigNotFoundError,
            ConfigIncompleteError,
            ConfigEnvMissingError,
            ConfigEncryptionError,
            ConfigPersistenceError,
        ):
            assert issubclass(cls, OTPConfigurationException)
            assert issubclass(cls, OTPException)

    def test_value_errors_keep_value_error_contract(self):
        for cls in (ConfigEnvMissingError, ConfigEncryptionError):
            assert issubclass(cls, OTPValueError)
            assert issubclass(cls, ValueError)


class TestCatch:
    """Une erreur de configuration est attrapable par la racine du projet."""

    def test_otp_exception_catches_config_errors(self):
        with pytest.raises(OTPException):
            raise ConfigNotFoundError("absente")


class TestConfigIncompleteError:
    """Le constructeur historique (liste des champs manquants) est conservé."""

    def test_missing_attribute_and_message(self):
        error = ConfigIncompleteError(["grist_api_key", "ds_api_token"])
        assert error.missing == ["grist_api_key", "ds_api_token"]
        assert str(error) == "Le champ grist_api_key est requis"
