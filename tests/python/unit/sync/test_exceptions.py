"""Tests des exceptions du domaine synchronisation (`sync/exceptions.py`)."""

import pytest

from sync.exceptions import (
    OTPSyncException,
    SyncLogValuesParseError,
    SyncSeriesAlreadyRunningError,
)
from utils.exceptions import OTPException


class TestHierarchy:
    """Les exceptions sync héritent d'`OTPSyncException` et d'`OTPException`."""

    def test_domain_classes_inherit_from_domain_root(self):
        for cls in (SyncLogValuesParseError, SyncSeriesAlreadyRunningError):
            assert issubclass(cls, OTPSyncException)
            assert issubclass(cls, OTPException)


class TestCatch:
    """Une erreur sync est attrapable par la racine du projet."""

    def test_otp_exception_catches_sync_errors(self):
        with pytest.raises(OTPException):
            raise SyncSeriesAlreadyRunningError()

    def test_domain_root_catches_sync_errors(self):
        with pytest.raises(OTPSyncException):
            raise SyncLogValuesParseError("JSON illisible")
