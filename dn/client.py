import os
import re
from collections.abc import Iterator
from typing import Any, Dict, List

import requests
from dotenv import load_dotenv

from dn.constants import DISPLAY_CHAMP_TYPES
from dn.exceptions import (
    DemarcheAccessError,
    DemarcheNoAccessError,
    DnGraphQLError,
    DnTokenNotConfiguredError,
    DnUnavailableError,
)
from dn.extract import get_clean_schema, get_no_data_descriptor_ids
from utils.constants import DEMARCHES_API_URL
from utils.log import full_message_of, log, log_error
from utils.rate_limited_session import RateLimitedSession, build_rate_limited_session
from utils.timing import timed

load_dotenv()
API_TOKEN = os.getenv("DEMARCHES_API_TOKEN") or ""

PAGE_SIZE_DOSSIERS_MAX = 100
# Dossiers lus pour déterminer la nature des pièces justificatives
# (un dossier sur une ancienne révision peut ne pas porter toutes les PJ)
PJ_OCR_SAMPLE_SIZE = 10

# Requêtes GraphQL (fragmentées en quelques constantes)
# Pour les fragments communs
COMMON_FRAGMENTS = """
fragment PersonneMoraleFragment on PersonneMorale {
    siret
    siegeSocial
    naf
    libelleNaf
    address {
        ...AddressFragment
    }
    entreprise {
        siren
        raisonSociale
        nomCommercial

        capitalSocial
        codeEffectifEntreprise
        formeJuridique
        formeJuridiqueCode
        numeroTvaIntracommunautaire
        dateCreation
        etatAdministratif
    }

    association {
        rna
        titre
        objet
        dateCreation
        dateDeclaration
        datePublication
    }
}

fragment PersonneMoraleIncompleteFragment on PersonneMoraleIncomplete {
    siret
}

fragment PersonnePhysiqueFragment on PersonnePhysique {
    civilite
    nom
    prenom
    email
}

fragment AddressFragment on Address {
    label
    type
    streetAddress
    streetNumber
    streetName
    postalCode
    cityName
    cityCode
    departmentName
    departmentCode
    regionName
    regionCode
}

fragment FileFragment on File {
    __typename
    filename
    contentType
    checksum
    byteSize: byteSizeBigInt
    url
    createdAt
}

fragment GeoAreaFragment on GeoArea {
    id
    source
    description
    geometry @include(if: $includeGeometry) {
        type
        coordinates
    }
    ... on ParcelleCadastrale {
        commune
        numero
        section
        prefixe
        surface
    }
}
"""

# Pour les types spécialisés
SPECIALIZED_FRAGMENTS = """
fragment PaysFragment on Pays {
    name
    code
}

fragment RegionFragment on Region {
    name
    code
}

fragment DepartementFragment on Departement {
    name
    code
}

fragment EpciFragment on Epci {
    name
    code
}

fragment CommuneFragment on Commune {
    name
    code
    postalCode
}

fragment RNFFragment on RNF {
    id
    title
    address {
        ...AddressFragment
    }
}

fragment EngagementJuridiqueFragment on EngagementJuridique {
    montantEngage
    montantPaye
}
"""

# Pour les champs
CHAMP_FRAGMENTS = """
fragment RootChampFragment on Champ {
    ... on RepetitionChamp {
        rows {
            id
            champs {
                ...ChampFragment
                ... on CarteChamp {
                    geoAreas {
                        ...GeoAreaFragment
                    }
                }
                ... on DossierLinkChamp {
                    dossier {
                        id
                        number
                        state
                    }
                }
            }
        }
    }
    ... on CarteChamp {
        geoAreas {
            ...GeoAreaFragment
        }
    }
    ... on DossierLinkChamp {
        dossier {
            id
            number
            state
        }
    }
}

fragment ChampFragment on Champ {
    id
    champDescriptorId
    __typename
    label
    stringValue
    updatedAt
    prefilled
    ... on DateChamp {
        date
    }
    ... on DatetimeChamp {
        datetime
    }
    ... on CheckboxChamp {
        checked: value
    }
    ... on YesNoChamp {
        selected: value
    }
    ... on DecimalNumberChamp {
        decimalNumber: value
    }
    ... on IntegerNumberChamp {
        integerNumber: value
    }
    ... on CiviliteChamp {
        civilite: value
    }
    ... on LinkedDropDownListChamp {
        primaryValue
        secondaryValue
    }
    ... on MultipleDropDownListChamp {
        values
    }
    ... on PieceJustificativeChamp {
        files {
            ...FileFragment
        }
        columns {
            __typename
            id
            label
            ... on TextColumn {
                value
            }
            ... on EnumColumn {
                value
            }
            ... on DateColumn {
                dateValue: value
            }
            ... on IntegerColumn {
                integerValue: value
            }
            ... on DecimalColumn {
                decimalValue: value
            }
        }
    }
    ... on AddressChamp {
        address {
            ...AddressFragment
        }
        commune {
            ...CommuneFragment
        }
        departement {
            ...DepartementFragment
        }
    }
    ... on EpciChamp {
        epci {
            ...EpciFragment
        }
        departement {
            ...DepartementFragment
        }
    }
    ... on CommuneChamp {
        commune {
            ...CommuneFragment
        }
        departement {
            ...DepartementFragment
        }
    }
    ... on DepartementChamp {
        departement {
            ...DepartementFragment
        }
    }
    ... on RegionChamp {
        region {
            ...RegionFragment
        }
    }
    ... on PaysChamp {
        pays {
            ...PaysFragment
        }
    }
    ... on SiretChamp {
        etablissement {
            ...PersonneMoraleFragment
        }
    }
    ... on RNFChamp {
        rnf {
            ...RNFFragment
        }
        commune {
            ...CommuneFragment
        }
        departement {
            ...DepartementFragment
        }
    }
    ... on EngagementJuridiqueChamp {
        engagementJuridique {
            ...EngagementJuridiqueFragment
        }
    }
}
"""

PAGE_INFO_FRAGMENT = """
fragment PageInfoFragment on PageInfo {
    hasPreviousPage
    hasNextPage
    startCursor
    endCursor
}
"""

# Fragment dossier détaillé, partagé par la requête unitaire et la requête paginée
# (utilise les variables $include* que chaque requête doit déclarer)
DOSSIER_FRAGMENT = """
fragment DossierFragment on Dossier {
    __typename
    id
    number
    archived
    prefilled
    state
    dateDerniereModification
    dateDepot
    datePassageEnConstruction
    datePassageEnInstruction
    dateTraitement
    dateExpiration
    dateSuppressionParUsager
    dateDerniereCorrectionEnAttente @include(if: $includeCorrections)
    dateDerniereModificationChamps
    dateAccuseLectureAgreement
    dateDerniereModificationAnnotations
    motivation
    usager {
        email
    }
    prenomMandataire
    nomMandataire
    deposeParUnTiers
    connectionUsager
    groupeInstructeur {
        id
        number
        label
    }
    demandeur {
        __typename
        ...PersonnePhysiqueFragment
        ...PersonneMoraleFragment
        ...PersonneMoraleIncompleteFragment
    }
    instructeurs @include(if: $includeInstructeurs) {
        id
        email
    }
    traitements @include(if: $includeTraitements) {
        state
        event
        emailAgentTraitant
        dateTraitement
        motivation
    }
    champs @include(if: $includeChamps) {
        ...ChampFragment
        ...RootChampFragment
    }
    annotations @include(if: $includeAnotations) {
        ...ChampFragment
        ...RootChampFragment
    }
    labels {
        id
        name
        color
    }
    avis @include(if: $includeAvis) {
        id
        question
        questionLabel
        questionAnswer
        reponse
        attachments {
            filename
        }
        dateQuestion
        dateReponse
        claimant {
            email
        }
        expert {
            email
        }
    }
}
"""

# Requête paginée des dossiers DÉTAILLÉS
# (une page = la connexion `dossiers` complète, avec champs, annotations, avis…).
# La connexion est atteinte depuis la démarche ou depuis un groupe instructeur :
# DN expose les mêmes arguments de filtrage sur les deux racines.
# Attention : DN ignore `createdSince` dès que `updatedSince` est renseigné.
_DOSSIERS_DETAILLE_TEMPLATE = """
query getDossiersPage(
    __ROOT_VARIABLE__: Int!
    $first: Int!
    $afterCursor: String = null
    $updatedSince: ISO8601DateTime = null
    $createdSince: ISO8601DateTime = null
    $state: DossierState = null
    $includeChamps: Boolean = true
    $includeAnotations: Boolean = true
    $includeGeometry: Boolean = true
    $includeTraitements: Boolean = true
    $includeInstructeurs: Boolean = true
    $includeAvis: Boolean = true
    $includeCorrections: Boolean = true
) {
    __ROOT_FIELD__ {
        dossiers(
            first: $first
            after: $afterCursor
            updatedSince: $updatedSince
            createdSince: $createdSince
            state: $state
        ) {
            pageInfo {
                ...PageInfoFragment
            }
            nodes {
                ...DossierFragment
            }
        }
    }
}

"""
_DOSSIERS_DETAILLE_FRAGMENTS = (
    DOSSIER_FRAGMENT
    + PAGE_INFO_FRAGMENT
    + COMMON_FRAGMENTS
    + SPECIALIZED_FRAGMENTS
    + CHAMP_FRAGMENTS
)

query_dossiers_detaille = (
    _DOSSIERS_DETAILLE_TEMPLATE.replace("__ROOT_VARIABLE__", "$demarcheNumber").replace(
        "__ROOT_FIELD__", "demarche(number: $demarcheNumber)"
    )
    + _DOSSIERS_DETAILLE_FRAGMENTS
)

query_groupe_dossiers_detaille = (
    _DOSSIERS_DETAILLE_TEMPLATE.replace("__ROOT_VARIABLE__", "$groupeNumber").replace(
        "__ROOT_FIELD__", "groupeInstructeur(number: $groupeNumber)"
    )
    + _DOSSIERS_DETAILLE_FRAGMENTS
)

# Numéros de tous les groupes instructeurs d'une démarche (sans argument
# `closed` : groupes actifs et fermés)
query_demarche_groupe_numbers = """
query getDemarcheGroupeNumbers($demarcheNumber: Int!) {
    demarche(number: $demarcheNumber) {
        groupeInstructeurs {
            number
        }
    }
}
"""

# SESSION GLOBALE (créée une seule fois)
_session: RateLimitedSession | None = None

# Configuration du rate limiting réactif des appels à l'API Démarches Numériques,
# surchargeable via variables d'environnement.
# Le retry 429 est assuré par utils.rate_limited_session.RateLimitedSession ;
# les constantes ci-dessous lui sont injectées à la création de la session.
#
# En-têtes d'une réponse 429 de l'API DN (voir rack_attack.rb côté DN) :
#   Retry-After        : secondes à attendre avant de relancer
#   RateLimit-Reset    : timestamp epoch (s) de fin de fenêtre (le plus fiable)
#   RateLimit-Remaining: vaut "0" sur un 429
#   RateLimit-Limit    : non transmis par l'API
DEMARCHES_MAX_429_RETRIES = max(1, int(os.getenv("DEMARCHES_MAX_429_RETRIES", "3")))
DEMARCHES_FALLBACK_429_DELAY = int(os.getenv("DEMARCHES_FALLBACK_429_DELAY", "60"))
DEMARCHES_MAX_RANDOM_DELAY_SECONDS = int(
    os.getenv("DEMARCHES_MAX_RANDOM_DELAY_SECONDS", "5")
)


def get_session_with_retries() -> RateLimitedSession:
    """
    Retourne une session HTTP avec retry (singleton).
    La session est créée une seule fois et réutilisée.
    """
    global _session

    if _session is None:
        _session = build_rate_limited_session(
            max_retries=DEMARCHES_MAX_429_RETRIES,
            fallback_delay=DEMARCHES_FALLBACK_429_DELAY,
            max_random_delay=DEMARCHES_MAX_RANDOM_DELAY_SECONDS,
        )

    return _session


@timed("get_dossier_per_page", "ds")
def get_dossier_per_page(
    session: requests.Session,
    headers: dict[str, str],
    variables: dict[str, Any],
    cursor: str | None,
    query: str = query_dossiers_detaille,
) -> dict[str, Any]:
    """Requête d'une page de dossiers détaillés, chronométrée par page."""
    response = session.post(
        DEMARCHES_API_URL,
        json={
            "query": query,
            "variables": {**variables, "afterCursor": cursor},
        },
        headers=headers,
    )
    response.raise_for_status()
    return response.json()


def iter_demarche_dossier_pages(
    demarche_number: int,
    session: requests.Session | None = None,
    page_size: int = PAGE_SIZE_DOSSIERS_MAX,
    updated_since: str | None = None,
    groupe_number: int | None = None,
    state: str | None = None,
    created_since: str | None = None,
) -> Iterator[list[dict[str, Any]]]:
    """
    Parcourt les dossiers d'une démarche PAGE PAR PAGE, en renvoyant des dossiers
    DÉTAILLÉS (champs, annotations, avis, traitements, géométrie des pièces jointes).

    Chaque page est rendue dès sa réception : le consommateur peut l'écrire (Grist)
    avant que la suivante soit demandée, et la mémoire reste bornée à une page,
    quel que soit le nombre de dossiers de la démarche.

    Filtres appliqués par DN (tous optionnels) : `groupe_number` interroge le
    groupe instructeur au lieu de la démarche, `state` ne retient qu'un statut,
    `created_since` borne la date de dépôt. DN ignore `created_since` quand
    `updated_since` est renseigné.

    Yield:
        list[dict[str, Any]]: une page de dossiers, filtrés des champs
        d'affichage (en-têtes de section, explications).
    """
    if not API_TOKEN:
        raise DnTokenNotConfiguredError("Le token d'API n'est pas configuré.")

    page_size = min(page_size, PAGE_SIZE_DOSSIERS_MAX)

    if session is None:
        session = get_session_with_retries()

    headers = {
        "Authorization": f"Bearer {API_TOKEN}",
        "Content-Type": "application/json",
    }

    if groupe_number is None:
        query = query_dossiers_detaille
        root_variables = {"demarcheNumber": demarche_number}
    else:
        query = query_groupe_dossiers_detaille
        root_variables = {"groupeNumber": groupe_number}

    scope = _pagination_scope(groupe_number, state)

    variables = {
        **root_variables,
        "first": page_size,
        "updatedSince": updated_since,
        "createdSince": created_since,
        "state": state,
        "includeChamps": True,
        "includeAnotations": True,
        "includeGeometry": True,
        "includeTraitements": True,
        "includeInstructeurs": True,
        "includeAvis": True,
        "includeCorrections": True,
    }

    page_num = 0
    has_next_page = True
    cursor = None
    while has_next_page:
        page_num += 1
        result = get_dossier_per_page(session, headers, variables, cursor, query)

        # Les dossiers en accès refusé n'apparaissent pas dans la page : on ignore
        # l'erreur et on poursuit, les autres dossiers restant exploitables.
        # Le message de l'API nomme le dossier masqué, on le restitue tel quel.
        if "errors" in result:
            messages = [e.get("message", "") for e in result["errors"]]
            if any("permissions" not in message for message in messages):
                raise DnGraphQLError(messages)
            log(
                f"[DOSSIERS] {len(messages)} dossier(s) masqué(s) par les "
                f"permissions : {', '.join(messages)}"
            )

        data = result.get("data") or {}
        has_next_page, cursor_suivant = _page_info(data)
        page = [_strip_display_champs(node) for node in _dossier_nodes(data)]

        if page:
            log(f"[DOSSIERS] Page {page_num}{scope} : {len(page)} dossier(s) reçu(s)")
            yield page

        if not has_next_page:
            return

        # Un curseur qui n'avance pas ferait boucler sur la même page
        if cursor_suivant == cursor:
            log_error(
                f"[DOSSIERS] Curseur inchangé après la page {page_num} "
                "(démarche inexistante ou dossiers tous inaccessibles) : arrêt"
            )
            return
        cursor = cursor_suivant


def iter_filtered_dossier_pages(
    demarche_number: int,
    groupe_numbers: list[int] | None = None,
    states: list[str] | None = None,
    updated_since: str | None = None,
    created_since: str | None = None,
    page_size: int = PAGE_SIZE_DOSSIERS_MAX,
    session: requests.Session | None = None,
) -> Iterator[list[dict[str, Any]]]:
    """
    Parcourt page par page les dossiers détaillés d'une démarche en laissant DN
    appliquer les filtres de groupe instructeur et de statut.

    DN n'accepte qu'un groupe et qu'un statut par requête : une pagination est
    faite par couple (groupe, statut). Sans groupe ni statut, une seule
    pagination sur la démarche, comme `iter_demarche_dossier_pages`.

    Un dossier n'est rendu qu'une fois : il peut réapparaître dans une autre
    sous-requête (changement de statut pendant le parcours) ou sur la page
    suivante (dossier modifié pendant le parcours, l'ordre de pagination suivant
    la date de modification quand `updated_since` est renseigné).

    Les groupes absents de la démarche (groupe supprimé, numéro erroné) sont
    écartés avant le parcours : DN répondrait par une erreur qui interromprait
    toute la synchronisation. Si la liste des groupes ne peut pas être lue,
    l'exception est levée avant la première page.
    """
    groupes_to_query: list[int | None] = [None]
    if groupe_numbers:
        known_numbers = get_demarche_groupe_numbers(demarche_number, session=session)
        unknown_numbers = [n for n in groupe_numbers if n not in known_numbers]
        if unknown_numbers:
            log_error(
                f"[DOSSIERS] Groupe(s) instructeur(s) absent(s) de la démarche "
                f"{demarche_number}, ignoré(s) : {unknown_numbers}"
            )
        groupes_to_query = [n for n in groupe_numbers if n in known_numbers]
        if not groupes_to_query:
            return

    seen_numbers: set[int] = set()
    skipped_count = 0

    for groupe_number in groupes_to_query:
        for state in states or [None]:
            pages = iter_demarche_dossier_pages(
                demarche_number,
                session=session,
                page_size=page_size,
                updated_since=updated_since,
                groupe_number=groupe_number,
                state=state,
                created_since=created_since,
            )
            for page in pages:
                new_dossiers = []
                for dossier in page:
                    if dossier["number"] in seen_numbers:
                        skipped_count += 1
                        continue
                    seen_numbers.add(dossier["number"])
                    new_dossiers.append(dossier)
                if new_dossiers:
                    yield new_dossiers

    if skipped_count:
        log(f"[DOSSIERS] {skipped_count} dossier(s) déjà reçu(s) ignoré(s)")


def get_demarche_groupe_numbers(
    demarche_number: int, session: requests.Session | None = None
) -> set[int]:
    """
    Numéros de tous les groupes instructeurs de la démarche, fermés compris.

    Contrairement à `get_groups`, lève une exception quand la liste ne peut pas
    être lue : une liste vide ferait écarter à tort tous les groupes filtrés.
    """
    result = _post_graphql(
        query_demarche_groupe_numbers,
        {"demarcheNumber": demarche_number},
        session=session,
    )

    demarche = (result.get("data") or {}).get("demarche")
    if demarche is None:
        raise DemarcheNoAccessError(
            f"Démarche {demarche_number} inaccessible : groupes instructeurs illisibles"
        )

    return {groupe["number"] for groupe in demarche["groupeInstructeurs"]}


def get_deleted_dossiers(
    demarche_number: int, deleted_since: str = None
) -> List[Dict[str, Any]]:
    """
    Récupère les dossiers supprimés d'une démarche, en réunissant :
    - deletedDossiers : suppression définitive (`definitive` vrai)
    - pendingDeletedDossiers : dossier à la corbeille, encore restaurable mais déjà
    invisible pour les instructeurs dans DN (`definitive` faux).
    Pagination complète sur les deux connexions.
    deleted_since (ISO8601) limite deletedDossiers aux suppressions récentes.
    """
    if not deleted_since:
        deleted_since = None

    all_deleted = []

    # --- deletedDossiers (suppression confirmée) ---
    query_deleted = """
    query getDeletedDossiers($demarcheNumber: Int!, $first: Int, $after: String, $since: ISO8601DateTime) {
        demarche(number: $demarcheNumber) {
            deletedDossiers(first: $first, after: $after, deletedSince: $since) {
                pageInfo { hasNextPage endCursor }
                nodes { number dateSupression state reason }
            }
        }
    }
    """
    variables = {
        "demarcheNumber": demarche_number,
        "first": 100,
        "since": deleted_since,
    }
    for page in _iter_connection_pages(query_deleted, variables, "deletedDossiers"):
        all_deleted.extend({**dossier, "definitive": True} for dossier in page)

    # --- pendingDeletedDossiers (en attente, mais déjà invisible pour les instructeurs) ---
    query_pending = """
    query getPendingDeletedDossiers($demarcheNumber: Int!, $first: Int, $after: String) {
        demarche(number: $demarcheNumber) {
            pendingDeletedDossiers(first: $first, after: $after) {
                pageInfo { hasNextPage endCursor }
                nodes { number dateSupression state reason }
            }
        }
    }
    """
    variables = {"demarcheNumber": demarche_number, "first": 100}
    for page in _iter_connection_pages(
        query_pending, variables, "pendingDeletedDossiers"
    ):
        all_deleted.extend({**dossier, "definitive": False} for dossier in page)

    return all_deleted


def get_groups(
    api_token: str | None, demarche_number: str | None
) -> list[tuple[int, str]]:
    """Récupère les groupes instructeurs disponibles pour une démarche"""
    if not all([api_token, demarche_number]):
        return []

    try:
        query = """
        query getDemarche($demarcheNumber: Int!) {
            demarche(number: $demarcheNumber) {
                groupeInstructeurs {
                    id
                    number
                    label
                }
            }
        }
        """

        result = _post_graphql(
            query,
            {"demarcheNumber": int(demarche_number)},
            token=api_token,
            timeout=10,
        )

        groupes = (
            result.get("data", {}).get("demarche", {}).get("groupeInstructeurs", [])
        )
        return [(groupe.get("number"), groupe.get("label")) for groupe in groupes]

    except Exception as e:
        log_error(f"Erreur lors de la récupération des groupes instructeurs: {full_message_of(e)}")
        return []


def require_demarche_access(
    api_token: str, demarche_number: str | int
) -> dict[str, Any]:
    """
    Démarche (identifiant, numéro, titre), si le jeton y a accès.

    Un refus de DN lève DemarcheNoAccessError ; DN sans réponse exploitable
    lève DnUnavailableError. Requête unique, sans relance : l'appelant attend
    la réponse.
    """
    if not demarche_number:
        raise DemarcheNoAccessError("Numéro de démarche manquant")

    if not api_token:
        raise DemarcheNoAccessError("Token API non fourni")

    try:
        number = int(demarche_number)
    except (TypeError, ValueError):
        raise DemarcheNoAccessError(
            f"Numéro de démarche invalide : {demarche_number}"
        ) from None

    query = """
    query getDemarche($demarcheNumber: Int!) {
        demarche(number: $demarcheNumber) {
            id
            number
            title
        }
    }
    """
    try:
        with requests.Session() as session:
            result = _post_graphql(
                query,
                {"demarcheNumber": number},
                session=session,
                token=api_token,
                timeout=10,
            )
    except requests.Timeout as error:
        raise DnUnavailableError(
            "Démarches numériques indisponible : délai dépassé", detail=str(error)
        ) from error
    except requests.HTTPError as error:
        raise _http_access_error(error) from error
    except DnGraphQLError as error:
        raise DemarcheNoAccessError(
            "Le jeton API ne permet pas d'accéder à cette démarche "
            "(jeton invalide ou expiré, ou démarche introuvable)",
            detail=f"Erreur API: {'; '.join(error.messages)}",
        ) from error
    except requests.RequestException as error:
        raise DnUnavailableError(
            "Démarches numériques indisponible : connexion impossible",
            detail=str(error),
        ) from error

    data = result.get("data") if isinstance(result, dict) else None
    if not isinstance(data, dict) or "demarche" not in data:
        raise DnUnavailableError("Démarches numériques a renvoyé une réponse inattendue")
    if not data["demarche"]:
        raise DemarcheNoAccessError(f"Démarche {demarche_number} non trouvée.")

    return data["demarche"]


def get_demarche_instructeurs(demarche_number: int) -> list[dict[str, Any]]:
    """
    Récupère tous les instructeurs de la démarche organisés par groupe

    Returns:
        Liste de dictionnaires, 1 par instructeur
    """

    query = """
    query getDemarche($demarcheNumber: Int!) {
      demarche(number: $demarcheNumber) {
        groupeInstructeurs {
          id
          number
          label
          instructeurs {
            id
            email
          }
        }
      }
    }
    """

    result = _post_graphql(query, {"demarcheNumber": demarche_number})
    demarche = result.get("data", {}).get("demarche", {})
    groupes = demarche.get("groupeInstructeurs", [])

    instructeurs_list = []
    for groupe in groupes:
        for instructeur in groupe.get("instructeurs", []):
            instructeurs_list.append(
                {
                    "groupe_instructeur_id": groupe.get("id"),
                    "groupe_instructeur_number": groupe.get("number"),
                    "groupe_instructeur_label": groupe.get("label"),
                    "instructeur_id": instructeur.get("id"),
                    "instructeur_email": instructeur.get("email"),
                }
            )

    return instructeurs_list


def get_pj_ocr_columns(demarche_number: int) -> dict[str, list[tuple[str, str]]]:
    """
    Sous-colonnes OCR de chaque pièce justificative de la démarche, blocs
    répétables inclus : {champDescriptorId: [(libellé DN, type DN), ...]}
    (ex. ("RIB – IBAN", "TextColumn")).

    DN ne les expose pas sur les descripteurs mais sur les champs : leur liste
    dépend de la nature de la PJ et est renvoyée même sans valeur OCR. On les
    lit donc sur un échantillon de dossiers. Une PJ sans OCR a une liste vide.
    Retourne {} si la démarche n'a aucun dossier ou en cas d'erreur.
    """
    query = """
    query getPjOcrColumns($demarcheNumber: Int!, $first: Int!) {
        demarche(number: $demarcheNumber) {
            dossiers(first: $first) {
                nodes {
                    champs {
                        __typename
                        champDescriptorId
                        ...PjColumns
                        ... on RepetitionChamp {
                            rows {
                                champs {
                                    __typename
                                    champDescriptorId
                                    ...PjColumns
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    fragment PjColumns on PieceJustificativeChamp {
        columns {
            __typename
            label
        }
    }
    """
    variables = {
        "demarcheNumber": int(demarche_number),
        "first": PJ_OCR_SAMPLE_SIZE,
    }

    try:
        result = _post_graphql(query, variables, timeout=30)

        dossiers = (
            ((result.get("data") or {}).get("demarche") or {}).get("dossiers") or {}
        ).get("nodes") or []
        ocr_columns: dict[str, list[tuple[str, str]]] = {}
        for dossier in dossiers:
            for champ in _with_repetition_champs(dossier.get("champs") or []):
                if champ.get("__typename") != "PieceJustificativeChamp":
                    continue
                columns = [
                    (column.get("label") or "", column.get("__typename"))
                    for column in champ.get("columns") or []
                    if column.get("__typename") != "AttachmentsColumn"
                ]
                descriptor_id = champ.get("champDescriptorId")
                if columns or descriptor_id not in ocr_columns:
                    ocr_columns[descriptor_id] = columns
        return ocr_columns

    except Exception as e:
        log_error(
            "Erreur lors de la récupération des sous-colonnes OCR des pièces "
            f"justificatives: {full_message_of(e)}"
        )
        return {}


def get_demarche_descriptors(demarche_number: int) -> dict[str, Any]:
    """
    Récupère la démarche avec les descripteurs de champs et d'annotations de sa
    révision active, sans dépendre des dossiers existants.

    Les erreurs GraphQL de permissions sont ignorées ; les autres erreurs,
    l'absence de démarche ou de révision active lèvent une exception.
    """
    query = """
    query getDemarcheSchema($demarcheNumber: Int!) {
        demarche(number: $demarcheNumber) {
            id
            number
            title
            activeRevision {
                id
                champDescriptors {
                    ...ChampDescriptorFragment
                    ... on RepetitionChampDescriptor {
                        champDescriptors {
                            ...ChampDescriptorFragment
                        }
                    }
                }
                annotationDescriptors {
                    ...ChampDescriptorFragment
                    ... on RepetitionChampDescriptor {
                        champDescriptors {
                            ...ChampDescriptorFragment
                        }
                    }
                }
            }
        }
    }

    fragment ChampDescriptorFragment on ChampDescriptor {
        __typename
        id
        type
        label
        description
        required
        ... on DropDownListChampDescriptor {
            options
            otherOption
        }
        ... on MultipleDropDownListChampDescriptor {
            options
        }
        ... on LinkedDropDownListChampDescriptor {
            options
        }
        ... on PieceJustificativeChampDescriptor {
            fileTemplate {
                filename
            }
        }
        ... on ExplicationChampDescriptor {
            collapsibleExplanationEnabled
            collapsibleExplanationText
        }
    }
    """
    result = _post_graphql(
        query,
        {"demarcheNumber": int(demarche_number)},
        tolerate_permissions=True,
    )

    if not result.get("data") or not result["data"].get("demarche"):
        raise DemarcheNoAccessError(
            f"Aucune donnée de démarche trouvée pour le numéro {demarche_number}"
        )

    demarche = result["data"]["demarche"]

    if not demarche.get("activeRevision"):
        raise DemarcheAccessError(
            f"Aucune révision active trouvée pour la démarche {demarche_number}"
        )

    return demarche


def get_clean_demarche_schema(demarche_number: int | str) -> dict[str, Any]:
    """
    Schéma d'une démarche, sans dépendre des dossiers existants : ses
    descripteurs de champs et d'annotations, sans les champs qui ne portent
    pas de données (titres de section, explications). Les ids de ces champs
    retirés sont fournis dans `metadata["no_data_ids"]`.
    """
    demarche = get_demarche_descriptors(demarche_number)

    # Les sous-colonnes OCR des PJ ne sont pas exposées par les descripteurs :
    # elles sont lues sur des dossiers pour create_columns_from_schema
    if _has_piece_justificative(demarche["activeRevision"]):
        demarche["pj_ocr_columns"] = get_pj_ocr_columns(demarche_number)

    # Ids relevés avant le nettoyage, qui retire ces champs du schéma
    no_data_ids = get_no_data_descriptor_ids(demarche)
    schema = get_clean_schema(demarche)
    schema["metadata"] = {"no_data_ids": no_data_ids}

    active_revision = schema["activeRevision"]
    log(
        f"Schéma récupéré (révision {active_revision.get('id')}) : "
        f"{len(active_revision.get('champDescriptors', []))} champs, "
        f"{len(active_revision.get('annotationDescriptors', []))} annotations, "
        f"{len(no_data_ids)} champs sans données retirés"
    )

    return schema


def get_demandeur_type(demarche_number: int) -> str | None:
    """
    Type de demandeur de la démarche (PersonnePhysique ou PersonneMorale), lu
    sur son premier dossier.

    Retourne "PersonneMorale" par défaut (aucun dossier, erreur réseau) et
    None si l'API répond par des erreurs GraphQL.
    """
    query = """
    query getFirstDossier($demarcheNumber: Int!) {
        demarche(number: $demarcheNumber) {
            id
            dossiers(first: 1) {
                nodes {
                    id
                    demandeur {
                        __typename
                    }
                }
            }
        }
    }
    """
    try:
        result = _post_graphql(
            query, {"demarcheNumber": int(demarche_number)}, timeout=30
        )
    except DnGraphQLError as e:
        log(
            f"⚠️  Erreur lors de la détection du type de demandeur pour la démarche "
            f"{demarche_number}: {e}"
        )
        return None
    except Exception as e:
        log(f"❌ Erreur lors de la détection du type: {full_message_of(e)}")
        return "PersonneMorale"

    dossiers = (
        ((result.get("data") or {}).get("demarche") or {}).get("dossiers") or {}
    ).get("nodes") or []

    if dossiers:
        demandeur_type = (dossiers[0].get("demandeur") or {}).get("__typename")
        if demandeur_type == "PersonneMoraleIncomplete":
            # PersonneMoraleIncomplete est traité comme PersonneMorale
            return "PersonneMorale"
        if demandeur_type in ["PersonnePhysique", "PersonneMorale"]:
            return demandeur_type

    # Aucun dossier trouvé
    log(
        f"ℹ️  Aucun dossier trouvé pour la démarche {demarche_number}, "
        "type par défaut: PersonneMorale"
    )
    return "PersonneMorale"


# --- Helpers privés (module) ---
def _has_piece_justificative(active_revision: dict[str, Any]) -> bool:
    """Indique si la révision contient au moins une pièce justificative, blocs inclus."""
    descriptors = active_revision.get("champDescriptors") or []
    inner_descriptors = [
        inner
        for descriptor in descriptors
        for inner in descriptor.get("champDescriptors") or []
    ]
    return any(
        descriptor.get("__typename") == "PieceJustificativeChampDescriptor"
        for descriptor in descriptors + inner_descriptors
    )


def _post_graphql(
    query: str,
    variables: dict[str, Any],
    session: requests.Session | None = None,
    token: str | None = None,
    timeout: int | None = None,
    tolerate_permissions: bool = False,
) -> dict[str, Any]:
    """Envoie une requête GraphQL à DN : tout échec lève une exception.

    Sans `token`, utilise celui de l'environnement. Avec `tolerate_permissions`,
    les erreurs de permissions n'empêchent pas de renvoyer la réponse.
    """
    api_token = token or API_TOKEN
    if not api_token:
        raise DnTokenNotConfiguredError("Le token d'API n'est pas configuré.")

    if session is None:
        session = get_session_with_retries()

    response = session.post(
        DEMARCHES_API_URL,
        json={"query": query, "variables": variables},
        headers={
            "Authorization": f"Bearer {api_token}",
            "Content-Type": "application/json",
        },
        timeout=timeout,
    )
    response.raise_for_status()
    result = response.json()

    if "errors" in result:
        messages = [e.get("message", "Unknown error") for e in result["errors"]]
        if tolerate_permissions:
            messages = [message for message in messages if "permissions" not in message]
            if not messages:
                return result
        raise DnGraphQLError(messages)

    return result


def _iter_connection_pages(
    query: str, variables: dict[str, Any], connection: str
) -> Iterator[list[dict[str, Any]]]:
    """Éléments de chaque page d'une connexion de la démarche (ex. `deletedDossiers`)."""
    cursor = None
    has_next_page = True
    while has_next_page:
        result = _post_graphql(query, {**variables, "after": cursor})
        page = result["data"]["demarche"][connection]
        yield page["nodes"]
        has_next_page = page["pageInfo"]["hasNextPage"]
        cursor = page["pageInfo"]["endCursor"]


def _strip_display_champs(dossier: dict[str, Any]) -> dict[str, Any]:
    """Retire des `champs` et des `annotations` les éléments purement d'affichage."""
    filtered = dossier.copy()
    for collection in ("champs", "annotations"):
        if collection in filtered:
            filtered[collection] = [
                element
                for element in filtered[collection]
                if element.get("__typename") not in DISPLAY_CHAMP_TYPES
            ]

    return filtered


def _with_repetition_champs(champs: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    """Champs d'un dossier suivis des champs des lignes de ses blocs répétables."""
    for champ in champs:
        yield champ
        for row in champ.get("rows") or []:
            yield from row.get("champs") or []


def _dossier_nodes(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Dossiers d'une page paginée (liste vide si la démarche est inaccessible)."""
    return _dossiers_connection(data).get("nodes") or []


def _page_info(data: dict[str, Any]) -> tuple[bool, str | None]:
    """(hasNextPage, endCursor) d'une page paginée (démarche inaccessible = fin)."""
    page_info = _dossiers_connection(data).get("pageInfo")
    if not page_info:
        return False, None
    return bool(page_info["hasNextPage"]), page_info["endCursor"]


def _dossiers_connection(data: dict[str, Any]) -> dict[str, Any]:
    """Connexion `dossiers` d'une page, que la racine soit la démarche ou un groupe."""
    root = data.get("demarche") or data.get("groupeInstructeur") or {}
    return root.get("dossiers") or {}


def _pagination_scope(groupe_number: int | None, state: str | None) -> str:
    """Précision ajoutée aux logs de page quand DN filtre par groupe ou statut."""
    criteria = []
    if groupe_number is not None:
        criteria.append(f"groupe {groupe_number}")
    if state:
        criteria.append(state)
    return f" ({', '.join(criteria)})" if criteria else ""


def _http_access_error(error: requests.HTTPError) -> DemarcheAccessError:
    """Refus pour une 4xx ; indisponibilité pour une 5xx ou une limitation de débit (429).

    Le message est clair et en français (affiché à l'utilisateur) ; le détail
    brut de la réponse HTTP/GraphQL va dans `detail` (logs serveur).
    """
    response = error.response
    status_code = response.status_code if response is not None else None
    messages = _graphql_error_messages(response)
    http_label = f"HTTP {status_code}" if status_code is not None else "sans réponse HTTP"
    raw = "; ".join(messages)

    if not raw and response is not None:
        raw = (response.text or "")[:200]

    detail = f"{http_label} - {raw}" if raw else http_label

    if any("expired" in message.lower() for message in messages):
        return DemarcheNoAccessError(
            "Le jeton API Démarches numériques est expiré", detail=detail
        )

    refused = re.search(r"forbidden network\. Add (\S+)", raw)
    if status_code == 403 and refused:
        return DemarcheNoAccessError(
            "Le jeton est refusé : l'adresse IP du serveur OTP n'est pas autorisée. "
            "Dans Démarche numérique, ouvrez votre profil et ajoutez "
            f"{refused.group(1)} aux adresses autorisées de ce jeton.",
            detail=detail,
        )

    if status_code is None or status_code >= 500 or status_code == 429:
        return DnUnavailableError(
            f"Démarches numériques indisponible ({http_label})", detail=detail
        )

    return DemarcheNoAccessError(
        "Le jeton API ne permet pas d'accéder à cette démarche "
        "(jeton invalide ou expiré, ou démarche introuvable)",
        detail=detail,
    )


def _graphql_error_messages(response: requests.Response | None) -> list[str]:
    """Messages d'erreur GraphQL d'une réponse, vide si elle n'en porte pas."""
    if response is None:
        return []
    try:
        body = response.json()
    except ValueError:
        return []
    errors = body.get("errors") if isinstance(body, dict) else None

    return [
        error.get("message", "Erreur inconnue")
        for error in errors or []
        if isinstance(error, dict)
    ]
