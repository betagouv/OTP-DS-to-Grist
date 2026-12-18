# API

Couche HTTP de l'application : les blueprints de routes (préfixes
`/api/config` et `/api/sync`), les réponses JSON standardisées, et les objets
partagés entre `app.py` et les blueprints.

Les singletons (`config_manager`, `sync_manager`, `socketio`, `scheduler`,
`sequencer`) sont créés une seule fois dans `shared.py` : `app.py` importe les
blueprints, donc les blueprints ne peuvent pas importer `app.py` — tout partagé
passe par là pour éviter les imports circulaires.

Toutes les routes sont protégées par le hook d'authentification de `app.py`
(jeton widget Grist vérifié, accès éditeur requis).

Le mode bouchonné utilisé par les tests e2e vit dans `tests/`, pas ici.
