"""Singletons partagés de l'application.

`app.py` et les blueprints `api/` importent depuis ce module : les blueprints
ont besoin de ces objets, et `app.py` importe les blueprints — tout définir ici
évite les imports circulaires (ticket #662).
"""

from collections.abc import Iterable

from flask import request

from configuration.config_manager import ConfigManager
from configuration.config_usage import ConfigUsage
from security.ip_blocklist import resolve_client_ip
from sync.live_tracking import socketio
from sync.scheduled_sync import scheduler
from sync.sequencer import sequencer
from sync.sync_manager import SyncManager
from utils.constants import DATABASE_URL
from utils.log import full_message_of, log_error

__all__ = [
    "config_manager",
    "mark_configs_used",
    "scheduler",
    "sequencer",
    "socketio",
    "sync_manager",
]

config_manager = ConfigManager(DATABASE_URL)
sync_manager = SyncManager(notify_callback=socketio.emit)

config_usage = ConfigUsage()


def mark_configs_used(otp_config_ids: Iterable[int]) -> None:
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
