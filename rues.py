"""Classement des rues selon la végétation à proximité (plan B : adresses)."""

import geopandas as gpd
import pandas as pd

from src.config import DOSSIER_ANALYSE, DOSSIER_DONNEES, DOSSIER_PREPARATION

DISTANCE_M = 30           # distance autour des adresses d'une rue
NB_ADRESSES_MIN = 10      # on ignore les rues avec très peu d'adresses
COUVERTURE_MIN_PCT = 80   # part de la zone qui doit avoir des données

# 1. Lire la grille de volume et la limite des Nations
grille = gpd.read_file(DOSSIER_ANALYSE / "grille_volume_50m.gpkg")
grille = grille[grille["volume_m3"].notna()]
limite = gpd.read_file(DOSSIER_PREPARATION / "nations_limite_3979.gpkg")
limite = limite.to_crs(grille.crs)

# 2. Lire les adresses (fichier CSV fourni)
fichiers = list(DOSSIER_DONNEES.rglob("Adresse*.csv"))
if not fichiers:
    raise SystemExit("Fichier d'adresses introuvable dans le dossier data")
table = pd.read_csv(fichiers[0], encoding="utf-8-sig", low_memory=False)
table = table[table["NOM_VOIE"].notna()].copy()

# Le CSV ne déclare pas son SCR : EPSG:3857 est une déduction
points = gpd.GeoDataFrame(
    table,
    geometry=gpd.points_from_xy(table["x"], table["y"]),
    crs="EPSG:3857",
).to_crs(grille.crs)

# On garde seulement les adresses dans l'arrondissement des Nations
points = points[points.within(limite.geometry.iloc[0])].copy()
points["nom_rue"] = (
    points["TYPE_VOIE"].fillna("").astype(str) + " " + points["NOM_VOIE"].astype(str)
).str.strip()

# 3. Une zone autour de chaque adresse, puis regroupement par rue
points["geometry"] = points.geometry.buffer(DISTANCE_M)
zones = points.dissolve(by="nom_rue", aggfunc={"NOM_VOIE": "count"}).reset_index()
zones = zones.rename(columns={"NOM_VOIE": "nb_adresses"})
zones["aire_zone_m2"] = zones.geometry.area

# 4. Découper les zones avec les cellules de 50 m
cellules = grille[["id_cellule", "volume_m3", "surface_cellule_m2", "geometry"]]
morceaux = gpd.overlay(zones[["nom_rue", "geometry"]], cellules, how="intersection")

# 5. Part du volume de chaque cellule qui tombe dans la zone de la rue
morceaux["aire_m2"] = morceaux.geometry.area
morceaux["volume_part_m3"] = (
    morceaux["volume_m3"] * morceaux["aire_m2"] / morceaux["surface_cellule_m2"]
)

# 6. Totaux par rue
totaux = morceaux.groupby("nom_rue").agg(
    volume_m3=("volume_part_m3", "sum"),
    aire_avec_donnees_m2=("aire_m2", "sum"),
).reset_index()
resultat = totaux.merge(zones[["nom_rue", "nb_adresses", "aire_zone_m2"]], on="nom_rue")

resultat["couverture_donnees_pct"] = (
    100 * resultat["aire_avec_donnees_m2"] / resultat["aire_zone_m2"]
)
resultat["volume_m3_par_ha"] = (
    resultat["volume_m3"] / resultat["aire_avec_donnees_m2"] * 10000
)

# 7. Filtrer et trier
resultat = resultat[
    (resultat["nb_adresses"] >= NB_ADRESSES_MIN)
    & (resultat["couverture_donnees_pct"] >= COUVERTURE_MIN_PCT)
]
resultat = resultat.sort_values("volume_m3_par_ha", ascending=False)
resultat.insert(0, "rang", range(1, len(resultat) + 1))
resultat = resultat.round(2)

sortie = DOSSIER_ANALYSE / "classement_rues.csv"
resultat.to_csv(sortie, index=False, encoding="utf-8-sig")
print(resultat.head(10).to_string(index=False))
print("Enregistré :", sortie)