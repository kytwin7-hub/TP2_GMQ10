"""Audit des fichiers vectoriels (.gpkg, .shp...).

Pour chaque couche : nombre d'entités, SCR, types de géométrie, étendue,
champs, géométries vides ou nulles, géométries invalides et doublons.
Les couches peuvent être dans un fichier réel ou dans une archive ZIP
(chemin /vsizip/), sans extraction.
"""

import geopandas as gpd
import pandas as pd
import pyogrio

COLONNES_VECTEUR = [
    "origine",
    "archive",
    "fichier",
    "chemin_relatif",
    "couche",
    "nb_entites",
    "scr_epsg",
    "scr_nom",
    "nb_geometries_vides",
    "nb_geometries_invalides",
    "nb_doublons_geometrie",
    "types_geometrie",
    "gauche",
    "bas",
    "droite",
    "haut",
    "champs",
    "champs_vides",
    "erreur",
]


def _resume_champs_vides(gdf: gpd.GeoDataFrame) -> str:
    """Résume les champs qui contiennent des valeurs manquantes."""
    nom_geometrie = gdf.geometry.name
    colonnes = [colonne for colonne in gdf.columns if colonne != nom_geometrie]
    vides = gdf[colonnes].isna().sum()
    vides = vides[vides > 0]
    if vides.empty:
        return ""
    return "; ".join(f"{colonne}: {int(nombre)}" for colonne, nombre in vides.items())


def auditer_couche(
    chemin_lecture: str,
    couche: str,
    nom_fichier: str,
    origine: str = "fichier",
    archive: str = "",
    chemin_relatif: str = "",
) -> dict:
    """Retourne les métadonnées d'une couche vectorielle."""
    infos = {
        "origine": origine,
        "archive": archive,
        "fichier": nom_fichier,
        "chemin_relatif": chemin_relatif,
        "couche": couche,
    }
    try:
        gdf = gpd.read_file(chemin_lecture, layer=couche)
        infos["nb_entites"] = len(gdf)

        # --- SCR ---
        infos["scr_epsg"] = gdf.crs.to_epsg() if gdf.crs else None
        infos["scr_nom"] = gdf.crs.name if gdf.crs else "absent"

        # --- Géométries vides, invalides et doublons ---
        geometries = gdf.geometry
        vides = geometries.isna() | geometries.is_empty
        infos["nb_geometries_vides"] = int(vides.sum())

        valides = geometries[~vides]
        infos["nb_geometries_invalides"] = int((~valides.is_valid).sum())
        infos["nb_doublons_geometrie"] = int(valides.duplicated().sum())
        infos["types_geometrie"] = ", ".join(
            sorted(valides.geom_type.dropna().unique())
        )

        # --- Étendue réelle (calculée à partir des vraies géométries) ---
        if len(valides) > 0:
            xmin, ymin, xmax, ymax = valides.total_bounds
            infos["gauche"] = round(xmin, 2)
            infos["bas"] = round(ymin, 2)
            infos["droite"] = round(xmax, 2)
            infos["haut"] = round(ymax, 2)

        # --- Champs attributaires ---
        nom_geometrie = gdf.geometry.name
        infos["champs"] = ", ".join(
            colonne for colonne in gdf.columns if colonne != nom_geometrie
        )
        infos["champs_vides"] = _resume_champs_vides(gdf)
    except Exception as erreur:  # couche illisible, sans géométrie, etc.
        infos["erreur"] = str(erreur)
    return infos


def auditer_vecteurs(sources: pd.DataFrame) -> pd.DataFrame:
    """Audite toutes les couches de tous les fichiers vectoriels et archives."""
    vecteurs = sources[sources["type"] == "vecteur"]
    resultats = []
    for _, source in vecteurs.iterrows():
        print(f"  lecture : {source['chemin_relatif']}")
        try:
            # Un .gpkg peut contenir plusieurs couches : on les audite toutes
            couches = [
                nom for nom, _ in pyogrio.list_layers(source["chemin_lecture"])
            ]
        except Exception as erreur:
            resultats.append(
                {
                    "origine": source["origine"],
                    "archive": source["archive"],
                    "fichier": source["nom"],
                    "chemin_relatif": source["chemin_relatif"],
                    "erreur": str(erreur),
                }
            )
            continue

        for couche in couches:
            infos = auditer_couche(
                source["chemin_lecture"],
                couche,
                source["nom"],
                source["origine"],
                source["archive"],
                source["chemin_relatif"],
            )
            resultats.append(infos)

    return pd.DataFrame(resultats, columns=COLONNES_VECTEUR)
