"""Tests du garde des synchronisations (`sync/guard.py`)."""

import threading
import time

import pytest

from sync.exceptions import DocumentSyncBusyError, TooManySyncsError
from sync.guard import SyncGuard, _read_max_manual_syncs

_TIMEOUT = 5.0


class TestAcquireManual:
    """acquire_manual : verrou par document et plafond global, sans attente"""

    def test_reserve_un_document_libre(self):
        guard = SyncGuard(max_manual_syncs=3)

        guard.acquire_manual("docA")

        with pytest.raises(DocumentSyncBusyError):
            guard.acquire_manual("docA")

    def test_documents_differents_en_parallele(self):
        guard = SyncGuard(max_manual_syncs=3)

        guard.acquire_manual("docA")
        guard.acquire_manual("docB")

    def test_refuse_au_dela_du_plafond(self):
        guard = SyncGuard(max_manual_syncs=2)
        guard.acquire_manual("docA")
        guard.acquire_manual("docB")

        with pytest.raises(TooManySyncsError):
            guard.acquire_manual("docC")

    def test_document_occupe_prime_sur_le_plafond(self):
        """Document déjà en cours : 409 plutôt que 429, plus parlant"""
        guard = SyncGuard(max_manual_syncs=1)
        guard.acquire_manual("docA")

        with pytest.raises(DocumentSyncBusyError):
            guard.acquire_manual("docA")

    def test_synchro_auto_hors_plafond(self):
        """La synchro auto occupe son document sans prendre de place au plafond"""
        guard = SyncGuard(max_manual_syncs=1)
        assert guard.acquire_auto("docA", timeout=0)

        guard.acquire_manual("docB")
        with pytest.raises(DocumentSyncBusyError):
            guard.acquire_manual("docA")


class TestRelease:
    """release : libère le document et la place au plafond"""

    def test_libere_le_document(self):
        guard = SyncGuard(max_manual_syncs=1)
        guard.acquire_manual("docA")

        guard.release("docA")

        guard.acquire_manual("docA")

    def test_libere_la_place_au_plafond(self):
        guard = SyncGuard(max_manual_syncs=1)
        guard.acquire_manual("docA")

        guard.release("docA")

        guard.acquire_manual("docB")

    def test_document_non_reserve_sans_erreur(self):
        SyncGuard().release("docA")


class TestAcquireAuto:
    """acquire_auto : attend la libération du document, borné"""

    def test_document_libre_reserve_tout_de_suite(self):
        guard = SyncGuard()

        assert guard.acquire_auto("docA", timeout=0) is True
        with pytest.raises(DocumentSyncBusyError):
            guard.acquire_manual("docA")

    def test_attend_la_fin_de_la_synchro_manuelle(self):
        guard = SyncGuard()
        guard.acquire_manual("docA")
        result = {}

        waiter = threading.Thread(
            target=lambda: result.update(ok=guard.acquire_auto("docA", _TIMEOUT))
        )
        waiter.start()
        time.sleep(0.1)
        assert waiter.is_alive()

        guard.release("docA")
        waiter.join(_TIMEOUT)

        assert result["ok"] is True

    def test_abandonne_apres_le_delai(self):
        guard = SyncGuard()
        guard.acquire_manual("docA")

        started = time.monotonic()
        assert guard.acquire_auto("docA", timeout=0.1) is False
        assert time.monotonic() - started < _TIMEOUT

    def test_la_liberation_d_un_autre_document_ne_debloque_pas(self):
        guard = SyncGuard()
        guard.acquire_manual("docA")
        guard.acquire_manual("docB")

        guard.release("docB")

        assert guard.acquire_auto("docA", timeout=0.1) is False


class TestClose:
    """close : arrêt de l'application, les synchros auto en attente abandonnent"""

    def test_reveille_et_fait_abandonner_l_attente(self):
        guard = SyncGuard()
        guard.acquire_manual("docA")
        result = {}

        waiter = threading.Thread(
            target=lambda: result.update(ok=guard.acquire_auto("docA", _TIMEOUT))
        )
        waiter.start()
        time.sleep(0.1)

        guard.close()
        waiter.join(_TIMEOUT)

        assert not waiter.is_alive()
        assert result["ok"] is False

    def test_document_libre_refuse_apres_fermeture(self):
        guard = SyncGuard()
        guard.close()

        assert guard.acquire_auto("docA", timeout=0) is False


class TestReadMaxManualSyncs:
    """_read_max_manual_syncs : plafond lu depuis l'environnement"""

    def test_entier_positif(self):
        assert _read_max_manual_syncs("3") == 3

    @pytest.mark.parametrize("value", ["0", "-1", "trois", ""])
    def test_valeur_invalide(self, value):
        with pytest.raises(ValueError):
            _read_max_manual_syncs(value)
