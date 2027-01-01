from unittest.mock import MagicMock

import requests

from dn.client import _http_access_error


def _error(status_code, message):
    response = MagicMock(status_code=status_code, text="")
    response.json.return_value = {"errors": [{"message": message}]}
    return requests.HTTPError(response=response)


def test_reseau_non_autorise_indique_l_ip_renvoyee_par_dn():
    error = _http_access_error(
        _error(
            403,
            "Request issued from a forbidden network. Add 192.0.2.10/32 "
            "to your allowed adresses in your /profil",
        )
    )

    assert str(error) == (
        "Le jeton est refusé : l'adresse IP du serveur OTP n'est pas autorisée. "
        "Dans Démarche numérique, ouvrez votre profil et ajoutez "
        "192.0.2.10/32 aux adresses autorisées de ce jeton."
    )


def test_autre_refus_garde_le_message_generique():
    error = _http_access_error(_error(403, "Forbidden"))

    assert "ne permet pas d'accéder à cette démarche" in str(error)
