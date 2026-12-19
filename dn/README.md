# dn — Module Démarche Numérique

Module regroupant les fonctions liées à Démarche Numérique (ex Démarches Simplifiées).

## Webhooks

DN peut notifier OTP des évènements sur les dossiers (dépôt, changement d'état, label…) par webhook.
Ce module vérifie que ces notifications viennent bien de DN : signature selon la spécification
Standard Webhooks, avec le secret du webhook, et contrôle de l'horodatage contre le rejeu.
