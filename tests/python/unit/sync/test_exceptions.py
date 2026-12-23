"""Tests des exceptions du domaine synchronisation (`sync/exceptions.py`)."""

import pytest

from sync.exceptions import (
    DocumentSyncBusyError,
    OTPSyncException,
    SyncEnvConfigError,
    SyncLogValuesParseError,
    SyncTaskError,
    TooManySyncsError,
)
from utils.exceptions import OTPException, OTPRuntimeError, OTPValueError


class TestHierarchy:
    """Les exceptions sync héritent d'`OTPSyncException` et d'`OTPException`."""

    def test_domain_classes_inherit_from_domain_root(self):
        for cls in (
            SyncLogValuesParseError,
            DocumentSyncBusyError,
            TooManySyncsError,
            SyncTaskError,
            SyncEnvConfigError,
        ):
            assert issubclass(cls, OTPSyncException)
            assert issubclass(cls, OTPException)

    def test_task_error_keeps_runtime_error_contract(self):
        assert issubclass(SyncTaskError, OTPRuntimeError)
        assert issubclass(SyncTaskError, RuntimeError)

    def test_env_config_error_keeps_value_error_contract(self):
        assert issubclass(SyncEnvConfigError, OTPValueError)
        assert issubclass(SyncEnvConfigError, ValueError)


class TestCatch:
    """Une erreur sync est attrapable par la racine du projet."""

    def test_otp_exception_catches_sync_errors(self):
        with pytest.raises(OTPException):
            raise DocumentSyncBusyError()

    def test_domain_root_catches_sync_errors(self):
        with pytest.raises(OTPSyncException):
            raise SyncLogValuesParseError("JSON illisible")
