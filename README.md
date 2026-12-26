# Métro IA · Quelle ligne étudier en priorité ?

**Vision 2026 · Projet 05 · Prototype de recherche sur les transports franciliens**

[Explorer les 59 lignes sur Vercel](https://metroia-lac.vercel.app) · [Retour d’expérience](02-post-mortem.md) · [Journal de bord](03-journal-de-bord.md)

Sélectionnez la **ligne 14**. En septembre 2023, la série lui attribue 17 864 469 validations. Un an plus tard, elle en affiche 805 826. Avant d’en déduire une chute de fréquentation, il faut vérifier quelles stations et quelles observations alimentent ces deux totaux. C’est le premier usage de Métro IA : savoir où enquêter avant de décider.

## Plan global et PRD

### Problème et utilisateur

Un analyste qui prépare une étude d’automatisation dispose de validations par station, d’un référentiel de transport et de séries temporelles de longueurs différentes. Il doit savoir comment une ligne a été reconstituée avant d’interpréter son volume ou sa tendance. Le projet rassemble ces éléments dans une chaîne Python, une API et deux vues complémentaires.

| Besoin | Fonction disponible | Critère de vérification |
|---|---|---|
| Retrouver la bonne ligne | Choix par nom et identifiant IDFM. | Les 59 identifiants sont accessibles, y compris les lignes de même nom. |
| Lire l’historique | Graphique mensuel et tableau de valeurs. | Sur la ligne 14, septembre 2024 affiche 805 826 validations attribuées. |
| Examiner une projection | Douze mois calculés par Prophet après le dernier mois de chaque série. | La courbe projetée est distincte de l’historique et ses dates sont visibles. |
| Repérer les dépassements | Comptage des projections supérieures au 90ᵉ percentile des mois observés. | Pour la ligne 14, un mois sur douze dépasse ce seuil. |
| Étudier la méthode | FastAPI et Streamlit lisent les tables traitées en local. | Un identifiant inconnu renvoie une réponse HTTP 404. |

### Périmètre du bilan

L’extrait regroupe **206 894 couples date–ligne** du 1er janvier 2015 au 30 septembre 2024, soit 6 803 couples mois–ligne et 708 projections. Il inclut plusieurs modes de transport. Les 59 identifiants couvrent un périmètre plus large que le seul métro parisien.

**Les projections sont historiques.** Elles ont été calculées le 20 mars 2026 sur un jeu arrêté en 2024. Elles se terminent au plus tard en septembre 2025. Aucun flux en temps réel n’alimente la démo.

### Architecture

1. [Collecte](src/ingest_navitia.py) : le référentiel PRIM/Navitia décrit les lignes et arrêts. [Île-de-France Mobilités](src/ingest_idfm.py) fournit les historiques de validations.
2. [Rattachement](src/build_stop_area_line_mapping.py) : chaque ligne fournit ses zones d’arrêt. Le programme inverse cette relation pour associer une station à une ou plusieurs lignes.
3. [Agrégation](src/build_line_validations.py) : les validations d’une station sont reportées sur ses lignes. Une correspondance peut donc compter plusieurs fois. La somme du réseau ne donne pas un nombre de voyageurs uniques.
4. [Score](src/train_score.py) : un modèle de régression apprend une formule construite à partir des données. [Prévision](src/forecast.py) : Prophet prolonge chaque série mensuelle. Ces deux calculs répondent à des questions différentes.
5. [Consultation](api/main.py) : FastAPI et [Streamlit](dashboard/app.py) lisent les fichiers traités. La [démo publique](public/index.html) charge un extrait statique reconstruit par [le script d’export](scripts/export_web.py).

## Rejouer le projet

### Démo web sans clé ni dépendance externe

Depuis la racine du dépôt, avec Python 3.10 ou supérieur :

```sh
python3 scripts/export_web.py
python3 -m http.server 8080 --bind 127.0.0.1 --directory public
```

Ouvrir [la démo locale](http://127.0.0.1:8080). Le répertoire `public/` suffit pour Vercel. Il contient les données mensuelles agrégées. La publication actuelle est un instantané manuel. Une modification sur GitHub demande un nouveau déploiement.

### API et tableau de bord en local

Les fichiers traités sont déjà fournis. Exécuter depuis la racine du clone :

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

Consulter [les lignes](http://127.0.0.1:8000/lines), [les projections de la ligne 14](http://127.0.0.1:8000/forecast/line:IDFM:C01384) et [la documentation de l’API](http://127.0.0.1:8000/docs). Dans un second terminal, activer le même environnement et lancer `streamlit run dashboard/app.py`.

### Recalcul facultatif

Dans une copie de travail, copier `.env.example` vers `.env`, puis renseigner localement `IDFM_API_KEY` et `PRIM_NAVITIA_TOKEN`. Vérifier les points d’accès et les jeux de données avant de lancer `python run_pipeline.py`. Cette commande sollicite les fournisseurs et peut remplacer les tables traitées. Le modèle sérialisé est généré par l’entraînement. Les clés, les caches, les téléchargements bruts et les environnements sont exclus du dépôt.

## Conditions d’une reprise

| Sprint proposé | Travail | Preuve de sortie |
|---|---|---|
| 1 · Couverture | Expliquer la rupture de 2024 et les 21 stations sans ligne. | Tableau mensuel des stations et jours couverts, avec écarts justifiés. |
| 2 · Validation | Comparer Prophet à une référence saisonnière sur des mois masqués. | Erreurs par ligne et par horizon, y compris les cas défavorables. |
| 3 · Décision | Confronter l’indicateur à des critères indépendants de faisabilité technique, de coût et de service. | Revue des désaccords avec un spécialiste du transport avant toute recommandation. |

**Décision de clôture proposée :** conserver le prototype pour l’exploration et la démonstration. La décision d’automatiser une ligne exigerait des éléments supplémentaires.

Sources des données : [Île-de-France Mobilités, données ouvertes](https://data.iledefrance-mobilites.fr/) et [PRIM](https://prim.iledefrance-mobilites.fr/). Références de l’extrait dans [DATA_VERSION.json](data/processed/DATA_VERSION.json).
