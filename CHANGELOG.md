# Changelog

## [0.9.1](https://github.com/betagouv/OTP-DS-to-Grist/compare/v0.9.0...v0.9.1) (2027-01-01)


### Bug Fixes

* **grist:** ne plus rejouer les écritures en erreur pour éviter les doublons ([#699](https://github.com/betagouv/OTP-DS-to-Grist/issues/699)) ([f4b6a3a](https://github.com/betagouv/OTP-DS-to-Grist/commit/f4b6a3af9b04a5adec0b7eca7567b9156304c4df))

## [0.9.0](https://github.com/betagouv/OTP-DS-to-Grist/compare/v0.8.0...v0.9.0) (2027-01-01)


### Features

* **Aide:** Maj des liens + récupération en variable d'environnement ([#487](https://github.com/betagouv/OTP-DS-to-Grist/issues/487)) ([366e370](https://github.com/betagouv/OTP-DS-to-Grist/commit/366e37081fd0243cbc906603714990525de81d9d))
* ajout colonne correction_instructeur à la table dossiers ([#426](https://github.com/betagouv/OTP-DS-to-Grist/issues/426)) ([87d0f6e](https://github.com/betagouv/OTP-DS-to-Grist/commit/87d0f6ecb2bfd322f636c134a2646f486414bf2f))
* ajoute la date de dernière correction en attente ([#411](https://github.com/betagouv/OTP-DS-to-Grist/issues/411)) ([e13b2ef](https://github.com/betagouv/OTP-DS-to-Grist/commit/e13b2effb45ebb10c4220c1b1473fe2dffbf494f))
* **auto sync:** Suppression d'une route non utilisé + tests ([#478](https://github.com/betagouv/OTP-DS-to-Grist/issues/478)) ([a051f9c](https://github.com/betagouv/OTP-DS-to-Grist/commit/a051f9c0e0eaf54794643bbba51effd5264a2199))
* **avis:** récupérer la question oui/non et les noms des pj des avis ([#684](https://github.com/betagouv/OTP-DS-to-Grist/issues/684)) ([175886b](https://github.com/betagouv/OTP-DS-to-Grist/commit/175886ba9c18b28a6b34ff9c48b94127a5920533))
* **chore:** Suppression de code mort ([#477](https://github.com/betagouv/OTP-DS-to-Grist/issues/477)) ([5e213f7](https://github.com/betagouv/OTP-DS-to-Grist/commit/5e213f715109530946de0e5602149e5e14af7641))
* **Config:** Déclenchement des vérifications + réactif ([#439](https://github.com/betagouv/OTP-DS-to-Grist/issues/439)) ([c165b05](https://github.com/betagouv/OTP-DS-to-Grist/commit/c165b057da7de985f63b983ae98e252b1a6bc767))
* **exceptions:** classes d'exception métier ([#671](https://github.com/betagouv/OTP-DS-to-Grist/issues/671)) ([06cc0d3](https://github.com/betagouv/OTP-DS-to-Grist/commit/06cc0d3259043eff096799985bec168adc3ff558))
* **grist:** ajoute les dates de passage en construction, en instruction et de suppression par l'usager à la table dossiers ([#672](https://github.com/betagouv/OTP-DS-to-Grist/issues/672)) ([e756dd6](https://github.com/betagouv/OTP-DS-to-Grist/commit/e756dd6a89e35299ca932ebf8754e14540316630))
* **grist:** Création de compte de service à la volée ([#651](https://github.com/betagouv/OTP-DS-to-Grist/issues/651)) ([5123df7](https://github.com/betagouv/OTP-DS-to-Grist/commit/5123df72246bf00a1cdbabe0cb6f5a3bd5ef8bd5))
* **grist:** distingue corbeille et suppression définitive, et gère la restauration des dossiers ([#679](https://github.com/betagouv/OTP-DS-to-Grist/issues/679)) ([f54c6f2](https://github.com/betagouv/OTP-DS-to-Grist/commit/f54c6f26cb7ccf241b7796ee274bbafb3770b501))
* **IA:** Maj AGENTS ([204543d](https://github.com/betagouv/OTP-DS-to-Grist/commit/204543de56d18d0ca25905e65d9e57852ee35051))
* **multi démarches:** Ajouter une nouvelle section DN ([#394](https://github.com/betagouv/OTP-DS-to-Grist/issues/394)) ([9e289c4](https://github.com/betagouv/OTP-DS-to-Grist/commit/9e289c42d93984f69d4c5a5bf214912af613859b))
* **multi:** Afficher la bannière de statut de synchronisation ([#403](https://github.com/betagouv/OTP-DS-to-Grist/issues/403)) ([1898f34](https://github.com/betagouv/OTP-DS-to-Grist/commit/1898f3476f1d1baa38e1a05a039f062392456d1f))
* **opencode:** Correction de l'agent README ([0de25d4](https://github.com/betagouv/OTP-DS-to-Grist/commit/0de25d4743d7f11272559d5744edd36055ad3ede))
* **opencode:** Maj de l'agent reviewer ([b27de62](https://github.com/betagouv/OTP-DS-to-Grist/commit/b27de62c059aeace98e536ae05d5bc08170af454))
* **opencode:** Nouvel agent [@logs](https://github.com/logs) ([3388279](https://github.com/betagouv/OTP-DS-to-Grist/commit/3388279ae19d6d9adb51f8bab34fb04516f91211))
* **opencode:** Nouvel agent dn ([722c75c](https://github.com/betagouv/OTP-DS-to-Grist/commit/722c75c40ab21a2b67ba951f14dd8fecead5ac01))
* **opencode:** Nouvel agent grist ([ce6b4b1](https://github.com/betagouv/OTP-DS-to-Grist/commit/ce6b4b1ebb52a178ac6b0e10061e2d99679c6139))
* **pj:** synchronise les sous-colonnes OCR des pièces justificatives… ([#594](https://github.com/betagouv/OTP-DS-to-Grist/issues/594)) ([2e03e27](https://github.com/betagouv/OTP-DS-to-Grist/commit/2e03e27456c43fbaec15f2a27fcca37199c7c748))
* **sync auto:** synchro planifiée à 2 fois /jour (SYNC_HOUR=0,12) ([#689](https://github.com/betagouv/OTP-DS-to-Grist/issues/689)) ([661b13d](https://github.com/betagouv/OTP-DS-to-Grist/commit/661b13d2174157555b6799feaa0636a4ebd2c818))
* **Sync:** Correction du bandeau de synchro affichant une autre synchro ([#512](https://github.com/betagouv/OTP-DS-to-Grist/issues/512)) ([7a9108e](https://github.com/betagouv/OTP-DS-to-Grist/commit/7a9108e8dee4a2437db2133b7ffc2cb51eb75f97))
* **sync:** Dates de la synchro incrémentale en base et synchro forcée ([#642](https://github.com/betagouv/OTP-DS-to-Grist/issues/642)) ([39e9b5f](https://github.com/betagouv/OTP-DS-to-Grist/commit/39e9b5fd23af358ca5862769fc36dfa6c29f9337))
* **sync:** Garder les erreurs des synchros en échec dans les logs serveur et sync_logs ([969d83d](https://github.com/betagouv/OTP-DS-to-Grist/commit/969d83d67c1b90db2007afee6dae72873d479c36))
* **Synchro:** Maj des liens d'aides ([#423](https://github.com/betagouv/OTP-DS-to-Grist/issues/423)) ([46c5289](https://github.com/betagouv/OTP-DS-to-Grist/commit/46c5289d3526558f871e34eb2637643b8992ad6c))
* **Sync:** Récupération des dossiers par lot ([#536](https://github.com/betagouv/OTP-DS-to-Grist/issues/536)) ([8ddcffe](https://github.com/betagouv/OTP-DS-to-Grist/commit/8ddcffe0627adb3852b3f0ba0efd7ba5469e5894))
* **sync:** Stocker la durée des synchro en bdd ([#581](https://github.com/betagouv/OTP-DS-to-Grist/issues/581)) ([47332fe](https://github.com/betagouv/OTP-DS-to-Grist/commit/47332fe1944edaa2bca382cba523372853fbf706))
* **Test:** Tests websocket ([#449](https://github.com/betagouv/OTP-DS-to-Grist/issues/449)) ([83b88f3](https://github.com/betagouv/OTP-DS-to-Grist/commit/83b88f31e36fee17604ac8142f4b5aa19c921377))
* **User:** POC - Récupération email des utilisateurs ([#435](https://github.com/betagouv/OTP-DS-to-Grist/issues/435)) ([3ebd80f](https://github.com/betagouv/OTP-DS-to-Grist/commit/3ebd80f9aa848f4f3088e5e3d2ced17ac22d0a93))


### Bug Fixes

* **auth:** fix vérification d'accès plutôt que d'identité ([#574](https://github.com/betagouv/OTP-DS-to-Grist/issues/574)) ([31b198f](https://github.com/betagouv/OTP-DS-to-Grist/commit/31b198fe2b59871201c3a5282910a9457b4c4f89))
* **bdd:** Heure des synchros juste en base de données ([#641](https://github.com/betagouv/OTP-DS-to-Grist/issues/641)) ([e956a00](https://github.com/betagouv/OTP-DS-to-Grist/commit/e956a00b175fe66dce3b49318af227c3a4109120))
* **config:** ne pas effacer token DN et numéro si la clé Grist manque ([#584](https://github.com/betagouv/OTP-DS-to-Grist/issues/584)) ([0f166a1](https://github.com/betagouv/OTP-DS-to-Grist/commit/0f166a141da0eea8ec7ba9f8a84ae14b4390866e))
* **config:** Transmettre l'identifiant de la query à la sauvegarde en édition ([2ea01b6](https://github.com/betagouv/OTP-DS-to-Grist/commit/2ea01b635b5286a2ba8615bbd6e34b7adc40bae5))
* corriger perte données champs carte ([#497](https://github.com/betagouv/OTP-DS-to-Grist/issues/497)) ([ccfae87](https://github.com/betagouv/OTP-DS-to-Grist/commit/ccfae876c90d4be32865e965b2167d7c7dca4ed4))
* **dn:** Gérer les profils et entreprises nuls renvoyés par DN ([#657](https://github.com/betagouv/OTP-DS-to-Grist/issues/657)) ([1f1d0f3](https://github.com/betagouv/OTP-DS-to-Grist/commit/1f1d0f3ee3b2c4b09a1d19c89e9ce7540940644a))
* **dn:** indiquer l'IP à autoriser quand DN refuse le réseau ([#696](https://github.com/betagouv/OTP-DS-to-Grist/issues/696)) ([36c6ee8](https://github.com/betagouv/OTP-DS-to-Grist/commit/36c6ee87d26bee05a05d303e8efb4912f373b2e8))
* **front:** Prévention de la bulle de sauvegarde de formulaire chrome ([#675](https://github.com/betagouv/OTP-DS-to-Grist/issues/675)) ([555ef12](https://github.com/betagouv/OTP-DS-to-Grist/commit/555ef12be9947f11588840bd9037ab688b2622ff))
* **front:** Ré-armer l'auto-save quand la clé Grist est validée après une saisie DN ([#655](https://github.com/betagouv/OTP-DS-to-Grist/issues/655)) ([36c448e](https://github.com/betagouv/OTP-DS-to-Grist/commit/36c448ed50225668941420e4f7c36d8b99282156))
* **grist:** Gérer le null renvoyé par Grist sur un PATCH découpé en paquets ([#667](https://github.com/betagouv/OTP-DS-to-Grist/issues/667)) ([0596bdc](https://github.com/betagouv/OTP-DS-to-Grist/commit/0596bdcaf8fe7ad2c0b417c8690a4ddb9e4391a5))
* plus de colonne vide pour les blocs répétables dans la table champs ([#468](https://github.com/betagouv/OTP-DS-to-Grist/issues/468)) ([72e2796](https://github.com/betagouv/OTP-DS-to-Grist/commit/72e27966b3078923abbea6052f2b424ea73c30ee))
* **repetables:** aligner les blocs répétables sur la table des champs ([#694](https://github.com/betagouv/OTP-DS-to-Grist/issues/694)) ([2494b1f](https://github.com/betagouv/OTP-DS-to-Grist/commit/2494b1fb320c998e6087ccf8572cc7f31a6a74c9))
* **repetables:** ne plus échouer sur un champ commune vide dans un bloc répétable ([#686](https://github.com/betagouv/OTP-DS-to-Grist/issues/686)) ([bb3b55c](https://github.com/betagouv/OTP-DS-to-Grist/commit/bb3b55cf500195671a77e729e40cd71f94ee5365))
* **repetables:** ne plus extraire deux fois les blocs répétables dans le pipeline ([#693](https://github.com/betagouv/OTP-DS-to-Grist/issues/693)) ([00173f2](https://github.com/betagouv/OTP-DS-to-Grist/commit/00173f2f16781146e6de059c5257bfba7dca0396))
* **repetables:** supprime de Grist les lignes de blocs supprimées dan… ([#582](https://github.com/betagouv/OTP-DS-to-Grist/issues/582)) ([ffdb881](https://github.com/betagouv/OTP-DS-to-Grist/commit/ffdb881c0fc06fdba406c9d93af84e8bd56fe7ab))
* **sync auto:** Suppression du décalage ([#589](https://github.com/betagouv/OTP-DS-to-Grist/issues/589)) ([68efef7](https://github.com/betagouv/OTP-DS-to-Grist/commit/68efef70579bd400863d52b8c10178af577fcde0))
* **sync:** clé (dossier, block_row_id) pour les lignes répétables ([#549](https://github.com/betagouv/OTP-DS-to-Grist/issues/549)) ([bb888c8](https://github.com/betagouv/OTP-DS-to-Grist/commit/bb888c8542e26e9deffb651956250baea3abd857))
* **synchro:** force sync au changement de filtre ([#488](https://github.com/betagouv/OTP-DS-to-Grist/issues/488)) ([2b4efed](https://github.com/betagouv/OTP-DS-to-Grist/commit/2b4efeda4685f7cd5452f213a6a4f5213cfb2d50))
* **synchro:** Remaniement, isolation de la class rate_limited_session ([#534](https://github.com/betagouv/OTP-DS-to-Grist/issues/534)) ([f566c44](https://github.com/betagouv/OTP-DS-to-Grist/commit/f566c4428155641249f40a4e9175f234286a23fa))
* **sync:** limiter la durée d'une synchro et lire ses erreurs en continu ([#691](https://github.com/betagouv/OTP-DS-to-Grist/issues/691)) ([75337a2](https://github.com/betagouv/OTP-DS-to-Grist/commit/75337a258f9c04e947491705ff6c11a91709dbc4))
* **sync:** ne pas relire un cache Grist vide à chaque page ([#554](https://github.com/betagouv/OTP-DS-to-Grist/issues/554)) ([c094d8a](https://github.com/betagouv/OTP-DS-to-Grist/commit/c094d8a3c4d6af88b73f68ad7787adf636dc7a77))
* **sync:** précharge le cache des blocs répétables une seule fois par run ([#504](https://github.com/betagouv/OTP-DS-to-Grist/issues/504)) ([c077ec8](https://github.com/betagouv/OTP-DS-to-Grist/commit/c077ec8b2d2b4584b2ceb7541268749978e4fef9))
* **sync:** une synchro à la fois par document Grist et plafond des synchros manuelles ([#687](https://github.com/betagouv/OTP-DS-to-Grist/issues/687)) ([7a92a3e](https://github.com/betagouv/OTP-DS-to-Grist/commit/7a92a3e39edefe2c5ddac582a2b2147b185bd168))
* **version:** corriger le chemin du CHANGELOG ([#698](https://github.com/betagouv/OTP-DS-to-Grist/issues/698)) ([7f16200](https://github.com/betagouv/OTP-DS-to-Grist/commit/7f16200c33e7ddaec23444d26a50511742a47129))


### Documentation

* schéma des tables Grist (page GitHub Pages) et README de docs/ ([#632](https://github.com/betagouv/OTP-DS-to-Grist/issues/632)) ([f03bd3d](https://github.com/betagouv/OTP-DS-to-Grist/commit/f03bd3ddf0d89e069d83b16757a4d3da24b61eee))
* Suppression de technique.md ([11c44d7](https://github.com/betagouv/OTP-DS-to-Grist/commit/11c44d7d2b194e256222e75fee54f92c84656b71))

## [0.8.0](https://github.com/betagouv/OTP-DS-to-Grist/compare/v0.7.0...v0.8.0) (2026-07-10)


### Features

* **Documentation:** Nouveau README pour le dossier sync ([#282](https://github.com/betagouv/OTP-DS-to-Grist/issues/282)) ([6d84153](https://github.com/betagouv/OTP-DS-to-Grist/commit/6d841533d4fac106e276576e0921f750e6faeb61))
* masquage automatique des colonnes _id dans Grist ([#386](https://github.com/betagouv/OTP-DS-to-Grist/issues/386)) ([8ec6f49](https://github.com/betagouv/OTP-DS-to-Grist/commit/8ec6f49f17fdb102abc3d9c9997ca065a48f5639))
* **Syncho:** Statut de synchro sans config ([#324](https://github.com/betagouv/OTP-DS-to-Grist/issues/324)) ([de86745](https://github.com/betagouv/OTP-DS-to-Grist/commit/de86745610933d6c58f93f8e48dcae53caad6a77))


### Bug Fixes

* **config:** Fix du blocage du formulaire si DN renseigné + rechargement ([#388](https://github.com/betagouv/OTP-DS-to-Grist/issues/388)) ([631fcaa](https://github.com/betagouv/OTP-DS-to-Grist/commit/631fcaa238c501d4bad18189fefff6fc31b558ed))
* conversion updated_since_cursor int→str si colonne Grist en Date… ([#283](https://github.com/betagouv/OTP-DS-to-Grist/issues/283)) ([2e1b82c](https://github.com/betagouv/OTP-DS-to-Grist/commit/2e1b82ca803c2fe3fa4d202ee9dc7ad19ba63a1b))
* correction du comptage des dossiers synchronisés dans l'interface ([#295](https://github.com/betagouv/OTP-DS-to-Grist/issues/295)) ([6447912](https://github.com/betagouv/OTP-DS-to-Grist/commit/64479128aa52aae02b43767f8c42a9b9ce0d5754))
* **Progression:** Suppression des détails unitaires des temps d'appels ([#273](https://github.com/betagouv/OTP-DS-to-Grist/issues/273)) ([71ed16e](https://github.com/betagouv/OTP-DS-to-Grist/commit/71ed16ecd139aefbea73af1eba8c1b69ae08c5a0))
* **statut de synchro:** Afficher le statut même si il n'existe plus de configuration ([4e49dc5](https://github.com/betagouv/OTP-DS-to-Grist/commit/4e49dc5eb03bc612af2f91cbbb1c991451a7e5fc))
* suppression de la création de la table répétable générique _repetable_rows ([#347](https://github.com/betagouv/OTP-DS-to-Grist/issues/347)) ([b4f87c8](https://github.com/betagouv/OTP-DS-to-Grist/commit/b4f87c8f47e2d9bfb7af20201d0783cc46ebfd63))
* suppression fallback date_modif ([#292](https://github.com/betagouv/OTP-DS-to-Grist/issues/292)) ([11b66fa](https://github.com/betagouv/OTP-DS-to-Grist/commit/11b66fa1d5ed9c1012b1b2e082bf8384909976c4))
* **Synchro auto:** Fix du message absent en cas d'erreur ([#304](https://github.com/betagouv/OTP-DS-to-Grist/issues/304)) ([7820055](https://github.com/betagouv/OTP-DS-to-Grist/commit/7820055175e4bf44b98823bd04f96a8242ed90e8))

## [0.7.0](https://github.com/betagouv/OTP-DS-to-Grist/compare/v0.6.0...v0.7.0) (2026-04-08)


### Features

* **Docker:** Mise en place de docker et codespace ([#220](https://github.com/betagouv/OTP-DS-to-Grist/issues/220)) ([6f8f3e3](https://github.com/betagouv/OTP-DS-to-Grist/commit/6f8f3e3b05bbdc7bae9e2a47859bdc7cb6f5c1a0))
* **Doc:** Lien vers le tag du changelog ([#179](https://github.com/betagouv/OTP-DS-to-Grist/issues/179)) ([a29dcac](https://github.com/betagouv/OTP-DS-to-Grist/commit/a29dcac9cf5ccf88e4ca10e043e3e9e1824866a7))
* **Doc:** Nettoyage dd CHANGELOG ([#188](https://github.com/betagouv/OTP-DS-to-Grist/issues/188)) ([d48cf33](https://github.com/betagouv/OTP-DS-to-Grist/commit/d48cf33d5abe70ea6121de24d3aacf6f3d47099c))
* **ENV:** Afficher l'environnement ([#254](https://github.com/betagouv/OTP-DS-to-Grist/issues/254)) ([f4a3b40](https://github.com/betagouv/OTP-DS-to-Grist/commit/f4a3b400d4b018e137f79b658184ac664c3618a3))
* **Logs:** Mise en place du bouton pour copier les logs ([#171](https://github.com/betagouv/OTP-DS-to-Grist/issues/171)) ([e701918](https://github.com/betagouv/OTP-DS-to-Grist/commit/e7019182c9d9c3d20fd6f0491e20f39cb09066c5))


### Bug Fixes

* suppression des crochets et guillemets json ([#256](https://github.com/betagouv/OTP-DS-to-Grist/issues/256)) ([28e3594](https://github.com/betagouv/OTP-DS-to-Grist/commit/28e3594987fd987afbcc19b59201c82c7e51bbc2))
* **Sync-auto:** Ne pas autoriser la sync auto sans clé grist ([#202](https://github.com/betagouv/OTP-DS-to-Grist/issues/202)) ([e0ff774](https://github.com/betagouv/OTP-DS-to-Grist/commit/e0ff7744a6e7e975aa07c5afb07c4bc63d4a2de1))
* **Sync:** Afficher dans les logs les temps de requête vers l'api DN ([#217](https://github.com/betagouv/OTP-DS-to-Grist/issues/217)) ([21384d1](https://github.com/betagouv/OTP-DS-to-Grist/commit/21384d1e1f9cb295f70b4067d4cdd003e1d06e88))

## [0.6.0](https://github.com/betagouv/OTP-DS-to-Grist/compare/v0.5.0...v0.6.0) (2026-01-27)


### Features

* **Aide:** Ajout des liens et textes d'aide pour la saisie des tokens ([0dfa2f3](https://github.com/betagouv/OTP-DS-to-Grist/commit/0dfa2f32a885ff70aeaae92a808191ca410256fe))
* **Config:** Appliquer les filtres à chaque changement ([f6742c6](https://github.com/betagouv/OTP-DS-to-Grist/commit/f6742c6f2e3b2dd205f4a5c508ee26d4bdac9d96))
* **Config:** Rassemblement du javascript en template ([0b459eb](https://github.com/betagouv/OTP-DS-to-Grist/commit/0b459ebe81a5118351dfbb4168f3736d7f9945ef))
* **Config:** Réinitialiser les filtres sauvegarde la configuration également ([568efd8](https://github.com/betagouv/OTP-DS-to-Grist/commit/568efd89cb19015fb81abaad610362e4d2376abb))
* **Config:** Résumé des filtres sous forme de cartouches ([e2f57f3](https://github.com/betagouv/OTP-DS-to-Grist/commit/e2f57f3d8c4484d49d1e63ae4ca883c4bcfd0756))
* **Config:** Suppression des doubles symboles et harmonisation des espaces ([49b0280](https://github.com/betagouv/OTP-DS-to-Grist/commit/49b02808ae4cd80235846fa9aca6b7ad84e50bc9))
* **Doc:** Ajout de la mention BETA + alignements ([4ee46ef](https://github.com/betagouv/OTP-DS-to-Grist/commit/4ee46efed847432c177ad4ec21c1352a46cf956c))
* **Doc:** Nouvelle esthétique du bandeau ([b2b8942](https://github.com/betagouv/OTP-DS-to-Grist/commit/b2b89426bc75e324664608771ed10f9036421bad))
* **Filtres:** Suppression des ids de groupe ([27cc4cf](https://github.com/betagouv/OTP-DS-to-Grist/commit/27cc4cf544283a5c5ac2931f9d790033cf6edb8f))
* **Form:** **** en placeholder pour les tokens déjà enregistrés ([936b645](https://github.com/betagouv/OTP-DS-to-Grist/commit/936b64523395394264c75ecabbe6f18896156859))
* **Form:** Bloc paramètres fermé ([08bfd9f](https://github.com/betagouv/OTP-DS-to-Grist/commit/08bfd9f7c171bf59b992720582eed500e3e65b1e))
* **Form:** Déplacement des messages de connexion ([a3fd1b1](https://github.com/betagouv/OTP-DS-to-Grist/commit/a3fd1b10fa50b10dee731010e054315fed55e8b6))
* **Form:** Fermeture des volets DN et grist à la synchronisation ([ea9b7ff](https://github.com/betagouv/OTP-DS-to-Grist/commit/ea9b7ff6c0fd6755151d265a10f80189db0b65be))
* **Form:** Fermeture du volet paramètres à la synchronisation ([68dde9f](https://github.com/betagouv/OTP-DS-to-Grist/commit/68dde9fdc0d6caa1742f80133454dc02e0870a12))
* **Form:** Fix du volet des logs ([a507b68](https://github.com/betagouv/OTP-DS-to-Grist/commit/a507b68aad43b3c33232e20810fb1a82cf30d687))
* **Form:** Laisser les volets ouverts ([14db8ca](https://github.com/betagouv/OTP-DS-to-Grist/commit/14db8ca13ac201ab8ea37fa33e384bc5fc1d0bc8))
* **Form:** Message de synchronisation tout en haut ([f319e61](https://github.com/betagouv/OTP-DS-to-Grist/commit/f319e61e349a54020a59082ef1b05bc623c4350a))
* **Form:** Scroll plus tôt à la synchronisation ([ba1f42f](https://github.com/betagouv/OTP-DS-to-Grist/commit/ba1f42ff97e87a56c7e6cea1b4c6385c3a6894d4))
* **Form:** Suppression d'un bandeau de statut redondant ([c1b05be](https://github.com/betagouv/OTP-DS-to-Grist/commit/c1b05beff61aacb0e5b8eb98860fbc721548abf0))
* **Form:** Suppression de la notification de succès de sauvegarde ([54bcb0b](https://github.com/betagouv/OTP-DS-to-Grist/commit/54bcb0ba7ec60d74762bbf64c3d63bad80aaffa3))
* **Nav:** Nouveau menu sans version mobile ([7f0b0f3](https://github.com/betagouv/OTP-DS-to-Grist/commit/7f0b0f3d80bf207e6cb1f4ea7a07d7da4096e626))
* **Nav:** Suppression du bouton de menu mobile ([9be4c9f](https://github.com/betagouv/OTP-DS-to-Grist/commit/9be4c9fad9128972881afe9e12b103a99e7b5efc))
* **Sauvegarde-auto:** Ajout d'un délai avant la sauvegarde ([7696741](https://github.com/betagouv/OTP-DS-to-Grist/commit/76967413353f22a9233e201a83107875110ced8f))
* **Sauvegarde-auto:** Correction de la réinitialisation des filtres ([d33cd8f](https://github.com/betagouv/OTP-DS-to-Grist/commit/d33cd8f245ac5564d3cecde17122c0681e9188b3))
* **Sauvegarde-auto:** Correction de la synchronisation ([b5a2455](https://github.com/betagouv/OTP-DS-to-Grist/commit/b5a24556185fe329833f426788c2a35d3028e3fb))
* **Sauvegarde-auto:** Correction des filtres de groupe ([eeac4fd](https://github.com/betagouv/OTP-DS-to-Grist/commit/eeac4fd8f3a5d83d0fb232839976f49fa6159bad))
* **Sauvegarde-auto:** Désactivation de l'attente de sauvegarde lors de la suppression ([54a75a4](https://github.com/betagouv/OTP-DS-to-Grist/commit/54a75a4314dfdb93def8e51b9435277cfcd7248d))
* **Sauvegarde-auto:** Désactivation des boutons pendant la sauvegarde ([417f74e](https://github.com/betagouv/OTP-DS-to-Grist/commit/417f74eec9e965447f4fc72e05465656918cb980))
* **Sauvegarde-auto:** Désactivation des boutons pendant la sauvegarde auto ([ed69f40](https://github.com/betagouv/OTP-DS-to-Grist/commit/ed69f40e5e2c943c553fd701f7ad38a7133c19e2))
* **Sauvegarde-auto:** Fix des vérifications de connexion aux API ([32af9dc](https://github.com/betagouv/OTP-DS-to-Grist/commit/32af9dca678808ea62eecf289223e02a9d8cfed8))
* **Sauvegarde-auto:** Fix sauvegarde auto si le token DN est déjà enregistré ([004b3f5](https://github.com/betagouv/OTP-DS-to-Grist/commit/004b3f520cd941ccae05b7bb0baf2853bb079e91))
* **Sauvegarde-auto:** Permettre la sauvegarde d'une configuration partielle ([e075730](https://github.com/betagouv/OTP-DS-to-Grist/commit/e07573079110b56564eca5ffca3e2c7563513983))
* **Sauvegarde-auto:** Réduction du délai avant sauvegarde ([446e3fa](https://github.com/betagouv/OTP-DS-to-Grist/commit/446e3fa377ed15b7c3e99887cdd4e20ada150e57))
* **Sauvegarde-auto:** Sauvegarde auto à la moindre modification de formulaire ([e4e8eec](https://github.com/betagouv/OTP-DS-to-Grist/commit/e4e8eecf60246d73c9db5d6e34ebd5be393511b9))
* **Sauvegarde-auto:** Suppression du bouton de sauvegarde ([a4648c3](https://github.com/betagouv/OTP-DS-to-Grist/commit/a4648c3c82124a72dfd0195f09669a3fadcab791))
* **Sauvegarde-auto:** Vérification spécifique pour la clé DN ([b78f544](https://github.com/betagouv/OTP-DS-to-Grist/commit/b78f544bfae0392b293637ed6c2b26347d8961e2))
* **Synchro auto:** Isolation des processus & espacement systématique des jobs ([237bf38](https://github.com/betagouv/OTP-DS-to-Grist/commit/237bf38096af512469a85885f21ced9c4d951dd4))


### Bug Fixes

* **CI:** Test de déchiffrement d'une valeur non chiffrée ([85c4030](https://github.com/betagouv/OTP-DS-to-Grist/commit/85c40305d4c5f568f3908dc7dcc3fd47905a2e65))
* **config:** Bien appliqué des valeurs par défaut si aucune information ([a3cc7ea](https://github.com/betagouv/OTP-DS-to-Grist/commit/a3cc7ea2cfebe5156476f0f8e3207956d7d63117))
* **config:** Bien appliqué des valeurs par défaut si aucune information ([bcec0c0](https://github.com/betagouv/OTP-DS-to-Grist/commit/bcec0c0d9885f35f3afc3b673b6f34130a1d8e16))
* **Config:** Permettre la mise à jour de la configuration via les filtres ([16c7675](https://github.com/betagouv/OTP-DS-to-Grist/commit/16c767521d2b5f8646a13cab9903ebf61440ee8b))
* **Config:** Utilisation des filtres sauvegardés en base à la sync auto ([22f08f2](https://github.com/betagouv/OTP-DS-to-Grist/commit/22f08f2db21f605450e93f4f114564f143d977c9))
* **Config:** Utilisation des filtres sauvegardés en base à la sync manuelle ([6a8afd7](https://github.com/betagouv/OTP-DS-to-Grist/commit/6a8afd7efb63287fb4e345002554bd4d7f582316))
* **Filtres:** Chargement des groupes à la sauvegarde de la configuration ([3018c9d](https://github.com/betagouv/OTP-DS-to-Grist/commit/3018c9db35399af6f45c4f9ab7c978b0b04be13c))
* **Filtres:** Évolution de la route pour charger d'après l'id de config ([31d8c67](https://github.com/betagouv/OTP-DS-to-Grist/commit/31d8c67bdf4289bbef39d54a84e69fa96741b4e0))
* **Filtres:** Remaniement, déplacement de l'action de sauvegarde dans le template ([4a9037f](https://github.com/betagouv/OTP-DS-to-Grist/commit/4a9037f4d3218ca642af4956b73deb33bd1c48bc))
* **Layout:** Création de cookie correct pour la production ([82fd046](https://github.com/betagouv/OTP-DS-to-Grist/commit/82fd0461a4eb7862c65a2a63f2d5e7f7390d6e15))
* **Perf:** Diminuer la mémoire utilisée ([a3ae353](https://github.com/betagouv/OTP-DS-to-Grist/commit/a3ae3530793a69c97fcb26817d75eea9f1164272))
* **Perf:** Retour à ThreadPoolExecutor et réglage par défaut des workers à 2 ([e5d5304](https://github.com/betagouv/OTP-DS-to-Grist/commit/e5d530402c95d27f809ce9e67003ca2e1fbd9605))
* **sync auto:** Affichage du rapport des dernières synchro et pouvoir toutes les déclencher manuellement ([85f706d](https://github.com/betagouv/OTP-DS-to-Grist/commit/85f706d57d4d4b2c974b992ebe5bf82ba58b5ae5))
* **sync auto:** Correction du message dans les logs de synchro auto ([56dd4c9](https://github.com/betagouv/OTP-DS-to-Grist/commit/56dd4c940ec45f7c4145c617a93fd2d971354575))
* **sync auto:** Plus d'informations dans le log de tâche ajoutée ([d7cb06e](https://github.com/betagouv/OTP-DS-to-Grist/commit/d7cb06e76ce4be188c1994671aed07a94919e844))
* **sync auto:** Rechargement du scheduler possible depuis la page debug ([9ecadeb](https://github.com/betagouv/OTP-DS-to-Grist/commit/9ecadeb3971ebda395c22376940dfc8a61cc12b1))
* **sync auto:** Résolution du conflit de métadonnées SQLAlchemy pour scheduler ([96ed2f2](https://github.com/betagouv/OTP-DS-to-Grist/commit/96ed2f2bbcdd5a923150b3461a3e26a7147f3a56))
* **sync auto:** Résolution du problème de minutes dépassées ([f20de10](https://github.com/betagouv/OTP-DS-to-Grist/commit/f20de1077a9ea7013343b8a1be36b9462bc23ccb))


### Documentation

* **Install:** Mise à jour ([8489457](https://github.com/betagouv/OTP-DS-to-Grist/commit/848945721c8d08e6d2ff0bee8afbcc4c845b36c4))
* **Install:** Mise à jour et correction de la documentation ([f3e430e](https://github.com/betagouv/OTP-DS-to-Grist/commit/f3e430eb9edf175ea910134885f02ee553309965))

## [0.5.0](https://github.com/betagouv/OTP-DS-to-Grist/compare/v0.4.0...v0.5.0) (2025-12-03)


### Features

* **Config:** Suppression des boutons et ajout d'un paramètre silent ([503a38b](https://github.com/betagouv/OTP-DS-to-Grist/commit/503a38bdafb3b026d552ec39fecfde68c13663ae))
* **Config:** Vérifier les connections grist et DS à la sauvegarde ([a55dd3c](https://github.com/betagouv/OTP-DS-to-Grist/commit/a55dd3c290a89bc417790e04ad867bfa3ebc72f0))
* **Sync:** Afficher le titre à la première visite ([927dc33](https://github.com/betagouv/OTP-DS-to-Grist/commit/927dc334b3b4ed188ec2b398478894faa180c7a9))
* **Sync:** Bloc de statuts de synchronisation dans un template à part ([1794ad5](https://github.com/betagouv/OTP-DS-to-Grist/commit/1794ad5ecb9ade0b538d11caad8cdfda0ab8453d))
* **Sync:** Correction de la barre de progression ([a1c97a5](https://github.com/betagouv/OTP-DS-to-Grist/commit/a1c97a55f1a988c7ad5b8c34f5db9dfd4f333dbf))
* **Sync:** Ne plus afficher le statut de configuration au démarrage ([c791a2f](https://github.com/betagouv/OTP-DS-to-Grist/commit/c791a2f8d9da0b264542d4484a77113287b05af4))
* **Sync:** Ne plus afficher le statut de configuration au démarrage ([4ae3867](https://github.com/betagouv/OTP-DS-to-Grist/commit/4ae3867b5bfcb47e58ec5996a5c4486e931067eb))
* **Sync:** Scroller au bloc de statuts à la fin de la synchronisation ([99e758c](https://github.com/betagouv/OTP-DS-to-Grist/commit/99e758ca794ebd2867f075a55df8105dc58299e0))


### Bug Fixes

* **Delete-config:** Bouton et javascript pour supprimer la configuration ([4c62be0](https://github.com/betagouv/OTP-DS-to-Grist/commit/4c62be06c5c2f007a12b360e02487f43bac750b6))
* **Delete-config:** Désactiver le bouton si pas de configuration ([ba82f56](https://github.com/betagouv/OTP-DS-to-Grist/commit/ba82f5627c13ef65edf6a65e9bc8bf043b15af0a))
* **Delete-config:** Focus sur le 1er champs de config si vide ([ed554de](https://github.com/betagouv/OTP-DS-to-Grist/commit/ed554dee541e7f5575f1009eaa8a5e159236e965))
* **Delete-config:** Nouvelle route pour supprimer une configuration ([881cb6d](https://github.com/betagouv/OTP-DS-to-Grist/commit/881cb6d82a94d4806af6228b2d9b9acb94314f62))
* **Delete-config:** Remaniement ([22ba64b](https://github.com/betagouv/OTP-DS-to-Grist/commit/22ba64b32efa75b56751bb7a8469d4813815a935))
* **Layout:** Style des blocs de compte rendu de synchronisation ([6386a8b](https://github.com/betagouv/OTP-DS-to-Grist/commit/6386a8b40105d9af72f7ef16dd9554f46d756cd3))
* **Layout:** Toggle du bloc de statuts de synchronisation ([52d796a](https://github.com/betagouv/OTP-DS-to-Grist/commit/52d796a29cd974936a7640abd0b296efb1e4183b))
* **Sécurité:** activer ignore-scripts (protection Shai-Hulud) ([6269910](https://github.com/betagouv/OTP-DS-to-Grist/commit/6269910f94e857301632f24ddc0c20eecf62ec19))

## [0.4.0](https://github.com/betagouv/OTP-DS-to-Grist/compare/v0.3.0...v0.4.0) (2025-11-19)


### Features

* **Help:** Changement de terme pour les onglets ([323c64f](https://github.com/betagouv/OTP-DS-to-Grist/commit/323c64fbee07e4539cc97075a64ee35ab0bbdbd5))
* **Help:** Mise à jour des images ([970ad82](https://github.com/betagouv/OTP-DS-to-Grist/commit/970ad8233ae30b12f2755c28c6c332215f31fb9a))
* **Layout:** Afficher le bloc de configuration DS sous forme de volet d'accordéon ([105e6d2](https://github.com/betagouv/OTP-DS-to-Grist/commit/105e6d2240a5b7284a2882369f28949d27b1c455))
* **Layout:** Afficher le bloc de configuration Grist sous forme de volet d'accordéon ([6c5443e](https://github.com/betagouv/OTP-DS-to-Grist/commit/6c5443ed6bd099f02297aa8a3fb24116bb75bd7a))
* **Layout:** Afficher le bloc de paramètres sous forme de volet d'accordéon ([dac8a4a](https://github.com/betagouv/OTP-DS-to-Grist/commit/dac8a4a6d7d7f9c4f8969a0b56a593fe0b1d5c4d))
* **Layout:** Ajout d'étoiles pour les champs obligatoires ([4172160](https://github.com/betagouv/OTP-DS-to-Grist/commit/4172160347385daecac8a39adf85523c439bfb13))
* **Layout:** Déplacement du statut de la configuration ([ec16677](https://github.com/betagouv/OTP-DS-to-Grist/commit/ec166775d6551b49c18c95d7c32efecc89e086bc))
* **Layout:** Maj du dom des tests de configuration ([dd650bb](https://github.com/betagouv/OTP-DS-to-Grist/commit/dd650bbb700fc02c50620da1b2ff20aefe56a5dc))
* **Layout:** Sauvegarde et vérifie la configuration à chaque changement ([6b3a4d2](https://github.com/betagouv/OTP-DS-to-Grist/commit/6b3a4d2ac176bbf142a9f4173fce1a02c0a9dffe))
* **Layout:** Suppression du bloc configuration avancée ([8dcd140](https://github.com/betagouv/OTP-DS-to-Grist/commit/8dcd140bfb83828fc41423c4dd907f5479684677))
* **Layout:** Suppression du titre ([d8bd7ec](https://github.com/betagouv/OTP-DS-to-Grist/commit/d8bd7ec47e7376aa24bd06a1f1c5d89ff6cbec04))
* **Sync-auto:** Activation de la case à cocher juste après la configuration initiale ([3e2ae52](https://github.com/betagouv/OTP-DS-to-Grist/commit/3e2ae528fc07886b168b8b87ae4fdf976b558e2c))
* **Sync-auto:** Affichage du statut de la dernière synchronisation ([77914d7](https://github.com/betagouv/OTP-DS-to-Grist/commit/77914d7e11870343ac1cb2699f2f4b65a0d4cd71))
* **Sync-auto:** Ajout de la dépendance APScheduler ([a3b985a](https://github.com/betagouv/OTP-DS-to-Grist/commit/a3b985a08cc03f759a764e0368da671f9c910f33))
* **Sync-auto:** Ajout des nouveaux modèles pour les nouvelles tables ([3ff8409](https://github.com/betagouv/OTP-DS-to-Grist/commit/3ff840929688d115489ec028e18e67a595e37968))
* **Sync-auto:** Correction de blocages DB dans les jobs planifiés ([a1ede12](https://github.com/betagouv/OTP-DS-to-Grist/commit/a1ede129893bfa1a1114dc5ae27e5b403bee78f5))
* **Sync-auto:** Correction de blocages de tâche ([10a6e22](https://github.com/betagouv/OTP-DS-to-Grist/commit/10a6e22edfeb923212048f98616d12265c4c6684))
* **Sync-auto:** Correction de blocages de tâches si chevauchantes ([a28bd94](https://github.com/betagouv/OTP-DS-to-Grist/commit/a28bd946f7720ee88901a976806e3b46057868f4))
* **Sync-auto:** Décaler les tâches sur le même doc tout le temps, pas seulement la première fois ([e666333](https://github.com/betagouv/OTP-DS-to-Grist/commit/e666333e89d16a2361c5ab2d4c82041fa35f4ad6))
* **Sync-auto:** Documentation ([39a5430](https://github.com/betagouv/OTP-DS-to-Grist/commit/39a543051326d2c7e618c3374487bb25a9a186dc))
* **Sync-auto:** Exception si DATABASE_URL n'est pas défini ([f6633b6](https://github.com/betagouv/OTP-DS-to-Grist/commit/f6633b6509451e1b3524b6c9365e145ee2f9e986))
* **Sync-auto:** Implémentation des fonctions de synchro auto ([b29ce6d](https://github.com/betagouv/OTP-DS-to-Grist/commit/b29ce6dde2d3e4325010765d3debc936f4f894f0))
* **Sync-auto:** Modification du schéma de la base de données ([4b8fa71](https://github.com/betagouv/OTP-DS-to-Grist/commit/4b8fa71e106565c5c7c5cc44319654309c2cc492))
* **Sync-auto:** Nouvelle route pour sauvegarder la synchronisation ([ea0b720](https://github.com/betagouv/OTP-DS-to-Grist/commit/ea0b7202feef872847d0345786953763ffebc4ef))
* **Sync-auto:** Plus de précisions sur certaines fonctions de synchronisation ([4de9a84](https://github.com/betagouv/OTP-DS-to-Grist/commit/4de9a84189e437a2d161c27bf6c1ff1bb967e5bc))
* **Sync-auto:** poetry lock ([7445394](https://github.com/betagouv/OTP-DS-to-Grist/commit/744539435e5fa4d1c5c3f2205242ee7e141575ed))
* **Sync-auto:** Possibilité de régler l'heure de synchronisation via l'environnement ([669a7d0](https://github.com/betagouv/OTP-DS-to-Grist/commit/669a7d087680de00d007a2107ed065ba7785951c))
* **Sync-auto:** Restauration de code perdu ([2d9c022](https://github.com/betagouv/OTP-DS-to-Grist/commit/2d9c0222a4589a31af01be7192395167e779da17))


### Bug Fixes

* **DB:** Ajoute la colonne id même si la table existe ([ad60122](https://github.com/betagouv/OTP-DS-to-Grist/commit/ad601224b8c497bde91f51d23a042bdde05169f1))
* **Sync-auto:** Correction de l'affichage de l'heure de la dernière synchronisation ([5cd8931](https://github.com/betagouv/OTP-DS-to-Grist/commit/5cd8931ccc8adfdc9cca22383b8ad5a741bc8a01))
* **Sync-auto:** Démarrage du scheduler dans tous les cas ([84dec47](https://github.com/betagouv/OTP-DS-to-Grist/commit/84dec47bed574c8324ca1efc019259e7b8c1cab6))
* **Sync-auto:** Précision du time zone ([d6b985a](https://github.com/betagouv/OTP-DS-to-Grist/commit/d6b985a33521282fc212c92a1e4c7a5a0dcf804d))

## [0.3.0](https://github.com/betagouv/OTP-DS-to-Grist/compare/v0.2.0...v0.3.0) (2025-11-05)


### Features

* **debug:** Mise en page ([4d7ea15](https://github.com/betagouv/OTP-DS-to-Grist/commit/4d7ea15362e1b05684a0a6566b6b626be3ccefb7))
* **debug:** Suppression de la partie affichant la configuration ([904121c](https://github.com/betagouv/OTP-DS-to-Grist/commit/904121c43cfce9cb5290abaf9dad2d9b5f1cdf19))
* **debug:** Suppression de la partie informations système ([cad053b](https://github.com/betagouv/OTP-DS-to-Grist/commit/cad053b42dbd0c4b57dc0225b2dd8f392c900054))
* **debug:** Suppression de la partie recherche de fichier ([2c39b06](https://github.com/betagouv/OTP-DS-to-Grist/commit/2c39b06453e2bf727faaea48fbacb479226ed315))
* **debug:** Suppression de la partie répertoire et dépendances ([1c70597](https://github.com/betagouv/OTP-DS-to-Grist/commit/1c705975574ef8703210950700b18e168458256f))
* **Doc:** Mise en place des images ([fcebac9](https://github.com/betagouv/OTP-DS-to-Grist/commit/fcebac993458ddc6c0ea3b538d4f0f7276239646))
* **Doc:** Mise en place des puces ([6ed5b4b](https://github.com/betagouv/OTP-DS-to-Grist/commit/6ed5b4bc6b3f7d6b9585cc767a927bb6d3bdd9fb))
* **Doc:** Mise en place des titres ([bc83725](https://github.com/betagouv/OTP-DS-to-Grist/commit/bc837250ac0fa820f60f46ae0eb045cca36de283))
* **Doc:** Mise en place du menu ([f614777](https://github.com/betagouv/OTP-DS-to-Grist/commit/f61477728db174e4613a406343aeb40485415b16))
* **Doc:** Nouvelle route pour la documentation utilisateur ([ebddd97](https://github.com/betagouv/OTP-DS-to-Grist/commit/ebddd975f496efcd1ba7f17978e4be8923207947))
* **Doc:** Surbrillance du bon élément du sous menu ([68d9d64](https://github.com/betagouv/OTP-DS-to-Grist/commit/68d9d64389d06aa06377429ad03f2761992d0ba5))
* **Layout:** Afficher un bandeau d'alerte version beta ([b02beaa](https://github.com/betagouv/OTP-DS-to-Grist/commit/b02beaad3a1f6f63b570981612f3774d7ba9dfaa))
* **Layout:** Cartes sur fond gris et ajout de séparateurs ([800fc9f](https://github.com/betagouv/OTP-DS-to-Grist/commit/800fc9f41fd038860aea35f335f85a79a419d0dc))
* **Layout:** Fusion de la partie configuration et exécution ([bfa8240](https://github.com/betagouv/OTP-DS-to-Grist/commit/bfa8240e2e236ea6aaf4a2f9548e46fe9c9cba99))
* **Layout:** Maj du statut de la configuration après la sauvegarde ([bdd519d](https://github.com/betagouv/OTP-DS-to-Grist/commit/bdd519d9283ee632825f9243ce793f7902c7b2ad))
* **Layout:** Masquage de certains champs ([ca5f3ab](https://github.com/betagouv/OTP-DS-to-Grist/commit/ca5f3abf22bbaf31814c1ffd191413d3a8ccd0a4))
* **Layout:** Style du haut de la page ([39aff88](https://github.com/betagouv/OTP-DS-to-Grist/commit/39aff88b3a6e58bf321f5858fd22703002d13928))
* **Layout:** Suppression de la couleur et des pictos des sous-titres ([76a3f16](https://github.com/betagouv/OTP-DS-to-Grist/commit/76a3f16eb5140f3a56be44a843d1a79720a5bf4f))
* **Layout:** Suppression des pictos sur les boutons ([660ffe3](https://github.com/betagouv/OTP-DS-to-Grist/commit/660ffe3e9287fab134f8acbab915506883611e0a))


### Bug Fixes

* **Tests:** Prise en compte de `checkConfiguration` dans les tests de `saveConfiguration` ([ef368e5](https://github.com/betagouv/OTP-DS-to-Grist/commit/ef368e5a368b69d3aa9df059f54f4d9996a1f9aa))

## [0.2.0](https://github.com/betagouv/OTP-DS-to-Grist/compare/v0.1.0...v0.2.0) (2025-10-29)


### Features

* **Config:** Small refactor ([729dd85](https://github.com/betagouv/OTP-DS-to-Grist/commit/729dd85b857d9f7928641893333d80163f0a400d))
* **Logs:** Small refactoring ([854b114](https://github.com/betagouv/OTP-DS-to-Grist/commit/854b114cae30345db0306bb49a54506aef696c09))


### Bug Fixes

* **JS:** Extract applyFilters to filters.js file ([5355d02](https://github.com/betagouv/OTP-DS-to-Grist/commit/5355d024e1c56e94ef7f4d9f7ce1fde7de573600))
* **JS:** Extract checkConfiguration function to a dedicated file ([d51caba](https://github.com/betagouv/OTP-DS-to-Grist/commit/d51cabaf516d882f419d33b20ee738d92c21ba03))
* **JS:** Extract extractStatsFromLog to logs.js file ([0bb6d2f](https://github.com/betagouv/OTP-DS-to-Grist/commit/0bb6d2f652a3b307b42bc28d1049153d620918e7))
* **JS:** Extract formatDate to utils.js file ([54e48c8](https://github.com/betagouv/OTP-DS-to-Grist/commit/54e48c85486ed8f0735165c9f2ee2642a66876de))
* **JS:** Extract load loadGroupes function to filter.js file ([5edb22d](https://github.com/betagouv/OTP-DS-to-Grist/commit/5edb22d139a43de113dbdfb531f70a7fc112487b))
* **JS:** Extract resetFilters to filters.js file ([4dcaaf7](https://github.com/betagouv/OTP-DS-to-Grist/commit/4dcaaf74860df4784208867b1bac191d4341ae25))
* **JS:** Extract startSync function to sync.js file ([a1e9290](https://github.com/betagouv/OTP-DS-to-Grist/commit/a1e9290ecd8163ffe12e90194a4c2acbc1c06742))
* **JS:** Extract toggleLogs to logs.js file ([4c3bb24](https://github.com/betagouv/OTP-DS-to-Grist/commit/4c3bb24d69210559708d4bb8b51a4bcf53b94613))
* **JS:** Extract updateTaskProgress function to sync.js file ([75f41c7](https://github.com/betagouv/OTP-DS-to-Grist/commit/75f41c7da50d5fd6834d824016f97dc34de7453c))
* **Logs:** Correction du numéro de tâche en cours perdu ([28ec77b](https://github.com/betagouv/OTP-DS-to-Grist/commit/28ec77be3cc462f701f60b519ed33ee54f7cd36e))
* **Logs:** Correction du style des messages en erreur (ou pas) ([eb9bf10](https://github.com/betagouv/OTP-DS-to-Grist/commit/eb9bf10de58f06e144c40be441713bb6ab8da5bf))

## 0.1.0 (2025-10-23)


### Features

* **Cache:** Désactivation du cache navigateur et affichage de la date du build ([7f85cd5](https://github.com/betagouv/OTP-DS-to-Grist/commit/7f85cd5e5b3614e6fffd804600912244d2a83d52))
* **Configuration:** Chargement contextualisé de la configuration dans la partie exécution ([5f226e7](https://github.com/betagouv/OTP-DS-to-Grist/commit/5f226e7e90c1e6ba89becbcd3fd2020ee20207d4))
* **Configuration:** Ne plus charger d'après le fichier .env ([9155e64](https://github.com/betagouv/OTP-DS-to-Grist/commit/9155e641c53fd29685a5112e995a86701c08022c))
* **Configuration:** Ne plus sauvegarder dans le fichier .env ([33e00da](https://github.com/betagouv/OTP-DS-to-Grist/commit/33e00dab085a88167a86f3db14707c5bb60855fb))
* **Configuration:** Prévenir l'utilisateur d'autoriser le widget ([d0bb5be](https://github.com/betagouv/OTP-DS-to-Grist/commit/d0bb5bef69bcbe6ad7abe8f666438a72678c085a))
* **Configuration:** Synchronise avec les bons filtres d'utilisateur Grist ([fc4e586](https://github.com/betagouv/OTP-DS-to-Grist/commit/fc4e58694772318de8b34497f22427d6715acf6f))


### Bug Fixes

* **Champs répétables:** Un titre de section avec accent ne pose plus de problème ([1a18f70](https://github.com/betagouv/OTP-DS-to-Grist/commit/1a18f70d2c9536f7edabb7200d4d37ebdcff7fee))
* **Champs-répétables:** Éviter les échecs avec des champs titres ([9ebf6ba](https://github.com/betagouv/OTP-DS-to-Grist/commit/9ebf6baaed498f0bc96018f020ebbb2f9eaf53f3))
* **CI:** Ajout de permissions pour le workflow release please ([99f516e](https://github.com/betagouv/OTP-DS-to-Grist/commit/99f516eace961485ba28fd08fdb9fdd2647e2a75))
* **Dépendance:** Ajout de la librairie manquante Gevent ([6982bc4](https://github.com/betagouv/OTP-DS-to-Grist/commit/6982bc491ef3771466629a610f8cf764f4b1b23f))
* **Encryption-key:** Ne pas générer la clé de cryptage si elle n'existe pas ([4aefdc3](https://github.com/betagouv/OTP-DS-to-Grist/commit/4aefdc346a8870ed1b5cc68160ededf15764200a))
* **Pièce jointe:** Récupération des évolutions de la "V13.1" ([b70ad3d](https://github.com/betagouv/OTP-DS-to-Grist/commit/b70ad3d294e0d0ce1622824a4fb00dd507ea4bb8))
* **Security:** Copy socket.io into the project ([7bde960](https://github.com/betagouv/OTP-DS-to-Grist/commit/7bde960096fe2d2e5123725f3aaf944335e20c87))
* **Security:** Échappement du texte du récapitulatif des filtres ([dd0a238](https://github.com/betagouv/OTP-DS-to-Grist/commit/dd0a2383d287d2e8a9706e8e2ca943b4c6d239b8))
* **Test-connexion:** Charger le bon contexte de configuration ([38839e3](https://github.com/betagouv/OTP-DS-to-Grist/commit/38839e36e90b0213803a6be7f93e281d630dacaf))


### Documentation

* **CI:** Affichage du statut des tests dans le README ([e2ddef8](https://github.com/betagouv/OTP-DS-to-Grist/commit/e2ddef8e8bf0e7093892af2e99214ad738f52609))
* Mise à jour des documentations ([3070e29](https://github.com/betagouv/OTP-DS-to-Grist/commit/3070e2942e7bee4eb53cb8fa5288c30d3f843d4e))
