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
