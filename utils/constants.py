import os
from dotenv import load_dotenv

from utils.exceptions import EnvVariableMissingError

load_dotenv()

# Constantes partagées pour toute l'application

DATABASE_URL: str = os.getenv("DATABASE_URL", "")
if not DATABASE_URL:
    raise EnvVariableMissingError(
        "DATABASE_URL environment variable is required for database operations"
    )

# SQLAlchemy 2.1 choisit psycopg (v3) par défaut pour postgresql:// ; le projet
# utilise psycopg2, que DatabaseManager appelle aussi directement avec DATABASE_URL
SQLALCHEMY_DATABASE_URL: str = DATABASE_URL.replace(
    "postgresql://", "postgresql+psycopg2://", 1
)

DEMARCHES_API_URL: str = "https://www.demarches-simplifiees.fr/api/v2/graphql"

# Liste blanche des instances Grist joignables, séparée par des virgules :
# domaines seuls (le schéma, le port et le chemin sont ignorés), un joker
# `*.suffixe` couvre tous les sous-domaines de `suffixe`. La variable est
# requise : sans elle, aucune instance ne serait autorisée et l'application
# refuserait toute synchronisation. La valeur reste brute ici, elle est analysée
# par `grist/base_url.py` au chargement du module.
GRIST_BASE_URL_WHITELIST: str = os.getenv("GRIST_BASE_URL_WHITELIST", "")
if not GRIST_BASE_URL_WHITELIST:
    raise EnvVariableMissingError(
        "GRIST_BASE_URL_WHITELIST environment variable is required "
        "(comma-separated list of allowed Grist domains)"
    )

CHANGELOG_PATH: str = os.path.join(os.path.dirname(os.path.dirname(__file__)), "CHANGELOG.md")
GITHUB_CHANGELOG_BASE_URL: str = "https://github.com/betagouv/OTP-DS-to-Grist/blob/main/CHANGELOG.md"

EXIT_CODE_EXTERNAL_API_ERROR: int = 2

# Durée de validité (secondes) du cache du niveau d'accès de la clé Grist
# consulté à chaque chargement de configuration (GET /api/config).
GRIST_KEY_ACCESS_CACHE_TTL_SECONDS: float = 60.0

# Lecture d'une table Grist en échec (GristReadError) : erreur transitoire,
# la synchro planifiée n'est pas désactivée et reprendra au prochain run.
EXIT_CODE_GRIST_READ_ERROR: int = 3

# Démarche Numérique injoignable (délai, connexion, 5xx, 429) : erreur
# transitoire, la synchro planifiée n'est pas désactivée.
EXIT_CODE_DN_UNAVAILABLE: int = 4

# Durée de validité du cache des bannissements d'IP, en secondes.
IP_BLOCKLIST_CACHE_TTL_SECONDS: float = float(
    os.getenv("IP_BLOCKLIST_CACHE_TTL_SECONDS", "60")
)

# Nombre de 4xx par IP sur la fenêtre glissante à partir duquel l'IP est bannie
IP_BLOCKLIST_THRESHOLD: int = int(os.getenv("IP_BLOCKLIST_THRESHOLD", "3"))

# Longueur de la fenêtre glissante de comptage des réponses 4xx, en secondes.
IP_BLOCKLIST_WINDOW_SECONDS: float = float(
    os.getenv("IP_BLOCKLIST_WINDOW_SECONDS", "10")
)

# Liste blanche d'IP, séparée par des virgules : IP seules ou CIDR. Une
# variable non renseignée donne une liste blanche vide, ce qui est valide. La
# valeur reste brute ici, elle est analysée par `parse_whitelist` à
# l'initialisation de l'application.
IP_BLOCKLIST_WHITELIST: str = os.getenv("IP_BLOCKLIST_WHITELIST", "")

# Réception des webhooks DN (route POST /api/webhooks/dn, voir
# dn/webhook_reception.py). Sans secret, la route est désactivée (404).
DN_WEBHOOK_SECRET: str = os.getenv("DN_WEBHOOK_SECRET", "")

# Ancien secret, accepté pendant un renouvellement du secret chez DN (facultatif)
DN_WEBHOOK_PREVIOUS_SECRET: str = os.getenv("DN_WEBHOOK_PREVIOUS_SECRET", "")

# Code d'erreur renvoyé à DN après enregistrement de la notification, pour
# tester ses renvois (500, 410…). Vide en temps normal.
DN_WEBHOOK_FORCED_STATUS: str = os.getenv("DN_WEBHOOK_FORCED_STATUS", "")

# Jeton d'admin de la lecture des notifications gardées (GET
# /api/webhooks/dn/deliveries), pour les tests de réception. Vide = lecture
# désactivée (404).
DN_WEBHOOK_READ_TOKEN: str = os.getenv("DN_WEBHOOK_READ_TOKEN", "")

HELP_LINK_FAQ: str = os.getenv("HELP_LINK_FAQ", "")
if not HELP_LINK_FAQ:
    raise EnvVariableMissingError("HELP_LINK_FAQ environment variable is required")

HELP_LINK_DN_TOKEN_API: str = os.getenv("HELP_LINK_DN_TOKEN_API", "")
if not HELP_LINK_DN_TOKEN_API:
    raise EnvVariableMissingError(
        "HELP_LINK_DN_TOKEN_API environment variable is required"
    )

HELP_LINK_GRIST_API_KEY: str = os.getenv("HELP_LINK_GRIST_API_KEY", "")
if not HELP_LINK_GRIST_API_KEY:
    raise EnvVariableMissingError(
        "HELP_LINK_GRIST_API_KEY environment variable is required"
    )

# Origine du serveur de dev Vite (front/), servant les assets en mode debug.
# Lue aussi par front/vite.config.js ; par défaut, celle de Vite.
VITE_DEV_ORIGIN: str = os.getenv("VITE_DEV_ORIGIN", "http://localhost:5173")
