# TP2_GMQ10
Ce projet a été réalisé dans le cadre du cours GMQ 710 — Analyse et programmation en géomatique.

Il vise à inventorier et à évaluer la qualité des données géographiques fournies par la Ville de Sherbrooke, puis à estimer le volume de végétation dans l'arrondissement des Nations.

L'indicateur repose sur la hauteur de végétation calculée par différence entre le modèle numérique de surface (MNS) et le modèle numérique de terrain (MNT). Les volumes sont ensuite estimés par pixel et regroupés dans une grille de 50 × 50 m.

Le résultat représente un indicateur de volume de végétation, et non une mesure de biomasse ou de volume de bois.


Structure du projet:

millia_projet/
├── data/
├── output/
├── src/
├── audit_data.py
├── preparer_donnees.py
├── analyser_volume.py
├── main.py
├── requirements.txt
├── README.md
└── .gitignore


Le programme enchaîne automatiquement trois étapes :

1.audit_data.py : inventaire et contrôle qualité des données.
2.preparer_donnees.py : préparation des rasters et des couches nécessaires.
3.analyser_volume.py : calcul des volumes, agrégation et production des cartes.

Aucune saisie utilisateur n'est nécessaire.

Méthode:

La hauteur de végétation est estimée par :


H = MNS - MNT


Le scénario principal retient les pixels où la hauteur est supérieure à 3 m. Les empreintes de bâtiments, les pixels classés comme eau et les pixels sans classification Land Cover sont exclus.

Le volume de chaque pixel est calculé à partir de sa hauteur et de sa surface géodésique. Les volumes sont ensuite additionnés dans une grille de 50 × 50 m en EPSG:3979.

Plusieurs scénarios complémentaires permettent d'évaluer l'influence du seuil de hauteur, du NDVI et de l'exclusion des bâtiments.

Résultats principaux:

Les résultats du scénario principal sont les suivants :

| Indicateur | Résultat |
|---|---:|
| Volume total de végétation | 365 926 696 m³ |
| Surface de végétation | 29,522 km² |
| Pixels retenus | 7 611 896 |
| Cellules de la grille | 44 238 |
| Hauteur moyenne | 12,395 m |
| Hauteur maximale | 93,683 m |

Les résultats détaillés, les tableaux de contrôle et les cartes sont enregistrés dans `output/`.

Utilisation de l'IA:

L'IA a été utilisée pour l'assistance technique, notamment :

- Le diagnostic des scripts et l'explication de certaines erreurs.
- La vérification de résultats numériques.

Les scripts de traitement scientifique et les modules de `src/` ont été écrits par l'étudiant.

L'étudiant reste responsable de la compréhension, de la vérification et de la justification des traitements réalisés.

## 9. Dépendances

Les principales bibliothèques utilisées sont :

- pandas et numpy
- rasterio
- geopandas et pyogrio
- pyproj
- matplotlib

Les versions et dépendances sont précisées dans `requirements.txt`.

