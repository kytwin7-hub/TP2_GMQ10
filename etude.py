"""Limite de l'arrondissement des Nations et facteurs d'échelle.

Ces fonctions servent à vérifier la couverture de la zone d'étude et à
documenter la distorsion surfacique du SCR EPSG:3979. Elles ne modifient
aucune donnée.
"""

import geopandas as gpd
import pyogrio
from pyproj import Proj, Transformer

from src.config import CRS_REFERENCE


def charger_limite_nations(sources) -> gpd.GeoDataFrame | None:
    """Cherche la limite de l'arrondissement des Nations et la retourne dissoute.

    Plusieurs couches contiennent le mot « Nations » : un petit parc
    (« Halte des Nations »), des bâtiments de services, et la vraie limite
    d'arrondissement (≈ 60 km²). On ne peut donc pas prendre la première
    trouvée. On évalue toutes les couches candidates et on garde celle dont
    l'entité correspondante est la plus grande : c'est la limite administrative.

    Le fichier Arrondissement contient des doublons : on filtre sur le champ
    NOM, on dissout les doublons, puis on reprojette dans le SCR de référence
    (EPSG:3979).
    """
    meilleure = None
    meilleure_surface = -1.0

    for _, source in sources[sources["type"] == "vecteur"].iterrows():
        try:
            couches = [
                nom for nom, _ in pyogrio.list_layers(source["chemin_lecture"])
            ]
        except Exception:
            continue

        for couche in couches:
            try:
                gdf = gpd.read_file(source["chemin_lecture"], layer=couche)
            except Exception:
                continue

            if "NOM" not in gdf.columns:
                continue

            masque = (
                gdf["NOM"]
                .astype(str)
                .str.contains("Nations", case=False, na=False)
            )
            if not masque.any():
                continue

            try:
                candidat = gdf[masque].dissolve().to_crs(CRS_REFERENCE)
                surface = float(candidat.area.sum())
            except Exception:
                # SCR absent ou géométrie invalide : candidat inutilisable
                continue

            if surface > meilleure_surface:
                meilleure_surface = surface
                meilleure = candidat

    return meilleure


def surface_km2(limite: gpd.GeoDataFrame) -> float:
    """Surface planimétrique de la limite dans son SCR (km²)."""
    return round(float(limite.area.sum()) / 1e6, 3)


def facteur_echelle_surface(limite: gpd.GeoDataFrame) -> float:
    """Facteur d'échelle surfacique au centroïde (1.0 = aucune distorsion).

    Un facteur de 1.031 signifie que les surfaces calculées dans le SCR sont
    environ 3,1 % plus grandes que les surfaces réelles au sol.
    """
    centroide = limite.geometry.union_all().centroid
    transformateur = Transformer.from_crs(
        limite.crs, "EPSG:4326", always_xy=True
    )
    longitude, latitude = transformateur.transform(centroide.x, centroide.y)
    facteurs = Proj(limite.crs.to_wkt()).get_factors(longitude, latitude)
    return float(facteurs.areal_scale)
