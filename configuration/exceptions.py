"""Exceptions du domaine configuration."""

from utils.exceptions import OTPException, OTPValueError


class OTPConfigurationException(OTPException):
    """Racine des exceptions du domaine configuration."""


class ConfigNotFoundError(OTPConfigurationException):
    """La configuration demandée est absente de la base de données."""


class ConfigIncompleteError(OTPConfigurationException):
    """La configuration est incomplète : un ou plusieurs champs requis manquent."""

    def __init__(self, missing: list[str]):
        self.missing = missing
        super().__init__(f"Le champ {missing[0]} est requis")


class ConfigEnvMissingError(OTPConfigurationException, OTPValueError):
    """Variable d'environnement requise non définie (ex. ENCRYPTION_KEY)."""


class ConfigEncryptionError(OTPConfigurationException, OTPValueError):
    """Échec du chiffrement ou du déchiffrement d'une valeur de configuration."""


class ConfigPersistenceError(OTPConfigurationException):
    """Échec de lecture ou d'écriture de la configuration en base."""
