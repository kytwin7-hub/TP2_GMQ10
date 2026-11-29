"""Audit des rasters : lit les métadonnées de chaque fichier raster.

Les rasters peuvent être de vrais fichiers ou des entrées d'archive ZIP
(chemin /vsizip/). Aucun fichier n'est extrait ni modifié.
Les statistiques sont exactes : le fichier est lu bloc par bloc (sans tout
charger en mémoire), et on ne garde que les vraies valeurs.
Les pixels NoData déclarés ET les pixels NaN sont exclus des statistiques.
"""

import numpy as np
import pandas as pd
import rasterio
from pyproj import CRS

COLONNES_RASTER = [
    "origine",
    "archive",
    "fichier",
    "chemin_relatif",
    "scr_epsg",
    "scr_nom",
    "colonnes",
    "lignes",
    "bandes",
    "taille_pixel_x",
    "taille_pixel_y",
    "gauche",
    "bas",
    "droite",
    "haut",
    "type_donnees",
    "nodata",
    "nodata_declare",
    "date_metadonnee",
    "compression",
    "pct_sans_valeur",
    "min",
    "max",
    "moyenne",
    "erreur",
]


def calculer_statistiques(src) -> dict:
    """Calcule min, max, moyenne et % de pixels sans valeur (bande 1).

    Lecture bloc par bloc : on cumule le minimum, le maximum, la somme et
    le nombre de pixels valides, sans jamais garder tout le raster en mémoire.
    """
    minimum = None
    maximum = None
    somme = 0.0
    nb_valides = 0
    nb_total = 0

    for _, fenetre in src.block_windows(1):
        # masked=True : les pixels égaux au NoData déclaré sont masqués
        bloc = src.read(1, window=fenetre, masked=True)
        # masked_invalid : masque aussi les NaN et les infinis
        bloc = np.ma.masked_invalid(bloc)

        nb_total += bloc.size
        valides = bloc.compressed()  # uniquement les pixels valides
        if valides.size == 0:
            continue

        nb_valides += valides.size
        somme += float(valides.sum(dtype="float64"))
        min_bloc = float(valides.min())
        max_bloc = float(valides.max())
        minimum = min_bloc if minimum is None else min(minimum, min_bloc)
        maximum = max_bloc if maximum is None else max(maximum, max_bloc)

    if nb_total == 0:
        return {"pct_sans_valeur": pd.NA}

    stats = {
        "pct_sans_valeur": round(100 * (nb_total - nb_valides) / nb_total, 2)
    }
    if nb_valides > 0:
        stats["min"] = minimum
        stats["max"] = maximum
        stats["moyenne"] = round(somme / nb_valides, 4)
    return stats


def lire_metadonnees_raster(source: dict) -> dict:
    """Retourne un dictionnaire de métadonnées pour un raster.

    « source » vient de inventaire.construire_sources() : il contient le nom,
    l'origine (fichier ou archive) et le chemin réel ou /vsizip/ à ouvrir.
    Si le fichier ne peut pas être ouvert, on garde l'erreur dans la colonne
    « erreur » au lieu de faire planter tout l'audit.
    """
    infos = {
        "origine": source["origine"],
        "archive": source["archive"],
        "fichier": source["nom"],
        "chemin_relatif": source["chemin_relatif"],
    }
    try:
        with rasterio.open(source["chemin_lecture"]) as src:
            # --- Métadonnées de base (lues dans l'en-tête) ---
            # Le code EPSG peut être introuvable même si un SCR existe :
            # on garde donc aussi le NOM du SCR tel qu'écrit dans le fichier.
            infos["scr_epsg"] = src.crs.to_epsg() if src.crs else None
            infos["scr_nom"] = (
                CRS.from_wkt(src.crs.to_wkt()).name if src.crs else "absent"
            )
            infos["colonnes"] = src.width
            infos["lignes"] = src.height
            infos["bandes"] = src.count
            infos["taille_pixel_x"] = round(abs(src.res[0]), 4)
            infos["taille_pixel_y"] = round(abs(src.res[1]), 4)
            infos["gauche"] = src.bounds.left
            infos["bas"] = src.bounds.bottom
            infos["droite"] = src.bounds.right
            infos["haut"] = src.bounds.top
            infos["type_donnees"] = src.dtypes[0]
            infos["nodata"] = src.nodata
            infos["nodata_declare"] = src.nodata is not None
            infos["compression"] = (
                src.compression.name if src.compression else "aucune"
            )

            # Date d'acquisition : seulement si le fichier la mentionne
            infos["date_metadonnee"] = src.tags().get(
                "TIFFTAG_DATETIME", "absente"
            )

            # --- Statistiques exactes sur la bande 1 ---
            infos.update(calculer_statistiques(src))
    except Exception as erreur:  # fichier illisible, corrompu, etc.
        infos["erreur"] = str(erreur)
    return infos


def auditer_rasters(sources: pd.DataFrame) -> pd.DataFrame:
    """Audite tous les rasters (fichiers réels et archives) et retourne un tableau."""
    rasters = sources[sources["type"] == "raster"]
    resultats = []
    for _, source in rasters.iterrows():
        print(f"  lecture : {source['chemin_relatif']}")  # progression
        infos = lire_metadonnees_raster(source.to_dict())
        resultats.append(infos)
    return pd.DataFrame(resultats, columns=COLONNES_RASTER)
