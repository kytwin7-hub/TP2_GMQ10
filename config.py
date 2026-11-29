"""Configuration du projet : chemins, extensions et seuils.

Tout ce qui peut changer d'un ordinateur à l'autre (ou d'un jeu de données
à l'autre) est regroupé ici, pour ne pas le disperser dans le code.
"""

from pathlib import Path

# Dossier du projet (celui qui contient ce fichier, un niveau au-dessus de src/)
RACINE_PROJET = Path(__file__).resolve().parent.parent

# Dossier des données originales. Les fichiers originaux n'y sont jamais modifiés.
DOSSIER_DONNEES = RACINE_PROJET / "data" / "raw"

# Dossier des résultats (tableaux d'audit, cartes, etc.)
DOSSIER_SORTIE = RACINE_PROJET / "output"

# Dossier des données préparées de la phase 3 (masques, rasters alignés).
# Distinct de data/ : les originaux ne sont jamais modifiés.
DOSSIER_PREPARATION = DOSSIER_SORTIE / "preparation"

# Dossier des résultats de la phase 4 (volumes, grille 50 m, cartes).
DOSSIER_ANALYSE = DOSSIER_SORTIE / "analyse"

# Taille de la cellule d'agrégation (mètres).
TAILLE_CELLULE_M = 50

# Seuil de hauteur du scénario principal (mètres).
SEUIL_HAUTEUR_PRINCIPAL = 3.0

# Seuils de hauteur comparés dans la phase 3 (mètres).
SEUILS_HAUTEUR = (2.0, 3.0)

# Valeur sentinelle utilisée pour les rasters préparés en virgule flottante.
NODATA_PREPARE = -9999.0

# Extensions reconnues, en minuscules
EXTENSIONS_RASTER = {".tif", ".tiff"}
EXTENSIONS_VECTEUR = {".gpkg", ".shp", ".geojson"}
EXTENSIONS_TABLE = {".csv"}
EXTENSIONS_ARCHIVE = {".zip"}

# SCR commun utilisé pour comparer les emprises de fichiers de SCR différents.
# EPSG:3979 est le SCR du MNS/MNT et de l'occupation du sol du projet.
CRS_REFERENCE = "EPSG:3979"

# Deux emprises sont jugées identiques si chaque bord diffère de moins de
# cette valeur, en mètres dans CRS_REFERENCE.
TOLERANCE_ETENDUE_M = 30

# Au-delà de cette taille (en pixels), on ne compare pas les valeurs de deux
# rasters : la lecture serait trop longue et trop gourmande en mémoire.
TAILLE_MAX_COMPARAISON = 20_000_000

# Nombre de points utilisés pour densifier une emprise lors d'un changement
# de SCR (pyproj.transform_bounds).
DENSITE_TRANSFORMATION = 21
