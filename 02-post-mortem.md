# Métro IA · Retour d’expérience

**La réussite la mieux établie est le passage de la station à la ligne.** Le prototype permet de suivre le chemin d’une donnée jusqu’à son affichage. Pour juger de la faisabilité d’une automatisation, il faut encore des critères indépendants de la fréquentation.

## Pourquoi le rattachement a pris autant de place

Le 9 mars, le porteur indique avoir réglé un problème de point d’accès API. La question suivante porte sur les correspondances entre noms de stations et lignes. Une réponse HTTP valide ne garantit pas que les deux sources décrivent le même objet.

Le projet a inversé la recherche : demander à chaque ligne ses zones d’arrêt, puis constituer une table dans l’autre sens. Le [rapport du 10 mars](data/processed/stop_area_line_mapping_report.md) recense 1 498 associations, 987 zones d’arrêt et 59 lignes. Il reste 21 stations sans correspondance. Une validation attribuée à chaque ligne d’une station peut gonfler les totaux d’un réseau.

## Les cinq pourquoi du score

1. **Pourquoi le score semble-t-il convaincant ?** Le fichier de suivi annonce un R² d’environ 0,983.
2. **Que prédit le modèle ?** Une cible synthétique qui additionne moyenne, croissance et densité, puis soustrait la volatilité.
3. **Pourquoi la reproduit-il aussi bien ?** Les entrées reprennent les variables de cette formule. La moyenne représente environ 92,2 % de l’importance calculée par le modèle.
4. **Que manque-t-il ?** Les deux compteurs d’arrêts valent zéro sur les 59 lignes. La densité ne distingue donc aucune ligne. Les grandeurs additionnées ont aussi des unités différentes.
5. **Que faudrait-il observer pour changer la décision ?** Un résultat externe, évalué indépendamment, qui renseigne la faisabilité ou l’intérêt d’une automatisation.

Le R² mesure ici la reproduction de la formule. Il ne valide ni une prévision Prophet ni une décision d’investissement. L’interface publique privilégie les volumes, les dates et les seuils vérifiables.

## Analyse des défaillances possibles

| Risque | Effet | Contrôle à effectuer |
|---|---|---|
| Rattachement multiple | Une correspondance pèse dans plusieurs séries. | Comparer les totaux avant et après jointure, puis tester une répartition pondérée. |
| Couverture variable | Une baisse de données ressemble à une baisse de trafic. | Comparer septembre 2023 et septembre 2024 à périmètre de stations constant. La cause de la rupture reste ouverte. |
| Horizon périmé | Une projection de 2025 est lue comme une valeur actuelle. | Conserver les dates, le fond distinct et les libellés de projection. |
| Interprétation du risque | Une fréquence de dépassement est prise pour une probabilité d’incident. | Afficher un nombre de mois sur douze. Le seuil décrit uniquement la distribution passée. |
| Dépendance aux API | Une démonstration échoue quand les jetons ou les adresses changent. | Conserver une version qui repart des tables déjà calculées. |

## Expérience à mener avant de reprendre

Sur une ligne bien couverte et une ligne présentant une rupture, masquer douze mois connus. Pour chaque mois, comparer Prophet au même mois de l’année précédente. Publier l’erreur absolue moyenne par ligne, le nombre de mois évaluables et les périodes sans données. Si l’écart change de sens après correction des correspondances, traiter d’abord l’attribution des validations.

**Leçon pour les prochains projets.** Conserver ensemble la définition de la cible, la mesure de référence et un contre-exemple. Ici, la ligne 14 aide à comprendre pourquoi une courbe doit pouvoir être contestée avant d’en tirer une conclusion.

[Démo](https://metroia-lac.vercel.app) · [Plan global](README.md) · [Journal de bord](03-journal-de-bord.md)
