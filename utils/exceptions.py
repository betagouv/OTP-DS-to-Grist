"""Exceptions communes à tout le projet.

Toute exception levée par le code du projet hérite d'`OTPException` : un
`except OTPException` attrape donc toutes les erreurs métier de l'application,
à distinguer des erreurs inattendues (`except Exception`).

Les classes de ce module sont transversales aux domaines (validation, état
inattendu, service externe). Chaque domaine déclare ensuite ses propres
exceptions dans son `<domaine>/exceptions.py`, en héritant de
`OTP<Domaine>Exception(OTPException)` ; une classe concrète peut combiner les
deux axes, ex. `GristKeyAccessError(OTPGristException, OTPExternalAPIError)`.
"""


class OTPException(Exception):
    """Racine de toutes les exceptions levées par le projet."""


class OTPValueError(OTPException, ValueError):
    """Validation d'entrée ou de configuration refusée.

    Hérite aussi de `ValueError` : les `except ValueError` existants continuent
    d'attraper ces erreurs.
    """


class OTPRuntimeError(OTPException, RuntimeError):
    """État inattendu rencontré pendant l'exécution.

    Hérite aussi de `RuntimeError`, par cohérence avec `OTPValueError`.
    """


class OTPExternalAPIError(OTPException):
    """Erreur reçue d'un service externe (Grist, Démarches numériques)."""


class EnvVariableMissingError(OTPValueError):
    """Variable d'environnement requise non définie au chargement."""
