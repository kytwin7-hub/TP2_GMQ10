TP2 GMQ 710 – Volume de végétation, quartier des Nations (Sherbrooke)
Ce projet a été réalisé dans le cadre du cours GMQ 710 — Analyse et programmation en géomatique.

Il vise à inventorier et à évaluer la qualité des données géographiques fournies par la Ville de Sherbrooke, puis à estimer le volume de végétation dans l'arrondissement des Nations.

L'indicateur repose sur la hauteur de végétation calculée par différence entre le modèle numérique de surface (MNS) et le modèle numérique de terrain (MNT). Les volumes sont estimés par pixel, puis regroupés dans une grille de 50 × 50 m.

Le résultat est un indicateur de volume de végétation, et non une mesure de biomasse ou de volume de bois.

Structure du projet
text
millia_projet/
├── data/
│   └── raw/            # données brutes (non incluses dans le dépôt)
├── output/             # résultats, tableaux de contrôle et cartes
├── src/                # modules du projet
├── audit_data.py
├── preparer_donnees.py
├── analyser_volume.py
├── rues.py
├── main.py
├── requirements.txt
├── README.md
└── .gitignore
Installation et exécution
Placer les 16 fichiers de données fournis dans data/raw/. Les données brutes ne sont pas incluses dans le dépôt.

Installer les dépendances : pip install -r requirements.txt

Lancer la chaîne complète : python main.py

Aucune saisie utilisateur n'est nécessaire. Les résultats sont écrits dans output/. Le projet a été testé avec Python 3.10.

Étapes du traitement
main.py exécute automatiquement les scripts suivants :

audit_data.py : inventaire et contrôle qualité des données.

preparer_donnees.py : préparation des rasters et des couches nécessaires.

analyser_volume.py : calcul des volumes, agrégation et production des cartes.

rues.py : classement des rues selon le volume de végétation.

Méthode
La hauteur de végétation est estimée par :

text
H = MNS - MNT
Le scénario principal retient les pixels dont la hauteur est supérieure à 3 m. Les empreintes de bâtiments, les pixels classés comme eau et les pixels sans classification Land Cover sont exclus.

Le volume de chaque pixel est calculé à partir de sa hauteur et de sa surface géodésique. Les volumes sont ensuite additionnés dans une grille de 50 × 50 m en EPSG:3979.

Plusieurs scénarios complémentaires permettent d'évaluer l'influence du seuil de hauteur, du NDVI et de l'exclusion des bâtiments.

Résultats principaux
Résultats du scénario principal :

Indicateur	Résultat
Volume total de végétation	365 926 696 m³
Surface de végétation	29,522 km²
Pixels retenus	7 611 896
Cellules de la grille	44 238
Hauteur moyenne	12,395 m
Hauteur maximale	93,683 m
Audit des données : 28 problèmes détectés (7 bloquants, 6 à corriger, 15 à noter). Le détail se trouve dans output/problemes.csv.

Classement des rues : les résultats sont dans output/analyse/classement_rues.csv. Le volume est ramené à l'hectare à partir des adresses situées dans le quartier des Nations (zone tampon de 30 m).

Les résultats détaillés, les tableaux de contrôle et les cartes sont enregistrés dans output/.

Remarque technique
Si la variable d'environnement PROJ_LIB pointe vers une autre installation PROJ (par exemple PostgreSQL/PostGIS), les codes EPSG peuvent ne pas être reconnus. Le projet ignore cette variable au démarrage.

Utilisation de l'IA
L'IA a été utilisée comme assistance technique : diagnostic des erreurs d'exécution, vérification de résultats numériques et aide à l'organisation du dépôt.

L'étudiant reste responsable de la compréhension, de la vérification et de la justification des traitements réalisés.

Dépendances
Principales bibliothèques :

pandas et numpy

rasterio

geopandas et pyogrio

pyproj

matplotlib

Les versions sont précisées dans requirements.txt.
