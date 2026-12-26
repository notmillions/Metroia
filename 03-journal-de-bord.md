# Métro IA · Journal de bord

**Vision 2026 · ID 05 · Démonstration publiée, travaux de modélisation conservés pour étude.**

[Démo Vercel](https://metroia-lac.vercel.app) · [Plan global](README.md) · [Post-mortem](02-post-mortem.md)

## Décisions et preuves

| Date | Événement | Ce que la trace permet de conclure |
|---|---|---|
| 24 février 2026 | Quatre commits locaux préparent les données, figent une version, entraînent le score et ajoutent la prévision. | Les étapes existent dans l’historique du projet. Les sorties de mars précisent la version étudiée ici. |
| 9 mars | Dans le fil « Branche · Projet data », le porteur signale avoir résolu un problème d’adresse API et souhaite reprendre le rattachement des lignes aux stations. | La priorité passe de la collecte au rapprochement des sources. |
| 10 mars | Le rapport de correspondance documente la recherche par ligne puis l’inversion vers les zones d’arrêt. | Le fichier contient 1 498 associations entre 987 zones et 59 lignes. Le rapport signale 21 stations sans ligne. |
| 17–19 mars | Les deux branches de discussion abordent la rédaction du rapport, le choix des variables et l’ajout de données de surface, de météo ou d’événements. | Les demandes d’enrichissement sont des pistes. La table finale du score contient cinq variables numériques. |
| 20 mars | Le rapport de calcul conserve un horizon de douze mois avec Prophet et une agrégation par somme. | 59 séries prolongées. Le [rapport](data/processed/forecast_report.md) consigne les exécutions. La précision hors échantillon reste à documenter. |
| 26 mars | Le profil de projet mentionne le travail de collecte Navitia, de nettoyage et d’analyse. | La fiche de compétences confirme l’intention. Les scripts et les tables fournissent une preuve directe. |
| 11 septembre | Les commits locaux de nettoyage et de complément réunissent les sources et les résultats. | La publication repart de la dernière copie locale et laisse l’historique volumineux sur le Mac. |
| Clôture Vision | Le porteur précise que l’ID 05 correspond exclusivement au projet Métro IA et demande une démo sur Vercel. | Ce périmètre prévaut pour les trois documents. La feuille d’origine reste disponible pour la traçabilité. |

## Contrôles de l’archive

- **Intégrité.** Le comptage indépendant retrouve 206 894 couples date–ligne distincts. Les 59 identifiants sont communs aux séries, aux projections et à la table des indices. Chaque série possède douze projections après sa dernière observation.
- **Indice.** Pour chacune des lignes, le nombre de mois projetés au-dessus du 90ᵉ percentile a été recalculé et comparé à la table d’origine, avant arrondi.
- **API.** TestClient a vérifié la santé du service, les 59 entrées du catalogue, les douze projections par identifiant et l’erreur 404 sur une ligne inconnue. Les réponses sont lues depuis les tables existantes.
- **Streamlit.** Le test de démarrage AppTest s’est terminé sans exception ni message d’erreur. Le contrôle ne couvre pas tous les clics possibles.
- **Web.** Un test JavaScript avec éléments d’interface simulés a parcouru les 59 lignes sur trois fenêtres, soit 177 vues. Les tailles de tableaux et les coordonnées ont été contrôlées. La page, le script et les données de l’URL publique ont été comparés octet par octet aux fichiers locaux.
- **Limites.** La collecte auprès des fournisseurs et l’entraînement complet n’ont pas été relancés. Les tests de clôture portent sur la lecture des résultats existants. La démo publique fonctionne indépendamment du serveur Python.

## Note de transmission

L’exemple du mois de septembre montre l’intérêt d’une comparaison à un an d’écart. L’interface avertit quand la variation absolue dépasse 50 % et qu’une observation comparable existe un an plus tôt. Ce seuil est une aide à la lecture ajoutée pour l’archive. Il ne fait pas partie du modèle Prophet.

### Grille Vision · 16 modules cognitifs

| Document | Application |
|---|---|
| Plan global | M01 et M04 cadrent la question de l’analyste. M03 et M08 retracent la transformation station–ligne. M05 et M14 placent les vérifications de couverture avant les dépenses de calcul. |
| Post-mortem | M02 critique la cible synthétique. M06 et M07 dégagent une possibilité d’amélioration et une leçon transférable. M13 propose une référence saisonnière. M16 suit les effets de la jointure sur le score et les projections. |
| Journal de bord | M09 recoupe les dates. M10 et M12 exécutent les contrôles. M11 distingue les pièces publiques des références privées. M15 consigne les limites et la condition de reprise. |
