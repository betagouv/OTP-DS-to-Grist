# Utilitaires

Ce dossier contient des fonctions utilitaires partagées.

## Exceptions

Toute exception **levée** par le code du projet hérite d'`OTPException`
— aucun `raise Exception(...)` nu.
Classes communes par catégorie :
- `OTPValueError(OTPException, ValueError)`
- `OTPRuntimeError(OTPException, RuntimeError)`
- `OTPExternalAPIError(OTPException)` (erreur reçue d'un service externe Grist/DN)
Chaque domaine possède son propre `<domaine>/exceptions.py` avec `OTP<Domaine>Exception`
et ses classes concrètes (noms conservés). Une classe concrète peut hériter des deux axes.
Le message de l'exception (`str(e)`) est clair et en français, destiné à l'utilisateur
(UI, colonne `message` de `sync_logs`) ; le détail brut reçu du service externe
(HTTP, GraphQL) va dans `detail`, affiché dans les logs serveur via `full_message()`.
