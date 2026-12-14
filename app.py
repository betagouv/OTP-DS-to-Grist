"""
Application Flask pour la synchronisation Démarche Numérique vers Grist
"""

import json
import os
import re
import threading
import time
from pathlib import Path

from dotenv import load_dotenv
from flask import (
    Flask,
    Response,
    abort,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.exceptions import HTTPException, InternalServerError

from api.config import config_routes
from api.shared import (
    config_manager,
    scheduler,
    sequencer,
    sync_manager,
)
from api.responses import error_response
from api.sync import sync_routes
from configuration.exceptions import ConfigNotFoundError
from security.ip_blocklist import (
    is_whitelisted,
    parse_whitelist,
    purge_stale_hits,
    register_hit,
    resolve_client_ip,
    should_ignore_path,
)
from security.ip_blocklist_store import IpBlocklistStore
from security.widget_auth import authorize_request
from sync.scheduled_sync import register_daily_sync_job
from sync.exceptions import SyncSeriesAlreadyRunningError
from sync.live_tracking import init_live_tracking
from utils.log import full_message_of, log, log_error
from utils.constants import (
    CHANGELOG_PATH,
    GITHUB_CHANGELOG_BASE_URL,
    HELP_LINK_FAQ,
    HELP_LINK_GRIST_API_KEY,
    HELP_LINK_DN_TOKEN_API,
    IP_BLOCKLIST_CACHE_TTL_SECONDS,
    IP_BLOCKLIST_THRESHOLD,
    IP_BLOCKLIST_WINDOW_SECONDS,
    IP_BLOCKLIST_WHITELIST,
    VITE_DEV_ORIGIN,
)

# Fabrique de l'application

load_dotenv()

app = Flask(__name__)

app.secret_key = os.environ.get("FLASK_SECRET_KEY", "dev-key-change-in-production-2024")

init_live_tracking(app, sync_manager)

# Toutes les routes /api/ vivent dans les blueprints api/ (ticket #662)
app.register_blueprint(config_routes)
app.register_blueprint(sync_routes)

# État anti-scanner : bannit les IP qui produisent trop de réponses 4xx.
# Les compteurs vivent en mémoire, les bannissements en base :
# voir le dossier `security/`.
ip_blocklist_store = IpBlocklistStore(cache_ttl=IP_BLOCKLIST_CACHE_TTL_SECONDS)
ip_blocklist_whitelist = parse_whitelist(IP_BLOCKLIST_WHITELIST.split(","))
ip_blocklist_hits: dict[str, list[float]] = {}

# Hooks

@app.before_request
def check_banned_ip() -> tuple[Response, int] | None:
    """
    Refuse la requête si l'IP est bannie.

    La décision est retenue dans `g.ip_banned`, pour que le comptage après la
    route la reprenne sans relire le store.
    """
    client_ip = _blocklist_target_ip()

    if client_ip is None:
        return None

    try:
        g.ip_banned = ip_blocklist_store.is_banned(client_ip)
    except SQLAlchemyError as e:
        # Sans la base, l'IP ne peut être ni refusée ni autorisée
        log_error(
            f"Vérification du bannissement impossible pour l'IP {client_ip} : "
            f"base de données en défaut ({full_message_of(e)})"
        )
        abort(500)

    if g.ip_banned:
        log(f"Requête refusée : IP bannie {client_ip}")
        return jsonify({"error": "Forbidden"}), 403

    return None


@app.before_request
def check_widget_token() -> tuple[Response, int] | None:
    """Vérifie le jeton widget porté par la requête."""
    return authorize_request(request, config_manager)


@app.after_request
def check_and_count_ip(response: Response) -> Response:
    """
    Compte les réponses 4xx de l'IP, et la bannie si le seuil est atteint.

    Le comptage se fait sur la réponse, donc il englobe tous les 4xx : ceux du
    routage comme ceux produits par les vues. Il ne dépend pas des codes, donc
    un 4xx qu'on ne peut pas encore prévoir compte aussi.

    Une IP déjà bannie n'est pas comptée.
    Son bannissement ne peut donc pas s'allonger pendant qu'il est actif.
    L'état de bannissement est celui décidé avant la route (`g.ip_banned`).

    À chaque comptage, les IP dont plus aucune erreur n'est récente sont oubliées.
    """
    global ip_blocklist_hits

    if not 400 <= response.status_code < 500:
        return response

    client_ip = _blocklist_target_ip()

    if client_ip is None or should_ignore_path(request.path):
        return response

    if g.get("ip_banned", False):
        return response

    now = time.time()
    ip_blocklist_hits, hits = register_hit(
        purge_stale_hits(
            ip_blocklist_hits,
            now,
            IP_BLOCKLIST_WINDOW_SECONDS
        ),
        client_ip,
        now,
        IP_BLOCKLIST_WINDOW_SECONDS
    )

    if hits >= IP_BLOCKLIST_THRESHOLD:
        try:
            banned_until = ip_blocklist_store.apply_ban(client_ip)
        except SQLAlchemyError as e:
            # Une erreur levée après la route serait journalisée une seconde
            # fois par Flask : la réponse 500 est donc renvoyée directement
            log_error(
                f"Bannissement de l'IP {client_ip} non enregistré : "
                f"base de données en défaut ({full_message_of(e)})"
            )
            return _server_error_response()

        banned_until_local = banned_until.astimezone()

        log(
            f"IP bannie jusqu'au {banned_until_local} après {hits} hits "
            f"dans la fenêtre : {client_ip}"
        )

    return response


# Pages, rendu et erreurs

@app.context_processor
def inject_app_info():
    """Données affichées par la coquille (index.html) : version, environnement,
    horaire de la synchro quotidienne."""
    hour = os.getenv("SYNC_HOUR", "0")
    minute = os.getenv("SYNC_MINUTE", "0")
    return {
        **_version_info(),
        "env_name": os.getenv("ENV", ""),
        "sync_schedule_time": f"{int(hour):02d}h{int(minute):02d}",
    }


@app.route("/")
def index():
    """Page d'accueil avec configuration"""
    return render_template("index.html")


@app.route("/wip")
def wip() -> Response:
    """Ancienne adresse du front Vue, redirigée temporairement vers l'accueil."""
    log("[REDIRECTION /wip] Accès à /wip, redirigé vers /")
    return redirect(url_for("index"))


@app.errorhandler(ConfigNotFoundError)
def handle_config_not_found(e: ConfigNotFoundError):
    """Réponse 404 unique pour une configuration absente en base."""
    return error_response(str(e), 404)


@app.errorhandler(HTTPException)
def handle_http_exception(e: HTTPException):
    """Erreurs HTTP en JSON sous /api, rendu HTML conservé ailleurs."""
    if not request.path.startswith("/api/"):
        return e
    return error_response(str(e.description), int(e.code or 500))


@app.context_processor
def inject_help_links():
    return {
        "help_links": {
            "faq": HELP_LINK_FAQ,
            "token_api": HELP_LINK_DN_TOKEN_API,
            "grist_api_key": HELP_LINK_GRIST_API_KEY,
        }
    }


def vite_asset(entry: str = "src/main.js") -> dict[str, str | None]:
    # Le mode debug se lit dans l'environnement, pas dans `app.debug` : sous
    # gunicorn (`app:app`), aucun `socketio.run` ne pose `app.debug`.
    if os.getenv("FLASK_DEBUG", "False").lower() == "true":
        return {"js": f"{VITE_DEV_ORIGIN}/{entry}", "css": None}

    manifest_path = Path("static/dist/.vite/manifest.json")
    manifest = json.loads(manifest_path.read_text())
    entry_data = manifest[entry]
    css_list = entry_data.get("css", [])

    return {
        "js": url_for(
            "static",
            filename=f"dist/{entry_data['file']}"
        ),
        "css": url_for(
            "static",
            filename=f"dist/{css_list[0]}"
        ) if css_list else None,
    }


app.jinja_env.globals["vite_asset"] = vite_asset

# Cycle de vie du scheduler

def _mark_configs_used(otp_config_ids: Iterable[int]) -> None:
    """
    Note que le client de la requête en cours utilise ces configurations.

    Sans IP exploitable, rien n'est noté. Un échec est journalisé sans faire
    échouer la route : la trace sert l'exploitation, pas l'utilisateur.
    """
    client_ip = resolve_client_ip(request.headers)

    if client_ip is None:
        return

    try:
        config_usage.mark_used(client_ip, otp_config_ids)
    except Exception as e:
        log_error(
            f"Utilisation des configurations non enregistrée pour l'IP {client_ip} : {full_message_of(e)}"
        )
def _shutdown_background_tasks() -> None:
    """
    Arrêt à la sortie du process : le scheduler d'abord, pour qu'aucun job
    n'enfile pendant l'arrêt, puis le séquenceur, qui n'attend que la synchro
    en cours (redéploiement pendant une longue file).
    """
    if scheduler.running:
        scheduler.shutdown(wait=True)
    sequencer.shutdown(cancel_pending=True)
    sync_manager.shutdown_series()


# Démarrage du scheduler au niveau module : c'est le seul endroit commun à
# tous les modes de service (gunicorn importe `app:app`). Seul le processus
# qui sert l'appli importe ce module : l'arbiter gunicorn ne l'importe jamais,
# aucun cron ne part donc deux fois.
if not scheduler.running:
    scheduler.start()
    register_daily_sync_job(sync_manager)
    log("Scheduler APScheduler démarré au chargement du module")
    # Pas atexit.register : à la sortie, Python attend la fin des threads du
    # pool (qui exécutent alors toute la file) avant les handlers atexit.
    # threading._register_atexit (API privée) passe avant cette attente, et
    # avant le handler du pool, enregistré plus tôt (ordre inverse).
    threading._register_atexit(_shutdown_background_tasks)


# --- Fonctions privées ---


def _blocklist_target_ip() -> str | None:
    """
    Adresse IP à prendre en compte pour la blocklist.

    Retourne None si elle n'est pas exploitable ou si elle est en liste
    blanche, pour que les deux hooks partagent exactement le même filtre.
    """
    client_ip = resolve_client_ip(request.headers)

    if client_ip is None or is_whitelisted(client_ip, ip_blocklist_whitelist):
        return None

    return client_ip


def _server_error_response() -> Response:
    """
    Réponse 500, au même format que celle d'une erreur non rattrapée
    (JSON sous /api, page HTML ailleurs).
    """
    return app.make_response(handle_http_exception(InternalServerError()))


def _version_info() -> dict[str, str]:
    """Version affichée et lien vers son entrée du CHANGELOG."""
    version = os.getenv("APP_VERSION")
    if not version:
        return {"version_display": "v inconnu", "release_url": "#"}

    version_clean = version[1:] if version.startswith("v") else version
    fallback_anchor = version_clean.replace(".", "")

    # 0.6 → 0\.6(\.0)?
    version_pattern = re.escape(version_clean)
    if version_clean.count(".") == 1:
        version_pattern += r"(?:\.0)?"

    pattern = re.compile(
        rf"^## \[(?P<version>{version_pattern})\]\([^)]+\) \((?P<date>\d{{4}}-\d{{2}}-\d{{2}})\)"
    )

    anchor = fallback_anchor

    try:
        with open(CHANGELOG_PATH, encoding="utf-8") as f:
            for line in f:
                match = pattern.match(line)
                if match:
                    version_from_title = match.group("version").replace(".", "")
                    date = match.group("date")
                    anchor = f"{version_from_title}-{date}"
                    break
    except FileNotFoundError:
        pass

    return {
        "version_display": f"v {version_clean}",
        "release_url": f"{GITHUB_CHANGELOG_BASE_URL}#{anchor}",
    }

