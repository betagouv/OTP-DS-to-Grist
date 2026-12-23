# dn — Module Démarche Numérique

Module regroupant les fonctions liées à Démarche Numérique (ex Démarches Simplifiées).

## Webhooks

DN peut notifier OTP des évènements sur les dossiers (dépôt, changement d'état, label…) par webhook.
Ce module vérifie que ces notifications viennent bien de DN : signature selon la spécification
Standard Webhooks, avec le secret du webhook, et contrôle de l'horodatage contre le rejeu.
Les notifications reçues sont gardées brutes quelques jours, pour pouvoir relire ce que DN a
envoyé pendant les tests de réception.

La route `POST /api/webhooks/dn` (`api/webhooks.py`) reçoit ces notifications. Elle est authentifiée
par la signature, sans jeton widget, et désactivée tant que `DN_WEBHOOK_SECRET` n'est pas définie.
Ses refus ne comptent pas pour le bannissement d'IP : ils viennent des serveurs de DN.

La route `GET /api/webhooks/dn/deliveries` relit les notifications gardées, avec le jeton d'admin
`DN_WEBHOOK_READ_TOKEN` (désactivée sans lui). Ses refus comptent pour le bannissement d'IP.
