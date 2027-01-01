# Synchronisation

Rassemble les fonctionnalités de synchronisation, incluant la planification.

Avant de lancer le sous-processus, `SyncManager` vérifie les accès configurés,
Grist d'abord, puis Démarche Numérique : la clé API Grist doit être
propriétaire du document (règle de `grist/utils.py`), le jeton DN doit voir la
démarche (règle de `dn/client.py`). Toute autre issue fait échouer la tâche
immédiatement, avec un message explicite. Un refus (clé non propriétaire,
jeton refusé, démarche introuvable) donne un code d'erreur API externe, qui
désactive le planning en cas de synchro planifiée ; un service injoignable
donne un code d'erreur transitoire, qui le laisse actif.

En cas d'échec du sous-processus, le message présenté à l'utilisateur est
volontairement court : les tracebacks Python et le stderr complet sont filtrés
du résumé (et bornés en longueur), le détail restant dans les logs de la tâche.

## Synchros simultanées

`SyncGuard` (`sync/guard.py`) limite les synchros qui tournent en même temps,
pour tous les chemins (manuelle, « Tout synchroniser », automatique) :

- une seule synchro à la fois par document Grist, toutes démarches
  confondues : deux runs sur les mêmes tables créeraient des doublons, et Grist
  plafonne les requêtes concurrentes par document ;
- au plus `MAX_CONCURRENT_MANUAL_SYNCS` synchros lancées à la main en même
  temps (défaut 3). Une série « Tout synchroniser » compte pour une place et
  garde le document jusqu'à sa dernière démarche.

Une synchro manuelle refusée répond tout de suite : 409 si le document est
occupé, 429 si le plafond est atteint. Une synchro automatique attend que le
document se libère, 30 minutes au maximum, et ne compte pas dans le plafond.
L'état est en mémoire, valable pour un seul process : avec plusieurs
conteneurs, il faudrait un verrou partagé (ex. advisory lock PostgreSQL).

## Durée maximale d'une synchro

Une synchro garde son document réservé jusqu'à sa fin. Pour qu'elle rende
toujours la main, `ProcessWatch` (`sync/process_watch.py`) surveille son
sous-process : sa sortie d'erreur est lue en continu, et il est arrêté au bout de
`SYNC_MAX_DURATION_MINUTES` (défaut 120). La synchro est alors enregistrée en
erreur, le document est libéré et le planning automatique est conservé. Les dates
de la synchro incrémentale n'avancent qu'en cas de succès : la synchro suivante
reprend les dossiers manquants.

La limite doit rester très supérieure à la plus longue synchro observée, sinon
une grosse démarche serait interrompue à chaque passage, sans jamais aboutir.

## Synchronisation automatique

Un job unique (APScheduler), déclenché chaque jour à `SYNC_HOUR:SYNC_MINUTE` dans
le fuseau `SYNC_TZ` (par défaut 00:00, Europe/Paris), met en file toutes les
configurations dont le planning est activé. `SYNC_HOUR` accepte plusieurs heures
séparées par des virgules (`0,12` : minuit et midi) ; une configuration encore
en file ou en cours n'est pas enfilée une seconde fois. Le séquenceur les exécute ensuite
une par une, dans l'ordre d'arrivée, quel que soit leur document Grist : il n'y
a pas de file par document, une seule file globale.

```text
 APScheduler : job quotidien, SYNC_HOUR:SYNC_MINUTE (défaut 00:00 Europe/Paris)
        |
        v
 user_schedules : plannings enabled = true, triés par otp_config_id
        |
        |  pour chaque configuration
        v
 configuration trouvée dans otp_configurations ? --- non ---> ignorée (log)
        |
       oui
        v
 config déjà en attente ou en cours ------------------- oui ---> pas de 2e mise
 dans le séquenceur ?                                            en file
        |
       non
        v
 +--------------------------------------------------------------+
 | SÉQUENCEUR (SyncSequencer, sync/sequencer.py)                |
 | file globale, traitée dans l'ordre d'arrivée                 |
 | une seule synchro à la fois, tous documents Grist confondus  |
 +--------------------------------------------------------------+
        |
        |  à son tour (parfois longtemps après la mise en file)
        v
 planning toujours activé et configuration ---------- non ---> ignorée (log)
 toujours présente ? (relues en base)
        |
       oui
        v
 document Grist libre ? (attente de 30 min max. ------- non ---> ignorée (log),
 si une synchro manuelle l'occupe, puis relecture)               nouvel essai au
        |                                                        prochain job
       oui
        v
 synchronisation avec la configuration relue
 (contrôle d'accès Grist, puis sous-process grist_processor_working_all.py)
        |
        +---> sync_logs : une ligne par synchro (auto = true)
        |
        v
 erreur d'API externe ? ------------------------------- oui ---> planning
 code EXIT_CODE_EXTERNAL_API_ERROR (2), seul code                 désactivé
 qui désactive, renvoyé dans deux cas :
  - clé Grist sans droits propriétaire (contrôle d'accès)
  - échec de la vérification des connexions dans le
    sous-process (token DN, document ou démarche invalide)
        |
       non (succès, ou erreur transitoire comme
        |   EXIT_CODE_GRIST_READ_ERROR (3))
        v
 planning conservé : nouvel essai au prochain job quotidien
```

Points à retenir :

- **Relecture au démarrage** : une synchro peut attendre longtemps dans la
  file. Le planning et la configuration sont donc relus au moment où elle
  démarre, pas au moment de la mise en file.
- **Arrêt de l'application** (redéploiement) : le scheduler s'arrête d'abord,
  puis seule la synchro en cours est attendue ; celles en attente, dans la file
  ou d'un document occupé, sont annulées et reprendront au prochain job
  quotidien.
- **Un seul worker gunicorn** : la file est en mémoire, elle n'est pas partagée
  entre plusieurs processus.

## Synchronisation de toutes les démarches (« Tout synchroniser »)

`POST /api/start-sync-all` synchronise toutes les démarches complètes de
l'utilisateur et du document du jeton widget. La série a sa propre séquence
(une instance de `SyncSequencer`), distincte de celle des synchros
automatiques :

- les démarches passent une par une, dans l'ordre, même si la page est fermée ;
  une démarche en erreur n'arrête pas les suivantes ;
- chaque démarche est une tâche suivie par les événements `task_update`, d'abord
  à l'état `queued` (en attente), puis `running` à son tour ;
- la série réserve le document du début à la fin : aucune autre synchro, d'un
  autre utilisateur ou automatique, n'y tourne en même temps ; les séries de
  documents différents tournent en parallèle ;
- à l'arrêt de l'application, comme pour la séquence automatique, seule la
  synchro en cours est attendue.

Le bouton de synchronisation d'une seule démarche (`POST /api/start-sync`) ne
passe par aucune séquence : la synchro démarre immédiatement, ou est refusée
(voir « Synchros simultanées »).

## Suivi des synchronisations manuelles

Chaque tâche porte son propriétaire (utilisateur et document Grist) et sa
démarche, émis avec les événements `task_update`. `SyncManager.sync_state`
renvoie l'état complet (logs retenus compris) des synchros d'un utilisateur
sur un document, pour qu'une page rouverte reprenne l'affichage : le client
l'obtient en accusé de réception du message socket `sync_state`
(`{grist_user_id, grist_doc_id}`), non authentifié comme `task_update`. Le
websocket (instance, branchement sur l'application, événements) vit dans
`live_tracking.py` ; `SyncManager` n'en dépend pas : il émet par le
`notify_callback` qu'on lui injecte. Chaque log
porte sa position absolue (`index`), ce qui permet de fusionner sans doublon
cet état et les envois en delta.

Une tâche terminée est oubliée aussitôt, sauf dans une série : ses démarches
terminées restent consultables jusqu'à la fin de la dernière. Tout est en
mémoire : rien n'est repris après un redémarrage.

## Synchronisation incrémentale

Une synchronisation ne demande à DN que les dossiers modifiés et supprimés
depuis des dates laissées par la précédente, ou tous les dossiers
(synchronisation complète). `sync/incremental.py` porte ces règles :

- le processus parent (`SyncManager`) décide, d'après la dernière synchro de la
  configuration qui a laissé des dates dans `sync_logs` : synchro complète s'il
  n'y en a pas, si la démarche de la configuration ou ses filtres ont changé
  depuis ;
- il transmet seulement les dates au sous-processus, par son environnement ;
- le sous-processus renvoie, dans sa ligne `SYNC_LOG_VALUES`, les dates de la
  synchro suivante : elles n'avancent que si tous les dossiers ont été traités
  (et, pour les suppressions, si leur vérification a abouti) ;
- le parent les enregistre dans la ligne `sync_logs` de la synchro. Une synchro
  qui n'en a pas émis (sous-processus en échec) est ignorée par la suivante,
  qui repart des mêmes dates.

## Historique des synchronisations

Chaque synchronisation, automatique ou manuelle, est enregistrée dans la table
`sync_logs` à sa fin. Les routes de `app.py` relisent cet historique pour
l'affichage : `GET /api/sync-log/latest-by-demarche` renvoie la dernière
synchronisation de chaque démarche sauvegardée (front Vue, tableau affiché au
chargement).

## tasks/

Opérations de niveau démarche exécutées pendant une synchronisation.

## repetable_processor.py

Écriture des blocs répétables des dossiers pendant une synchronisation : upsert
dans les tables dédiées de Grist des lignes extraites par `dn/extract.py`, purge
des lignes vidées côté DN. Appelé par le sous-processus de synchronisation
(`grist_processor_working_all.py`), page de dossiers par page.
