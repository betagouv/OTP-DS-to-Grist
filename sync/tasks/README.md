# Tâches de niveau démarche

Ce dossier rassemble les opérations de synchronisation liées à la démarche dans
son ensemble, indépendamment des dossiers effectivement traités :

- `instructeurs` : synchronisation des instructeurs ;
- `deleted_dossiers` : marquage des dossiers supprimés côté DN, en distinguant la
  corbeille de la suppression définitive. La restauration est traitée par
  l'écriture des dossiers, qui vide ces colonnes.

Chaque tâche est isolée : un échec n'empêche pas le déroulement des autres.
