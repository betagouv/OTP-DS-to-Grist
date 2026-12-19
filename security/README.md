# Sécurité

Ce dossier regroupe les protections de l'application contre les requêtes abusives et les accès non autorisés. Les mécanismes sont indépendants les uns des autres.

## Blocage des adresses IP

Une adresse IP ayant émis trop de visites répétées et suspectes est bannie temporairement. La durée du bannissement augmente à chaque récidive. Les ressources statiques ne sont pas comptées.

## Restriction des domaines Grist

L'application n'appelle que les domaines Grist déclarés dans l'environnement (variable `GRIST_BASE_URL_WHITELIST`). Toute URL de base dont le domaine n'y figure pas est refusée. Ce garde-fou est indépendant de l'authentification ; il est aussi appliqué lors de la validation du jeton widget.

## Authentification par jeton widget

L'API et les pages de l'application n'acceptent que les requêtes portant le jeton widget délivré par Grist au chargement du document (en-tête `X-Grist-Widget-Token`).

Vérifications effectuées sur chaque requête :
- l'identité portée par le jeton widget (utilisateur et document) doit correspondre à la configuration concernée par la requête ;
- un jeton widget réservé en lecture est refusé ;
- lors de la sauvegarde d'une configuration, une clé API Grist fournie est soumise à Grist : elle doit donner un accès propriétaire sur le document concerné, sinon elle est refusée (403), y compris quand Grist ne répond pas (502). La règle est commune à la synchronisation et au chargement (`grist/utils.py`) : la synchronisation crée ou vide des tables, ce que Grist interdit aux éditeurs selon les paramètres du document ;
- l'URL de base Grist est soumise à la liste blanche des domaines.

Les pages HTML d'interface sont servies sans jeton widget : une navigation de navigateur ne peut pas joindre l'en-tête. La réception des webhooks DN (`POST /api/webhooks/dn`) l'est aussi : elle est authentifiée par la signature de DN, et ses refus ne comptent pas pour le blocage des adresses IP. La lecture des notifications gardées (`GET /api/webhooks/dn/deliveries`) demande un jeton d'admin à la place, et ses refus comptent. Toute autre route exige le jeton widget.

## Sync programmée

La synchronisation programmée est déclenchée côté serveur, en dehors de toute requête HTTP : aucune route n'y est dédiée.
