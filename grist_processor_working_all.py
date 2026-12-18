import os
import sys

from dotenv import load_dotenv

from dn.client import PAGE_SIZE_DOSSIERS_MAX
from grist.client import GristClient
from grist.exceptions import GristReadError
from sync.pipeline import process_demarche_for_grist_optimized
from utils.constants import EXIT_CODE_GRIST_READ_ERROR
from utils.log import log, log_error, log_api_timings

def main():
    load_dotenv()

    # Récupérer les variables d'environnement
    demarche_number = os.getenv("DEMARCHE_NUMBER")
    grist_base_url = os.getenv("GRIST_BASE_URL")
    grist_api_key = os.getenv("GRIST_API_KEY")
    grist_doc_id = os.getenv("GRIST_DOC_ID")

    # Vérifier la configuration Grist
    if not all([grist_base_url, grist_api_key, grist_doc_id]):
        log_error("Configuration Grist incomplète")
        log("Assurez-vous d'avoir défini GRIST_BASE_URL, GRIST_API_KEY et GRIST_DOC_ID")
        return 1

    # Masquer partiellement la clé API par sécurité
    api_key_masked = (
        grist_api_key[:4] + "..." + grist_api_key[-4:]
        if len(grist_api_key) > 8
        else "***"
    )
    log("Configuration Grist:")
    log(f"  URL de base: {grist_base_url}")
    log(f"  Clé API: {api_key_masked}")
    log(f"  ID du document: {grist_doc_id}")

    # Vérifier le numéro de démarche
    if not demarche_number:
        log_error("DEMARCHE_NUMBER non défini")
        return 1

    try:
        # Convertir le numéro de démarche en entier
        demarche_number = int(demarche_number)
        log(f"Traitement de la démarche: {demarche_number}")
    except ValueError:
        log_error("DEMARCHE_NUMBER doit être un nombre entier")
        return 1

    # Initialiser le client Grist
    client = GristClient(grist_base_url, grist_api_key, grist_doc_id)

    # Récupérer les autres paramètres
    parallel = os.getenv("PARALLEL", "true").lower() == "true"
    batch_size = int(os.getenv("BATCH_SIZE", PAGE_SIZE_DOSSIERS_MAX))
    max_workers = int(os.getenv("MAX_WORKERS", "3"))

    # Traiter la démarche avec la fonction optimisée
    try:
        success = process_demarche_for_grist_optimized(
            client,
            demarche_number,
            parallel=parallel,
            batch_size=batch_size,
            max_workers=max_workers,
        )
    except GristReadError as e:
        # Lecture en échec : on s'arrête sans émettre les dates de la synchro
        # suivante, qui repartira des mêmes dates et rejouera le delta.
        log_error(
            f"{e}. Synchronisation interrompue pour ne pas créer de doublons ; "
            "elle reprendra au prochain lancement."
        )
        return EXIT_CODE_GRIST_READ_ERROR
    finally:
        log_api_timings()

    if success:
        log(f"Traitement de la démarche {demarche_number} terminé avec succès")
        return 0
    else:
        log_error(f"Échec du traitement de la démarche {demarche_number}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
