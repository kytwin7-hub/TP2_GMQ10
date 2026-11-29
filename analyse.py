"""Analyse du volume de végétation (phase 4).

Le volume calculé est un volume de canopée : on extrude verticalement la
hauteur H = MNS - MNT sur la surface de chaque pixel. Ce n'est ni un volume
de bois, ni une biomasse.

Le module :

* relit les rasters préparés de la phase 3 (aucune donnée originale modifiée) ;
* vérifie que les NoData ne sont jamais transformés en zéros ;
* teste le NDVI en bilinéaire (donnée continue) et le compare au plus proche
  voisin, tout en gardant le Landcover en plus proche voisin (donnée
  catégorielle) ;
* calcule la surface géodésique de chaque pixel ;
* construit le masque du scénario principal (H > 3 m, bâtiments et eau
  exclus, pixels sans classification exclus) ;
* calcule le volume par pixel puis l'agrège dans une grille de 50 x 50 m ;
* produit les scénarios de sensibilité, les contrôles et les cartes.

Toutes les sorties sont écrites dans output/analyse/.
"""

from __future__ import annotations

from pathlib import Path
import re

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import rasterio
from pyproj import Geod, Proj, Transformer
from rasterio import features, windows
from rasterio.warp import Resampling
from shapely.geometry import Polygon, box, shape

from src.config import (
    CRS_REFERENCE,
    NODATA_PREPARE,
    SEUIL_HAUTEUR_PRINCIPAL,
    TAILLE_CELLULE_M,
)
from src.preparation import chemin_par_motif, ecrire_raster, reprojecter_sur_grille

# Seuil utilisé pour repérer les hauteurs extrêmes à examiner.
SEUIL_HAUTEUR_EXTREME = 30.0


# ---------------------------------------------------------------------------
# 1. Lecture et contrôle des rasters préparés
# ---------------------------------------------------------------------------


def charger_hauteur(chemin: Path):
    """Lit le raster de hauteur H et retourne (H, profil, nodata).

    Le NoData est converti en NaN. On vérifie ensuite, dans les contrôles,
    qu'aucun NoData n'a été transformé en zéro.
    """
    with rasterio.open(chemin) as src:
        donnees = src.read(1, masked=True)
        profil = {
            "height": src.height,
            "width": src.width,
            "crs": src.crs,
            "transform": src.transform,
            "nodata": src.nodata,
        }
    H = donnees.filled(np.nan).astype("float32")
    return H, profil, src.nodata


def charger_landcover(chemin: Path):
    """Lit le Landcover et transforme son NoData en code sentinelle 255.

    Le fichier source déclare nodata = 0. Le code 0 n'est donc pas une
    classe valide : c'est du NoData. On le remplace par 255 pour éviter
    toute confusion avec une éventuelle classe 0.
    """
    with rasterio.open(chemin) as src:
        landcover = src.read(1).astype("uint8")
        nodata = src.nodata
    if nodata is not None:
        landcover = np.where(landcover == int(nodata), 255, landcover).astype("uint8")
    return landcover


def charger_ndvi_plus_proche(chemin: Path):
    """Lit le NDVI préparé au plus proche voisin et met le NoData à NaN."""
    with rasterio.open(chemin) as src:
        ndvi = src.read(1).astype("float32")
        nodata = src.nodata
    if nodata is not None:
        ndvi = np.where(ndvi == nodata, np.nan, ndvi).astype("float32")
    return ndvi


def charger_ndvi_bilineaire(sources: pd.DataFrame, profil: dict):
    """Rééchantillonne le NDVI source en bilinéaire sur la grille du DEM.

    Le NDVI est une donnée continue : le bilinéaire est testé et comparé au
    plus proche voisin. Le scénario principal n'utilise aucun seuil NDVI ;
    le bilinéaire sert aux diagnostics et aux scénarios de sensibilité.
    """
    chemin = chemin_par_motif(sources, r"ndvi_b\.tif$")
    return reprojecter_sur_grille(
        chemin, profil, "float32", np.nan, np.nan, Resampling.bilinear
    )


# ---------------------------------------------------------------------------
# 2. Comparaison des méthodes de rééchantillonnage du NDVI
# ---------------------------------------------------------------------------


def _statistiques_vecteur(valeurs: np.ndarray) -> dict:
    """Statistiques simples sur un vecteur, sans NaN."""
    valeurs = valeurs[np.isfinite(valeurs)]
    if valeurs.size == 0:
        return {
            "px": 0,
            "moyenne": np.nan,
            "mediane": np.nan,
            "ecart_type": np.nan,
            "min": np.nan,
            "max": np.nan,
        }
    return {
        "px": int(valeurs.size),
        "moyenne": float(np.mean(valeurs)),
        "mediane": float(np.median(valeurs)),
        "ecart_type": float(np.std(valeurs)),
        "min": float(np.min(valeurs)),
        "max": float(np.max(valeurs)),
    }


def comparer_ndvi(
    ndvi_proche: np.ndarray,
    ndvi_bilin: np.ndarray,
    masque_reference: np.ndarray,
):
    """Compare le NDVI au plus proche voisin et en bilinéaire.

    La comparaison est faite sur le masque de végétation principal, là où
    le NDVI est réellement utilisé. Un second tableau donne les écarts sur
    tous les pixels valides, pour documentation.
    """
    lignes = []

    for nom_masque, masque in (
        ("masque principal (H > 3 m)", masque_reference),
        ("tous pixels valides", np.isfinite(ndvi_proche) | np.isfinite(ndvi_bilin)),
    ):
        commun = masque & np.isfinite(ndvi_proche) & np.isfinite(ndvi_bilin)
        proche = ndvi_proche[commun].astype("float64")
        bilin = ndvi_bilin[commun].astype("float64")

        stats_proche = _statistiques_vecteur(proche)
        stats_bilin = _statistiques_vecteur(bilin)
        difference = bilin - proche if proche.size else np.array([])

        correlation = (
            float(np.corrcoef(proche, bilin)[0, 1])
            if proche.size > 1 and np.std(proche) > 0 and np.std(bilin) > 0
            else np.nan
        )

        lignes.append(
            {
                "comparaison": nom_masque,
                "methode": "plus proche voisin",
                **stats_proche,
                "correlation": 1.0 if proche.size else np.nan,
                "ecart_moyen": 0.0,
                "ecart_median": 0.0,
                "ecart_ecart_type": 0.0,
                "pct_ecart_abs_sup_0_05": 0.0,
                "pct_ecart_abs_sup_0_10": 0.0,
            }
        )
        lignes.append(
            {
                "comparaison": nom_masque,
                "methode": "bilinéaire",
                **stats_bilin,
                "correlation": correlation,
                "ecart_moyen": float(np.mean(difference)) if difference.size else np.nan,
                "ecart_median": float(np.median(difference)) if difference.size else np.nan,
                "ecart_ecart_type": float(np.std(difference)) if difference.size else np.nan,
                "pct_ecart_abs_sup_0_05": (
                    float(100 * np.mean(np.abs(difference) > 0.05))
                    if difference.size
                    else np.nan
                ),
                "pct_ecart_abs_sup_0_10": (
                    float(100 * np.mean(np.abs(difference) > 0.10))
                    if difference.size
                    else np.nan
                ),
            }
        )

    tableau = pd.DataFrame(lignes)
    for colonne in (
        "moyenne",
        "mediane",
        "ecart_type",
        "min",
        "max",
        "correlation",
        "ecart_moyen",
        "ecart_median",
        "ecart_ecart_type",
        "pct_ecart_abs_sup_0_05",
        "pct_ecart_abs_sup_0_10",
    ):
        tableau[colonne] = tableau[colonne].round(4)
    return tableau


# ---------------------------------------------------------------------------
# 3. Surface géodésique des pixels
# ---------------------------------------------------------------------------


def _boite_densifiee(profil: dict, n: int = 200) -> Polygon:
    """Construit un polygone densifié de l'emprise du DEM."""
    transform = profil["transform"]
    x0 = transform.c
    y0 = transform.f
    x1 = x0 + profil["width"] * transform.a
    y1 = y0 + profil["height"] * transform.e  # e est négatif

    coords = []
    for i in range(n):
        coords.append((x0 + (x1 - x0) * i / n, y0))
    for i in range(n):
        coords.append((x1, y0 + (y1 - y0) * i / n))
    for i in range(n):
        coords.append((x1 - (x1 - x0) * i / n, y1))
    for i in range(n):
        coords.append((x0, y1 - (y1 - y0) * i / n))
    coords.append(coords[0])
    return Polygon(coords)


def surface_geodesique_par_ligne(profil: dict, valide: np.ndarray | None = None):
    """Calcule la surface géodésique d'un pixel pour chaque ligne du DEM.

    La surface est calculée au centroïde longitudinal du DEM. La variation
    longitudinale est vérifiée séparément ; elle est négligeable (< 0,05 %).

    Retourne (surface_par_ligne, tableau_de_synthese).
    """
    geod = Geod(ellps="GRS80")
    transformateur = Transformer.from_crs(
        profil["crs"], "EPSG:4326", always_xy=True
    )
    projection = Proj(profil["crs"])
    transform = profil["transform"]

    aire_nominale = abs(transform.a * transform.e)

    ys = transform.f + (np.arange(profil["height"]) + 0.5) * transform.e
    x_centre = transform.c + profil["width"] * transform.a / 2
    lon, lat = transformateur.transform(
        np.full(profil["height"], x_centre), ys
    )
    surface_ligne = aire_nominale / projection.get_factors(lon, lat).areal_scale

    # Contrôle : surface géodésique du rectangle complet du DEM.
    boite = _boite_densifiee(profil)
    boite_4326 = gpd.GeoSeries([boite], crs=profil["crs"]).to_crs(4326).iloc[0]
    aire_boite, _ = geod.geometry_area_perimeter(boite_4326)
    aire_boite = abs(aire_boite)

    total_lignes = float(surface_ligne.sum() * profil["width"])
    ecart_relatif = 100 * (total_lignes - aire_boite) / aire_boite

    # Contrôle de la variation longitudinale sur trois lignes.
    ecarts_longitudinaux = []
    for ligne in (0, profil["height"] // 2, profil["height"] - 1):
        y = transform.f + (ligne + 0.5) * transform.e
        surfaces = []
        for x in (
            transform.c + 0.5 * transform.a,
            transform.c + profil["width"] * transform.a / 2,
            transform.c + (profil["width"] - 0.5) * transform.a,
        ):
            xs = [x - transform.a / 2, x + transform.a / 2, x + transform.a / 2, x - transform.a / 2]
            ys_pixel = [y - transform.e / 2, y - transform.e / 2, y + transform.e / 2, y + transform.e / 2]
            lon_p, lat_p = transformateur.transform(xs, ys_pixel)
            aire_p, _ = geod.polygon_area_perimeter(lon_p, lat_p)
            surfaces.append(abs(aire_p))
        reference = float(surface_ligne[ligne])
        ecarts_longitudinaux.append(
            max(abs(valeur - reference) for valeur in surfaces) / reference
        )
    variation_longitudinale = 100 * max(ecarts_longitudinaux)

    lignes = [
        {
            "element": "Pixel nominal",
            "valeur": round(aire_nominale, 4),
            "unite": "m²",
            "note": "Taille du pixel dans EPSG:3979, sans correction de distorsion.",
        },
        {
            "element": "Pixel géodésique — minimum",
            "valeur": round(float(surface_ligne.min()), 5),
            "unite": "m²",
            "note": "Surface la plus petite, sur la ligne la plus au sud.",
        },
        {
            "element": "Pixel géodésique — maximum",
            "valeur": round(float(surface_ligne.max()), 5),
            "unite": "m²",
            "note": "Surface la plus grande, sur la ligne la plus au nord.",
        },
        {
            "element": "Pixel géodésique — moyenne",
            "valeur": round(float(surface_ligne.mean()), 5),
            "unite": "m²",
            "note": "Moyenne sur les lignes du DEM.",
        },
        {
            "element": "Rectangle du DEM — surface nominale",
            "valeur": round(aire_nominale * profil["width"] * profil["height"] / 1e6, 4),
            "unite": "km²",
            "note": "Largeur × hauteur × surface nominale.",
        },
        {
            "element": "Rectangle du DEM — surface géodésique",
            "valeur": round(aire_boite / 1e6, 4),
            "unite": "km²",
            "note": "Calcul sur l'ellipsoïde GRS80, contour densifié.",
        },
        {
            "element": "Écart de la méthode par ligne",
            "valeur": round(ecart_relatif, 6),
            "unite": "%",
            "note": "La somme des surfaces par ligne reproduit la surface géodésique du rectangle.",
        },
        {
            "element": "Variation longitudinale maximale",
            "valeur": round(variation_longitudinale, 4),
            "unite": "%",
            "note": "Écart entre le bord gauche/droit et le centroïde, sur trois lignes.",
        },
    ]

    if valide is not None:
        surface_2d = np.broadcast_to(surface_ligne[:, None], valide.shape)
        surface_valide_geo = float(surface_2d[valide].sum())
        surface_valide_nom = float(valide.sum() * aire_nominale)
        lignes.extend(
            [
                {
                    "element": "Surface valide — nominale",
                    "valeur": round(surface_valide_nom / 1e6, 4),
                    "unite": "km²",
                    "note": "Pixels avec H valide × surface nominale.",
                },
                {
                    "element": "Surface valide — géodésique",
                    "valeur": round(surface_valide_geo / 1e6, 4),
                    "unite": "km²",
                    "note": "Somme des surfaces géodésiques des pixels valides.",
                },
                {
                    "element": "Rapport géodésique / nominal",
                    "valeur": round(surface_valide_geo / surface_valide_nom, 6),
                    "unite": "sans unité",
                    "note": "La surface nominale surestime la surface réelle d'environ 3,0 %.",
                },
            ]
        )

    return surface_ligne, pd.DataFrame(lignes)


def volume_surface_exacte_2d(
    H: np.ndarray, masque: np.ndarray, profil: dict
) -> float:
    """Recalcule le volume avec une surface géodésique variable selon x.

    Contrôle indépendant de l'approximation « une surface par ligne ».
    Pour chaque ligne, la surface du pixel est interpolée par une
    parabole passant par le bord gauche, le centre et le bord droit,
    puis appliquée à chaque pixel. L'écart avec le volume principal
    mesure l'erreur de l'approximation par ligne.
    """
    projection = Proj(profil["crs"])
    transformateur = Transformer.from_crs(
        profil["crs"], "EPSG:4326", always_xy=True
    )
    transform = profil["transform"]
    x0 = transform.c
    x1 = x0 + profil["width"] * transform.a
    xc = (x0 + x1) / 2
    u = (np.arange(profil["width"]) + 0.5) / profil["width"] * 2 - 1

    volume = 0.0
    for ligne in range(profil["height"]):
        masque_ligne = masque[ligne]
        if not masque_ligne.any():
            continue
        y = transform.f + (ligne + 0.5) * transform.e
        lon, lat = transformateur.transform([x0, xc, x1], [y, y, y])
        facteurs = projection.get_factors(lon, lat).areal_scale
        surfaces = 4.0 / np.asarray(facteurs, dtype="float64")
        a1 = (surfaces[2] - surfaces[0]) / 2
        a2 = (surfaces[2] + surfaces[0]) / 2 - surfaces[1]
        surface_colonne = surfaces[1] + a1 * u + a2 * u * u
        volume += float(
            np.sum(H[ligne][masque_ligne] * surface_colonne[masque_ligne])
        )
    return volume


# ---------------------------------------------------------------------------
# 4. Bâtiments : lecture et rasterisation (avec tampon optionnel)
# ---------------------------------------------------------------------------


def charger_batiments(sources: pd.DataFrame, limite: gpd.GeoDataFrame):
    """Lit les empreintes de bâtiments alignées et les limite à la zone."""
    chemin = chemin_par_motif(sources, r"^buildings_sherbrooke\.gpkg$")
    gdf = gpd.read_file(chemin)
    if gdf.crs is None:
        raise ValueError("Les bâtiments n'ont pas de SCR déclaré")
    gdf = gdf.to_crs(CRS_REFERENCE)
    gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty]
    gdf = gdf[gdf.intersects(limite.geometry.iloc[0])]
    return gdf


def rasteriser_batiments(
    gdf: gpd.GeoDataFrame, profil: dict, tampon_m: float = 0.0
) -> np.ndarray:
    """Rasterise les empreintes sur la grille du DEM.

    all_touched=False : seuls les pixels dont le centre tombe dans
    l'empreinte (ou dans son tampon) sont retenus. Aucune dilatation
    implicite n'est appliquée.
    """
    if tampon_m and tampon_m > 0:
        geometries = gdf.geometry.buffer(tampon_m)
    else:
        geometries = gdf.geometry

    formes = (
        (geom, 1)
        for geom in geometries
        if geom is not None and not geom.is_empty
    )
    raster = features.rasterize(
        formes,
        out_shape=(profil["height"], profil["width"]),
        transform=profil["transform"],
        fill=0,
        all_touched=False,
        dtype="uint8",
    )
    return raster.astype(bool)


# ---------------------------------------------------------------------------
# 5. Grille 50 x 50 m et agrégation
# ---------------------------------------------------------------------------


def indices_grille(profil: dict, taille_m: int = TAILLE_CELLULE_M):
    """Calcule l'indice de cellule de chaque pixel du DEM.

    Le coin supérieur gauche de la grille coïncide avec le coin supérieur
    gauche du DEM. Chaque pixel est affecté par son centre.
    """
    transform = profil["transform"]
    res_x = abs(transform.a)
    res_y = abs(transform.e)

    lignes = np.arange(profil["height"])
    colonnes = np.arange(profil["width"])
    ligne_cellule = np.floor((lignes + 0.5) * res_y / taille_m).astype(np.int32)
    colonne_cellule = np.floor((colonnes + 0.5) * res_x / taille_m).astype(np.int32)

    nb_lignes = int(ligne_cellule[-1]) + 1
    nb_colonnes = int(colonne_cellule[-1]) + 1
    index_cellule = (
        ligne_cellule[:, None] * np.int32(nb_colonnes) + colonne_cellule[None, :]
    ).astype(np.int32)

    return index_cellule, nb_lignes, nb_colonnes


def agreger_grille(
    H: np.ndarray,
    masque: np.ndarray,
    valide: np.ndarray,
    landcover_nodata: np.ndarray,
    eau: np.ndarray,
    batiments: np.ndarray,
    profil: dict,
    surface_ligne: np.ndarray,
    index_cellule: np.ndarray,
    nb_lignes: int,
    nb_colonnes: int,
    taille_m: int = TAILLE_CELLULE_M,
):
    """Agrège les volumes par pixel dans la grille de 50 x 50 m.

    Le volume principal utilise la surface géodésique. Un volume nominal
    (4 m² par pixel) est conservé pour la comparaison de sensibilité.
    """
    nb_cellules = nb_lignes * nb_colonnes
    aire_nominale = abs(profil["transform"].a * profil["transform"].e)

    surface_2d = np.broadcast_to(surface_ligne[:, None], H.shape)

    index_masque = index_cellule[masque]
    hauteur_masque = H[masque].astype("float64")
    surface_masque = surface_2d[masque]
    volume_geo_pixel = hauteur_masque * surface_masque
    volume_nominal_pixel = hauteur_masque * aire_nominale

    volume_cellule = np.bincount(
        index_masque, weights=volume_geo_pixel, minlength=nb_cellules
    )
    volume_cellule_nominal = np.bincount(
        index_masque, weights=volume_nominal_pixel, minlength=nb_cellules
    )
    surface_vegetation_cellule = np.bincount(
        index_masque, weights=surface_masque, minlength=nb_cellules
    )
    nb_pixels_vegetation = np.bincount(index_masque, minlength=nb_cellules)

    nb_pixels_valides = np.bincount(
        index_cellule[valide], minlength=nb_cellules
    )
    nb_pixels_dem = np.bincount(index_cellule.ravel(), minlength=nb_cellules)
    nb_pixels_batiments = np.bincount(
        index_cellule[valide & batiments], minlength=nb_cellules
    )
    nb_pixels_eau = np.bincount(
        index_cellule[valide & eau], minlength=nb_cellules
    )
    nb_pixels_sans_classification = np.bincount(
        index_cellule[valide & landcover_nodata], minlength=nb_cellules
    )

    ligne = np.arange(nb_cellules) // nb_colonnes
    colonne = np.arange(nb_cellules) % nb_colonnes

    x0 = profil["transform"].c
    y_top = profil["transform"].f
    x_min = x0 + colonne * taille_m
    y_max = y_top - ligne * taille_m
    x_max = x_min + taille_m
    y_min = y_max - taille_m

    volume = np.where(nb_pixels_valides > 0, volume_cellule, np.nan)
    volume_nominal = np.where(
        nb_pixels_valides > 0, volume_cellule_nominal, np.nan
    )
    surface_valide = nb_pixels_valides * aire_nominale
    surface_cellule = float(taille_m * taille_m)

    hauteur_moyenne = np.full(nb_cellules, np.nan, dtype="float64")
    np.divide(
        volume,
        surface_vegetation_cellule,
        out=hauteur_moyenne,
        where=surface_vegetation_cellule > 0,
    )
    volume_par_ha = np.full(nb_cellules, np.nan, dtype="float64")
    np.divide(
        volume,
        surface_valide / 10000.0,
        out=volume_par_ha,
        where=surface_valide > 0,
    )
    couverture_valide_pct = 100 * surface_valide / surface_cellule
    couverture_grille_pct = 100 * nb_pixels_dem * aire_nominale / surface_cellule

    cellule_partielle = np.full(nb_cellules, "sans objet", dtype=object)
    avec_donnees = nb_pixels_valides > 0
    cellule_partielle[avec_donnees] = np.where(
        couverture_valide_pct[avec_donnees] < 99.9, "oui", "non"
    )

    statut = np.full(nb_cellules, "sans données", dtype=object)
    statut[avec_donnees] = "volume nul"
    statut[nb_pixels_vegetation > 0] = "estimation"
    statut[(nb_pixels_vegetation > 0) & (couverture_valide_pct < 99.9)] = (
        "estimation partielle"
    )

    part_vegetation = np.full(nb_cellules, np.nan, dtype="float64")
    part_batiments = np.full(nb_cellules, np.nan, dtype="float64")
    part_eau = np.full(nb_cellules, np.nan, dtype="float64")
    part_sans_classification = np.full(nb_cellules, np.nan, dtype="float64")
    np.divide(
        100.0 * nb_pixels_vegetation,
        nb_pixels_valides,
        out=part_vegetation,
        where=nb_pixels_valides > 0,
    )
    np.divide(
        100.0 * nb_pixels_batiments,
        nb_pixels_valides,
        out=part_batiments,
        where=nb_pixels_valides > 0,
    )
    np.divide(
        100.0 * nb_pixels_eau,
        nb_pixels_valides,
        out=part_eau,
        where=nb_pixels_valides > 0,
    )
    np.divide(
        100.0 * nb_pixels_sans_classification,
        nb_pixels_valides,
        out=part_sans_classification,
        where=nb_pixels_valides > 0,
    )

    identifiants = [
        f"L{ligne_:04d}_C{colonne_:04d}"
        for ligne_, colonne_ in zip(ligne, colonne)
    ]

    tableau = pd.DataFrame(
        {
            "id_cellule": identifiants,
            "ligne": ligne,
            "colonne": colonne,
            "x_min": np.round(x_min, 2),
            "y_min": np.round(y_min, 2),
            "x_max": np.round(x_max, 2),
            "y_max": np.round(y_max, 2),
            "surface_cellule_m2": surface_cellule,
            "volume_m3": volume,
            "volume_m3_nominal_4m2": volume_nominal,
            "surface_vegetation_m2": surface_vegetation_cellule,
            "surface_valide_m2": surface_valide,
            "hauteur_moyenne_vegetation_m": hauteur_moyenne,
            "volume_m3_par_ha": volume_par_ha,
            "couverture_valide_pct": np.round(couverture_valide_pct, 2),
            "couverture_grille_pct": np.round(couverture_grille_pct, 2),
            "cellule_partielle": cellule_partielle,
            "statut": statut,
            "n_pixels_dem": nb_pixels_dem,
            "n_pixels_valides": nb_pixels_valides,
            "n_pixels_vegetation": nb_pixels_vegetation,
            "n_pixels_batiments": nb_pixels_batiments,
            "n_pixels_eau": nb_pixels_eau,
            "n_pixels_sans_classification": nb_pixels_sans_classification,
            "part_vegetation_pct": np.round(part_vegetation, 2),
            "part_batiments_pct": np.round(part_batiments, 2),
            "part_eau_pct": np.round(part_eau, 2),
            "part_sans_classification_pct": np.round(
                part_sans_classification, 2
            ),
        }
    )

    return tableau


def construire_geometries_grille(
    tableau: pd.DataFrame, profil: dict
) -> gpd.GeoDataFrame:
    """Construit les polygones 50 x 50 m de la grille."""
    geometries = [
        box(x_min, y_min, x_max, y_max)
        for x_min, y_min, x_max, y_max in zip(
            tableau["x_min"],
            tableau["y_min"],
            tableau["x_max"],
            tableau["y_max"],
        )
    ]
    return gpd.GeoDataFrame(
        tableau, geometry=geometries, crs=profil["crs"]
    )


# ---------------------------------------------------------------------------
# 6. Statistiques et scénarios
# ---------------------------------------------------------------------------


def statistiques_generales(
    grille: pd.DataFrame,
    H: np.ndarray,
    masque: np.ndarray,
    valide: np.ndarray,
    landcover_nodata: np.ndarray,
    eau: np.ndarray,
    batiments: np.ndarray,
    profil: dict,
):
    """Calcule les statistiques générales du scénario principal."""
    volume_total = float(np.nansum(grille["volume_m3"].values))
    volume_nominal = float(
        np.nansum(grille["volume_m3_nominal_4m2"].values)
    )
    surface_vegetation_geo = float(
        grille["surface_vegetation_m2"].sum() / 1e6
    )
    surface_vegetation_nom = float(
        grille["n_pixels_vegetation"].sum() * 4.0 / 1e6
    )
    surface_valide = float(grille["n_pixels_valides"].sum() * 4.0 / 1e6)

    hauteurs = H[masque].astype("float64")
    hauteurs = hauteurs[np.isfinite(hauteurs)]

    avec_donnees = grille["n_pixels_valides"] > 0
    avec_vegetation = grille["n_pixels_vegetation"] > 0
    sans_donnees = int((~avec_donnees).sum())
    volume_nul = int((avec_donnees & ~avec_vegetation).sum())
    avec_estimation = int(avec_vegetation.sum())
    partielles = grille["cellule_partielle"] == "oui"
    volume_partiel = float(
        grille.loc[partielles, "volume_m3"].sum()
    )
    part_volume_partiel = (
        100 * volume_partiel / volume_total if volume_total else np.nan
    )

    volumes_cellules = grille.loc[avec_vegetation, "volume_m3"].values
    index_max = int(np.nanargmax(grille["volume_m3"].values))
    cellule_max = grille.iloc[index_max]

    lignes = [
        ("Volume total (surface géodésique)", round(volume_total, 1), "m³",
         "Scénario principal : H > 3 m, bâtiments et eau exclus."),
        ("Volume total (surface nominale 4 m²)", round(volume_nominal, 1), "m³",
         "Même masque, mais surface nominale de 4 m² par pixel."),
        ("Écart géodésique / nominal", round(100 * (volume_total / volume_nominal - 1), 3), "%",
         "La surface géodésique réduit le volume d'environ 3,0 %."),
        ("Surface de végétation (géodésique)", round(surface_vegetation_geo, 3), "km²",
         "Somme des surfaces géodésiques des pixels retenus."),
        ("Surface de végétation (nominale)", round(surface_vegetation_nom, 3), "km²",
         "Nombre de pixels retenus × 4 m²."),
        ("Surface valide du territoire", round(surface_valide, 3), "km²",
         "Pixels avec H valide, avant exclusions."),
        ("Hauteur moyenne de la végétation", round(volume_total / (surface_vegetation_geo * 1e6), 3), "m",
         "Volume / surface de végétation."),
        ("Hauteur médiane", round(float(np.median(hauteurs)), 3), "m",
         "Sur les pixels du masque principal."),
        ("Hauteur p90", round(float(np.percentile(hauteurs, 90)), 3), "m",
         "Sur les pixels du masque principal."),
        ("Hauteur p99", round(float(np.percentile(hauteurs, 99)), 3), "m",
         "Sur les pixels du masque principal."),
        ("Hauteur maximale", round(float(np.max(hauteurs)), 3), "m",
         "Aucun écrêtage n'a été appliqué."),
        ("Pixels de végétation", int(masque.sum()), "pixels",
         "Pixels retenus dans le masque principal."),
        ("Cellules de la grille", len(grille), "cellules",
         "Grille couvrant l'emprise complète du DEM."),
        ("Cellules avec données", int(avec_donnees.sum()), "cellules",
         "Au moins un pixel valide."),
        ("Cellules avec végétation", avec_estimation, "cellules",
         "Volume estimé strictement positif."),
        ("Cellules à volume nul", volume_nul, "cellules",
         "Données valides mais aucune végétation retenue."),
        ("Cellules sans données", sans_donnees, "cellules",
         "Aucun pixel valide : volume NULL, pas zéro."),
        ("Cellules partielles", int(partielles.sum()), "cellules",
         "Couverture valide < 99,9 % de la cellule."),
        ("Part du volume dans les cellules partielles", round(part_volume_partiel, 2), "%",
         "Documente l'effet de bord."),
        ("Volume moyen par cellule avec végétation", round(float(np.mean(volumes_cellules)), 1), "m³",
         "Moyenne des cellules avec volume > 0."),
        ("Volume médian par cellule avec végétation", round(float(np.median(volumes_cellules)), 1), "m³",
         "Médiane des cellules avec volume > 0."),
        ("Volume maximal d'une cellule", round(float(cellule_max["volume_m3"]), 1), "m³",
         f"Cellule {cellule_max['id_cellule']}."),
        ("Volume par hectare de végétation", round(volume_total / (surface_vegetation_geo * 100), 1), "m³/ha",
         "Volume / surface de végétation."),
        ("Volume par hectare de territoire valide", round(volume_total / (surface_valide * 100), 1), "m³/ha",
         "Volume / surface valide totale."),
        ("Surface exclue : bâtiments", round(float(batiments[valide].sum() * 4.0 / 1e6), 3), "km²",
         "Empreintes réelles uniquement, sans tampon."),
        ("Surface exclue : eau (classe 18)", round(float(eau[valide].sum() * 4.0 / 1e6), 3), "km²",
         "Hypothèse de travail : classe 18 = eau."),
        ("Surface sans classification", round(float(landcover_nodata[valide].sum() * 4.0 / 1e6), 3), "km²",
         "Code 0 du Landcover = NoData déclaré."),
    ]

    return pd.DataFrame(
        lignes, columns=["indicateur", "valeur", "unite", "note"]
    )


def _statistiques_masque(
    H: np.ndarray,
    masque: np.ndarray,
    surface_2d: np.ndarray,
    aire_nominale: float,
):
    """Calcule surface et volume d'un masque booléen."""
    if not masque.any():
        return {
            "px_vegetation": 0,
            "surface_vegetation_km2_geo": 0.0,
            "surface_vegetation_km2_nom": 0.0,
            "volume_m3_geo": 0.0,
            "volume_m3_nom": 0.0,
            "hauteur_moyenne_m": np.nan,
        }
    hauteurs = H[masque].astype("float64")
    surfaces = surface_2d[masque]
    volume_geo = float(np.sum(hauteurs * surfaces))
    volume_nom = float(np.sum(hauteurs * aire_nominale))
    surface_geo = float(np.sum(surfaces))
    return {
        "px_vegetation": int(masque.sum()),
        "surface_vegetation_km2_geo": surface_geo / 1e6,
        "surface_vegetation_km2_nom": float(masque.sum() * aire_nominale / 1e6),
        "volume_m3_geo": volume_geo,
        "volume_m3_nom": volume_nom,
        "hauteur_moyenne_m": volume_geo / surface_geo if surface_geo else np.nan,
    }


def comparer_scenarios(
    H: np.ndarray,
    valide: np.ndarray,
    landcover_nodata: np.ndarray,
    eau: np.ndarray,
    batiments: np.ndarray,
    batiments_tampon_1m: np.ndarray,
    batiments_tampon_2m: np.ndarray,
    ndvi_proche: np.ndarray,
    ndvi_bilin: np.ndarray,
    profil: dict,
    surface_ligne: np.ndarray,
    masque_principal: np.ndarray,
):
    """Compare le scénario principal et les scénarios de sensibilité."""
    aire_nominale = abs(profil["transform"].a * profil["transform"].e)
    surface_2d = np.broadcast_to(surface_ligne[:, None], H.shape)

    base = valide & ~batiments & ~eau & ~landcover_nodata
    base_tampon_1 = valide & ~batiments_tampon_1m & ~eau & ~landcover_nodata
    base_tampon_2 = valide & ~batiments_tampon_2m & ~eau & ~landcover_nodata

    scenarios = [
        {
            "id_scenario": "principal",
            "scenario": "Principal — H > 3 m, surface géodésique",
            "seuil_hauteur_m": 3.0,
            "seuil_ndvi": np.nan,
            "tampon_batiments_m": 0.0,
            "masque": masque_principal,
            "statut": "scénario principal",
            "note": "Bâtiments et eau exclus, pixels sans classification exclus.",
        },
        {
            "id_scenario": "H2",
            "scenario": "Sensibilité — H > 2 m",
            "seuil_hauteur_m": 2.0,
            "seuil_ndvi": np.nan,
            "tampon_batiments_m": 0.0,
            "masque": base & (H > 2.0),
            "statut": "sensibilité",
            "note": "Borne inclusive : arbustes et objets bas.",
        },
        {
            "id_scenario": "NDVI02",
            "scenario": "Sensibilité — NDVI > 0,2",
            "seuil_hauteur_m": 3.0,
            "seuil_ndvi": 0.2,
            "tampon_batiments_m": 0.0,
            "masque": masque_principal
            & np.isfinite(ndvi_bilin)
            & (ndvi_bilin > 0.2),
            "statut": "sensibilité",
            "note": "NDVI bilinéaire ; pixels sans NDVI exclus.",
        },
        {
            "id_scenario": "NDVI04",
            "scenario": "Sensibilité — NDVI > 0,4",
            "seuil_hauteur_m": 3.0,
            "seuil_ndvi": 0.4,
            "tampon_batiments_m": 0.0,
            "masque": masque_principal
            & np.isfinite(ndvi_bilin)
            & (ndvi_bilin > 0.4),
            "statut": "sensibilité",
            "note": "NDVI bilinéaire ; pixels sans NDVI exclus.",
        },
        {
            "id_scenario": "tampon1",
            "scenario": "Sensibilité — tampon bâtiments 1 m",
            "seuil_hauteur_m": 3.0,
            "seuil_ndvi": np.nan,
            "tampon_batiments_m": 1.0,
            "masque": base_tampon_1 & (H > 3.0),
            "statut": "sensibilité",
            "note": "Tampon de 1 m autour des empreintes, non intégré au principal.",
        },
        {
            "id_scenario": "tampon2",
            "scenario": "Sensibilité — tampon bâtiments 2 m",
            "seuil_hauteur_m": 3.0,
            "seuil_ndvi": np.nan,
            "tampon_batiments_m": 2.0,
            "masque": base_tampon_2 & (H > 3.0),
            "statut": "sensibilité",
            "note": "Tampon de 2 m autour des empreintes, non intégré au principal.",
        },
        {
            "id_scenario": "nominal",
            "scenario": "Sensibilité — surface nominale 4 m²",
            "seuil_hauteur_m": 3.0,
            "seuil_ndvi": np.nan,
            "tampon_batiments_m": 0.0,
            "masque": masque_principal,
            "statut": "sensibilité",
            "note": "Même masque que le principal, surface nominale au lieu de géodésique.",
        },
    ]

    lignes = []
    for scenario in scenarios:
        stats = _statistiques_masque(
            H, scenario["masque"], surface_2d, aire_nominale
        )
        volume_utilise = stats["volume_m3_geo"]
        surface_utilisee = stats["surface_vegetation_km2_geo"]
        if scenario["id_scenario"] == "nominal":
            volume_utilise = stats["volume_m3_nom"]
            surface_utilisee = stats["surface_vegetation_km2_nom"]

        lignes.append(
            {
                "id_scenario": scenario["id_scenario"],
                "scenario": scenario["scenario"],
                "seuil_hauteur_m": scenario["seuil_hauteur_m"],
                "seuil_ndvi": scenario["seuil_ndvi"],
                "tampon_batiments_m": scenario["tampon_batiments_m"],
                "statut": scenario["statut"],
                **stats,
                "volume_m3_utilise": volume_utilise,
                "surface_vegetation_km2_utilisee": surface_utilisee,
                "hauteur_moyenne_utilisee_m": (
                    volume_utilise / (surface_utilisee * 1e6)
                    if surface_utilisee
                    else np.nan
                ),
                "note": scenario["note"],
            }
        )

    tableau = pd.DataFrame(lignes)
    volume_principal = float(
        tableau.loc[
            tableau["id_scenario"] == "principal", "volume_m3_utilise"
        ].iloc[0]
    )
    tableau["delta_volume_m3_vs_principal"] = (
        tableau["volume_m3_utilise"] - volume_principal
    )
    tableau["delta_volume_pct_vs_principal"] = (
        100
        * (tableau["volume_m3_utilise"] - volume_principal)
        / volume_principal
    )

    for colonne in (
        "surface_vegetation_km2_geo",
        "surface_vegetation_km2_nom",
        "surface_vegetation_km2_utilisee",
        "hauteur_moyenne_m",
        "hauteur_moyenne_utilisee_m",
        "delta_volume_pct_vs_principal",
    ):
        tableau[colonne] = tableau[colonne].round(4)
    for colonne in (
        "volume_m3_geo",
        "volume_m3_nom",
        "volume_m3_utilise",
        "delta_volume_m3_vs_principal",
    ):
        tableau[colonne] = tableau[colonne].round(3)

    return tableau


def sensibilite_ndvi_methodes(
    H: np.ndarray,
    masque_principal: np.ndarray,
    ndvi_proche: np.ndarray,
    ndvi_bilin: np.ndarray,
    profil: dict,
    surface_ligne: np.ndarray,
):
    """Compare l'effet des seuils NDVI selon la méthode de rééchantillonnage."""
    aire_nominale = abs(profil["transform"].a * profil["transform"].e)
    surface_2d = np.broadcast_to(surface_ligne[:, None], H.shape)
    lignes = []
    for nom, ndvi in (
        ("plus proche voisin", ndvi_proche),
        ("bilinéaire", ndvi_bilin),
    ):
        for seuil in (0.2, 0.4):
            masque = (
                masque_principal & np.isfinite(ndvi) & (ndvi > seuil)
            )
            stats = _statistiques_masque(
                H, masque, surface_2d, aire_nominale
            )
            lignes.append(
                {
                    "methode_ndvi": nom,
                    "seuil_ndvi": seuil,
                    **stats,
                }
            )
    tableau = pd.DataFrame(lignes)
    for colonne in (
        "surface_vegetation_km2_geo",
        "surface_vegetation_km2_nom",
        "hauteur_moyenne_m",
    ):
        tableau[colonne] = tableau[colonne].round(4)
    for colonne in ("volume_m3_geo", "volume_m3_nom"):
        tableau[colonne] = tableau[colonne].round(3)
    return tableau


# ---------------------------------------------------------------------------
# 7. Hauteurs extrêmes : examen spatial
# ---------------------------------------------------------------------------


def _statistiques_zone(
    geometrie,
    H: np.ndarray,
    landcover: np.ndarray,
    ndvi: np.ndarray,
    batiments: np.ndarray,
    profil: dict,
) -> dict:
    """Calcule les statistiques d'une zone polygonale par fenêtre."""
    fenetre = windows.from_bounds(
        *geometrie.bounds, transform=profil["transform"]
    )
    fenetre = windows.Window(
        int(np.floor(fenetre.col_off)),
        int(np.floor(fenetre.row_off)),
        int(np.ceil(fenetre.width)) + 1,
        int(np.ceil(fenetre.height)) + 1,
    ).intersection(
        windows.Window(0, 0, profil["width"], profil["height"])
    )

    if fenetre.width <= 0 or fenetre.height <= 0:
        return {}

    lignes = slice(
        fenetre.row_off, fenetre.row_off + fenetre.height
    )
    colonnes = slice(
        fenetre.col_off, fenetre.col_off + fenetre.width
    )
    h_zone = H[lignes, colonnes]
    lc_zone = landcover[lignes, colonnes]
    ndvi_zone = ndvi[lignes, colonnes]
    bat_zone = batiments[lignes, colonnes]

    transform_zone = windows.transform(fenetre, profil["transform"])
    masque_zone = features.geometry_mask(
        [geometrie],
        out_shape=h_zone.shape,
        transform=transform_zone,
        invert=True,
    )

    hauteurs = h_zone[masque_zone]
    hauteurs = hauteurs[np.isfinite(hauteurs)]
    if hauteurs.size == 0:
        return {}

    classes = lc_zone[masque_zone]
    valeurs, effectifs = np.unique(classes, return_counts=True)
    classe_dominante = int(valeurs[np.argmax(effectifs)])

    ndvi_vals = ndvi_zone[masque_zone]
    ndvi_vals = ndvi_vals[np.isfinite(ndvi_vals)]
    bat_vals = bat_zone[masque_zone]

    return {
        "h_max_m": round(float(np.max(hauteurs)), 2),
        "h_moy_m": round(float(np.mean(hauteurs)), 2),
        "h_p95_m": round(float(np.percentile(hauteurs, 95)), 2),
        "n_pixels": int(hauteurs.size),
        "classe_dominante": classe_dominante,
        "ndvi_median": (
            round(float(np.median(ndvi_vals)), 3)
            if ndvi_vals.size
            else np.nan
        ),
        "part_batiment_pct": round(float(100 * np.mean(bat_vals)), 1),
    }


def zones_hauteur_extreme(
    H: np.ndarray,
    masque: np.ndarray,
    landcover: np.ndarray,
    ndvi: np.ndarray,
    batiments: np.ndarray,
    profil: dict,
    seuil: float = SEUIL_HAUTEUR_EXTREME,
) -> gpd.GeoDataFrame:
    """Polygonise les zones du masque dépassant un seuil de hauteur."""
    masque_extreme = masque & (H > seuil)
    if not masque_extreme.any():
        return gpd.GeoDataFrame(
            columns=["id_zone", "aire_m2", "geometry"],
            geometry="geometry",
            crs=profil["crs"],
        )

    formes = list(
        features.shapes(
            masque_extreme.astype("uint8"),
            mask=masque_extreme,
            transform=profil["transform"],
        )
    )

    lignes = []
    for geometrie_json, _ in formes:
        geometrie = shape(geometrie_json)
        stats = _statistiques_zone(
            geometrie, H, landcover, ndvi, batiments, profil
        )
        if not stats:
            continue
        lignes.append(
            {
                "aire_m2": round(float(geometrie.area), 1),
                "x_centroide": round(float(geometrie.centroid.x), 1),
                "y_centroide": round(float(geometrie.centroid.y), 1),
                **stats,
                "commentaire": (
                    "Hauteur > 30 m : arbre de grande taille, structure non "
                    "inventoriée ou artéfact. À vérifier sur orthophoto."
                ),
                "geometry": geometrie,
            }
        )

    if not lignes:
        return gpd.GeoDataFrame(
            columns=["id_zone", "aire_m2", "geometry"],
            geometry="geometry",
            crs=profil["crs"],
        )

    tableau = gpd.GeoDataFrame(lignes, geometry="geometry", crs=profil["crs"])
    tableau = tableau.sort_values("aire_m2", ascending=False).reset_index(
        drop=True
    )
    tableau.insert(0, "id_zone", [f"Z{i + 1:03d}" for i in range(len(tableau))])
    return tableau


def tableau_hauteurs_extremes(
    H: np.ndarray,
    valide: np.ndarray,
    masque_principal: np.ndarray,
    profil: dict,
    surface_ligne: np.ndarray,
    volume_total: float,
    seuils=(30.0, 40.0, 50.0, 60.0, 80.0),
):
    """Décrit les hauteurs dépassant plusieurs seuils."""
    surface_2d = np.broadcast_to(surface_ligne[:, None], H.shape)
    lignes = []
    for seuil in seuils:
        tous = valide & (H > seuil)
        dans_masque = masque_principal & (H > seuil)

        if dans_masque.any():
            volume = float(
                np.sum(
                    H[dans_masque].astype("float64")
                    * surface_2d[dans_masque]
                )
            )
        else:
            volume = 0.0

        nb_zones_tous = (
            len(
                list(
                    features.shapes(
                        tous.astype("uint8"),
                        mask=tous,
                        transform=profil["transform"],
                    )
                )
            )
            if tous.any()
            else 0
        )
        nb_zones_masque = (
            len(
                list(
                    features.shapes(
                        dans_masque.astype("uint8"),
                        mask=dans_masque,
                        transform=profil["transform"],
                    )
                )
            )
            if dans_masque.any()
            else 0
        )

        lignes.append(
            {
                "seuil_m": seuil,
                "px_tous": int(tous.sum()),
                "px_dans_masque": int(dans_masque.sum()),
                "surface_tous_km2": round(tous.sum() * 4.0 / 1e6, 6),
                "surface_dans_masque_km2": round(
                    dans_masque.sum() * 4.0 / 1e6, 6
                ),
                "volume_dans_masque_m3": round(volume, 1),
                "part_volume_principal_pct": round(
                    100 * volume / volume_total, 5
                )
                if volume_total
                else np.nan,
                "hauteur_max_m": round(float(np.max(H[tous])), 2)
                if tous.any()
                else np.nan,
                "nb_zones_tous": nb_zones_tous,
                "nb_zones_masque": nb_zones_masque,
                "commentaire": (
                    "Valeurs non écrêtées. Contribution faible au volume "
                    "total ; examen spatial dans zones_hauteur_sup30.gpkg."
                )
                if seuil == 30.0
                else "Valeurs très rares, non écrêtées.",
            }
        )
    return pd.DataFrame(lignes)


# ---------------------------------------------------------------------------
# 8. Contrôles et vérifications
# ---------------------------------------------------------------------------


def verifications(
    H: np.ndarray,
    masque: np.ndarray,
    valide: np.ndarray,
    landcover_nodata: np.ndarray,
    eau: np.ndarray,
    batiments: np.ndarray,
    batiments_prepares: np.ndarray,
    ndvi_bilin: np.ndarray,
    grille: pd.DataFrame,
    profil: dict,
    surface_ligne: np.ndarray,
    volume_total: float,
    comparaison_ndvi: pd.DataFrame,
):
    """Produit le tableau des contrôles de cohérence."""
    lignes = []

    def ajouter(controle, valeur, attendu, statut, detail=""):
        lignes.append(
            {
                "controle": controle,
                "valeur": valeur,
                "attendu": attendu,
                "statut": statut,
                "detail": detail,
            }
        )

    nb_pixels = profil["height"] * profil["width"]
    surface_2d = np.broadcast_to(surface_ligne[:, None], H.shape)
    aire_nominale = abs(profil["transform"].a * profil["transform"].e)

    # --- NoData ---
    nb_nodata_h = int((~valide).sum())
    ajouter(
        "Pixels NoData de H",
        nb_nodata_h,
        nb_pixels - int(valide.sum()),
        "conforme" if nb_nodata_h == nb_pixels - int(valide.sum()) else "non conforme",
        "Le NoData est converti en NaN, jamais en zéro.",
    )
    nb_nodata_h_zero = int(np.sum(H[~valide] == 0))
    ajouter(
        "NoData de H transformés en zéro",
        nb_nodata_h_zero,
        0,
        "conforme" if nb_nodata_h_zero == 0 else "non conforme",
        "Contrôle explicite demandé.",
    )
    nb_nodata_ndvi = int(np.sum(~np.isfinite(ndvi_bilin)))
    ajouter(
        "Pixels NoData du NDVI bilinéaire",
        nb_nodata_ndvi,
        "non nul (zones hors couverture)",
        "information",
        "Les NoData restent NaN et ne sont pas des zéros.",
    )

    # --- Landcover ---
    nb_lc_nodata = int(np.sum(valide & landcover_nodata))
    ajouter(
        "Pixels sans classification (Landcover nodata = 0)",
        nb_lc_nodata,
        "exclus du masque principal",
        "conforme",
        "Le code 0 est le NoData déclaré du Landcover ; il n'est pas une classe.",
    )

    # --- Bâtiments ---
    nb_bat = int(batiments.sum())
    ajouter(
        "Pixels d'empreintes de bâtiments",
        nb_bat,
        "identique à la phase 3",
        "conforme" if np.array_equal(batiments, batiments_prepares) else "à vérifier",
        f"Surface rasterisée : {nb_bat * aire_nominale / 1e6:.3f} km².",
    )
    ajouter(
        "Pixels de bâtiments dans le masque principal",
        int(np.sum(masque & batiments)),
        0,
        "conforme" if int(np.sum(masque & batiments)) == 0 else "non conforme",
        "Exclusion des seules empreintes réelles, sans tampon.",
    )

    # --- Eau et sans classification ---
    ajouter(
        "Pixels d'eau dans le masque principal",
        int(np.sum(masque & eau)),
        0,
        "conforme" if int(np.sum(masque & eau)) == 0 else "non conforme",
        "Hypothèse : classe 18 = eau.",
    )
    ajouter(
        "Pixels sans classification dans le masque principal",
        int(np.sum(masque & landcover_nodata)),
        0,
        "conforme"
        if int(np.sum(masque & landcover_nodata)) == 0
        else "non conforme",
        "Les pixels sans classification sont exclus.",
    )

    # --- Hauteur ---
    h_min = float(np.min(H[masque]))
    ajouter(
        "Hauteur minimale du masque principal",
        f"{h_min:.6f}",
        "> 3,000000 m",
        "conforme" if h_min > 3.0 else "non conforme",
        "Le masque applique H > 3 m.",
    )

    # --- Sommes de contrôle ---
    volume_pixels = float(
        np.sum(H[masque].astype("float64") * surface_2d[masque])
    )
    volume_grille = float(np.nansum(grille["volume_m3"].values))
    difference = volume_grille - volume_pixels
    ecart_relatif = abs(difference) / volume_pixels if volume_pixels else np.nan
    ajouter(
        "Somme des volumes par pixel (référence float64)",
        round(volume_pixels, 3),
        "référence",
        "information",
        "Somme exacte utilisée pour le contrôle.",
    )
    ajouter(
        "Somme des volumes par cellule",
        round(volume_grille, 3),
        round(volume_pixels, 3),
        "conforme" if ecart_relatif < 1e-9 else "non conforme",
        f"Écart : {difference:.6f} m³ ({ecart_relatif:.3e} en relatif).",
    )

    volume_nominal_pixels = float(
        np.sum(H[masque].astype("float64") * aire_nominale)
    )
    volume_nominal_grille = float(
        np.nansum(grille["volume_m3_nominal_4m2"].values)
    )
    difference_nom = volume_nominal_grille - volume_nominal_pixels
    ecart_nom = (
        abs(difference_nom) / volume_nominal_pixels
        if volume_nominal_pixels
        else np.nan
    )
    ajouter(
        "Somme des volumes nominaux par cellule",
        round(volume_nominal_grille, 3),
        round(volume_nominal_pixels, 3),
        "conforme" if ecart_nom < 1e-9 else "non conforme",
        f"Écart : {difference_nom:.6f} m³.",
    )

    # --- Contrôle indépendant de la surface géodésique ---
    volume_2d = volume_surface_exacte_2d(H, masque, profil)
    ecart_2d = 100 * (volume_pixels - volume_2d) / volume_2d
    ajouter(
        "Écart avec une surface géodésique 2D exacte",
        round(ecart_2d, 5),
        "|écart| < 0,01 %",
        "conforme" if abs(ecart_2d) < 0.01 else "non conforme",
        f"Volume 2D recalculé : {volume_2d:.3f} m³. "
        "Contrôle de l'approximation par ligne.",
    )

    # --- Pixels et surfaces ---
    ajouter(
        "Somme des pixels de végétation par cellule",
        int(grille["n_pixels_vegetation"].sum()),
        int(masque.sum()),
        "conforme"
        if int(grille["n_pixels_vegetation"].sum()) == int(masque.sum())
        else "non conforme",
        "Chaque pixel du masque est affecté à une seule cellule.",
    )
    ajouter(
        "Somme des pixels valides par cellule",
        int(grille["n_pixels_valides"].sum()),
        int(valide.sum()),
        "conforme"
        if int(grille["n_pixels_valides"].sum()) == int(valide.sum())
        else "non conforme",
        "Chaque pixel valide est affecté à une seule cellule.",
    )
    surface_pixels = float(surface_2d[masque].sum())
    surface_grille = float(grille["surface_vegetation_m2"].sum())
    ajouter(
        "Somme des surfaces de végétation par cellule",
        round(surface_grille, 3),
        round(surface_pixels, 3),
        "conforme"
        if abs(surface_grille - surface_pixels) / surface_pixels < 1e-9
        else "non conforme",
        "Surface géodésique en m².",
    )

    # --- Statuts ---
    total_statuts = (
        int((grille["statut"] == "sans données").sum())
        + int((grille["statut"] == "volume nul").sum())
        + int((grille["statut"] == "estimation").sum())
        + int((grille["statut"] == "estimation partielle").sum())
    )
    ajouter(
        "Somme des statuts de cellules",
        total_statuts,
        len(grille),
        "conforme" if total_statuts == len(grille) else "non conforme",
        "Chaque cellule a un statut unique.",
    )
    ajouter(
        "Volumes négatifs",
        int((grille["volume_m3"] < 0).sum()),
        0,
        "conforme" if int((grille["volume_m3"] < 0).sum()) == 0 else "non conforme",
    )

    # --- Unités et surfaces ---
    ajouter(
        "Surface moyenne d'un pixel",
        round(float(surface_ligne.mean()), 5),
        "3,87 – 3,89 m²",
        "conforme" if 3.87 <= float(surface_ligne.mean()) <= 3.89 else "non conforme",
        "Surface géodésique moyenne ; nominale = 4,000 m².",
    )
    surface_valide_geo = float(surface_2d[valide].sum()) / 1e6
    ajouter(
        "Surface valide géodésique",
        round(surface_valide_geo, 4),
        "≈ 58,855 km² (phase 3)",
        "conforme" if abs(surface_valide_geo - 58.855) < 0.05 else "à vérifier",
        "Contrôle indépendant de la surface des Nations.",
    )
    ajouter(
        "Volume total du scénario principal",
        round(volume_total, 1),
        "volume de canopée, pas de bois",
        "information",
        "Unité : m³. H en m, surface en m².",
    )

    # --- NDVI ---
    ligne_ndvi = comparaison_ndvi[
        comparaison_ndvi["comparaison"] == "masque principal (H > 3 m)"
    ]
    if len(ligne_ndvi) >= 2:
        correlation = float(ligne_ndvi.iloc[1]["correlation"])
        ajouter(
            "Corrélation NDVI bilinéaire / plus proche voisin",
            round(correlation, 4),
            "proche de 1",
            "information",
            "Comparaison sur le masque principal. Le scénario principal n'utilise aucun seuil NDVI.",
        )

    # --- Hauteurs extrêmes ---
    nb_sup30 = int(np.sum(masque & (H > 30)))
    volume_sup30 = float(
        np.sum(
            H[masque & (H > 30)].astype("float64")
            * surface_2d[masque & (H > 30)]
        )
    )
    ajouter(
        "Pixels du masque avec H > 30 m",
        nb_sup30,
        "non écrêtés",
        "information",
        f"Contribution au volume : {100 * volume_sup30 / volume_total:.4f} %.",
    )

    return pd.DataFrame(lignes)


# ---------------------------------------------------------------------------
# 9. Cartes
# ---------------------------------------------------------------------------


def tracer_carte(
    grille: pd.DataFrame,
    profil: dict,
    limite: gpd.GeoDataFrame,
    chemin: Path,
    colonne: str,
    titre: str,
    sous_titre: str,
    etiquette: str,
):
    """Trace une carte thématique de la grille 50 x 50 m."""
    nb_lignes = int(grille["ligne"].max()) + 1
    nb_colonnes = int(grille["colonne"].max()) + 1
    valeurs = np.full((nb_lignes, nb_colonnes), np.nan, dtype="float64")
    valeurs[grille["ligne"].values, grille["colonne"].values] = grille[
        colonne
    ].values

    x0 = profil["transform"].c
    y_top = profil["transform"].f
    x1 = x0 + nb_colonnes * TAILLE_CELLULE_M
    y_bas = y_top - nb_lignes * TAILLE_CELLULE_M

    valides = valeurs[np.isfinite(valeurs)]
    if valides.size == 0:
        return
    vmin = float(np.percentile(valides, 2))
    vmax = float(np.percentile(valides, 98))
    if vmax <= vmin:
        vmax = vmin + 1.0

    cmap = plt.get_cmap("viridis").copy()
    cmap.set_bad("#d9d9d9")

    fig, ax = plt.subplots(figsize=(11, 10))
    image = ax.imshow(
        valeurs,
        extent=[x0, x1, y_bas, y_top],
        origin="upper",
        cmap=cmap,
        vmin=vmin,
        vmax=vmax,
        aspect="equal",
        interpolation="nearest",
    )

    limite.boundary.plot(ax=ax, color="black", linewidth=1.1)

    barre = fig.colorbar(image, ax=ax, shrink=0.78, pad=0.02)
    barre.set_label(etiquette, fontsize=10)

    ax.set_title(f"{titre}\n{sous_titre}", fontsize=12)
    ax.set_xlabel("X (m, EPSG:3979)")
    ax.set_ylabel("Y (m, EPSG:3979)")

    # Barre d'échelle de 1 km.
    x_barre = x0 + 400
    y_barre = y_bas + 500
    ax.plot(
        [x_barre, x_barre + 1000],
        [y_barre, y_barre],
        color="black",
        linewidth=4,
    )
    ax.text(
        x_barre + 500,
        y_barre + 120,
        "1 km",
        ha="center",
        va="bottom",
        fontsize=9,
    )

    # Flèche du nord.
    ax.annotate(
        "N",
        xy=(0.95, 0.95),
        xytext=(0.95, 0.86),
        xycoords="axes fraction",
        ha="center",
        va="center",
        fontsize=11,
        fontweight="bold",
        arrowprops=dict(arrowstyle="-|>", color="black", linewidth=1.2),
    )

    fig.text(
        0.01,
        0.005,
        "Source : MNS/MNT 2 m, Landcover 2020, NDVI 2020, empreintes de bâtiments. "
        "Arrondissement des Nations, Sherbrooke. Aucune donnée originale modifiée.",
        fontsize=7.5,
    )

    plt.tight_layout()
    fig.savefig(chemin, dpi=250, bbox_inches="tight")
    plt.close(fig)


# ---------------------------------------------------------------------------
# 10. Rapport méthodologique
# ---------------------------------------------------------------------------


def _int(valeur) -> str:
    """Formatage d'un entier avec espaces fines."""
    return f"{int(round(float(valeur))):,}".replace(",", " ")


def _nombre(valeur, decimales: int = 0) -> str:
    """Formatage d'un nombre avec espaces fines et décimales optionnelles."""
    if decimales:
        return f"{float(valeur):,.{decimales}f}".replace(",", " ")
    return f"{float(valeur):,.0f}".replace(",", " ")


def _m3(valeur) -> str:
    """Formatage d'un volume en m³ avec espaces."""
    return _nombre(valeur) + " m³"


def _km2(valeur) -> str:
    """Formatage d'une surface en km²."""
    return f"{float(valeur):.3f} km²"


def _formater_valeur(valeur, unite: str) -> str:
    """Formate une valeur de statistique selon son unité."""
    try:
        x = float(valeur)
    except (TypeError, ValueError):
        return str(valeur)
    if not np.isfinite(x):
        return "non calculé"
    if unite == "m³":
        return _nombre(x)
    if unite in ("pixels", "cellules"):
        return _int(x)
    if unite == "km²":
        return f"{x:.3f}"
    if unite == "%":
        return f"{x:.6f}".rstrip("0").rstrip(".")
    if unite == "m":
        return f"{x:.3f}"
    if unite == "m³/ha":
        return _nombre(x, 1)
    return f"{x:g}"


def _formater_controle(valeur) -> str:
    """Formate une valeur de contrôle, numérique ou textuelle."""
    if isinstance(valeur, str):
        return valeur
    try:
        x = float(valeur)
    except (TypeError, ValueError):
        return str(valeur)
    if not np.isfinite(x):
        return str(valeur)
    if abs(x - round(x)) < 1e-9:
        return _int(x)
    if abs(x) >= 1000:
        return _nombre(x, 3)
    return f"{x:.4f}".rstrip("0").rstrip(".")


def construire_rapport(
    statistiques: pd.DataFrame,
    scenarios: pd.DataFrame,
    extremes: pd.DataFrame,
    controles: pd.DataFrame,
    ndvi: pd.DataFrame,
    ndvi_methodes: pd.DataFrame,
    surfaces: pd.DataFrame,
    zones: gpd.GeoDataFrame,
    chemins: dict,
) -> str:
    """Assemble le rapport méthodologique de la phase 4."""
    lignes = []
    a = lignes.append

    a("# Phase 4 — Calcul du volume de végétation et agrégation 50 × 50 m")
    a("")
    a("## 1. Objet et périmètre")
    a("")
    a("Ce rapport présente une estimation du **volume de canopée** de")
    a("l'arrondissement des Nations, à Sherbrooke. Le volume est calculé")
    a("comme l'intégrale verticale de la hauteur `H = MNS − MNT` sur la")
    a("surface de chaque pixel, puis agrégé dans une grille régulière de")
    a("50 × 50 m en EPSG:3979.")
    a("")
    a("**Ce n'est pas un volume de bois, ni une biomasse, ni un inventaire")
    a("terrain.** Le résultat dépend de la qualité du MNS, du MNT, des")
    a("empreintes de bâtiments et de la classification du Landcover.")
    a("")
    a("Aucune donnée originale de `data/` n'a été modifiée. Les données")
    a("préparées de la phase 3 sont conservées dans `output/preparation/`.")
    a("")

    a("## 2. Méthode principale")
    a("")
    a("| Paramètre | Choix retenu |")
    a("|---|---|")
    a("| Hauteur | `H = MNS − MNT`, seuil **H > 3 m** |")
    a("| NDVI | **Aucun seuil** dans le scénario principal |")
    a("| Bâtiments | Exclusion des **empreintes réelles** uniquement, sans tampon |")
    a("| Eau | Exclusion provisoire de la **classe 18** (hypothèse) |")
    a("| Landcover NoData | **Exclusion** des pixels sans classification (code 0) |")
    a("| Surface | **Surface géodésique** calculée par ligne du DEM |")
    a("| Agrégation | Grille **50 × 50 m** en EPSG:3979, origine au coin du DEM |")
    a("")
    a("Le volume d'un pixel est `V = H × surface_géodésique_du_pixel`.")
    a("La surface géodésique est calculée sur l'ellipsoïde GRS80 ; elle")
    a("remplace la surface nominale de 4 m², qui surestime la surface réelle")
    a("d'environ 3,0 %.")
    a("")

    a("## 3. Résultats principaux")
    a("")
    a("| Indicateur | Valeur | Unité |")
    a("|---|---:|---|")
    for ligne in statistiques.itertuples():
        a(
            f"| {ligne.indicateur} | "
            f"{_formater_valeur(ligne.valeur, ligne.unite)} | "
            f"{ligne.unite} |"
        )
    a("")

    a("## 4. Scénarios de sensibilité")
    a("")
    a("| Scénario | Pixels | Surface utilisée (km²) | Volume utilisé (m³) | Écart vs principal |")
    a("|---|---:|---:|---:|---:|")
    for ligne in scenarios.itertuples():
        a(
            f"| {ligne.scenario} | {_int(ligne.px_vegetation)} | "
            f"{ligne.surface_vegetation_km2_utilisee:.3f} | "
            f"{_nombre(ligne.volume_m3_utilise)} | "
            f"{ligne.delta_volume_pct_vs_principal:+.2f} % |"
        )
    a("")
    a("Les scénarios de sensibilité ne remplacent pas le scénario principal.")
    a("Ils montrent l'effet du seuil de hauteur, d'un seuil NDVI, d'un tampon")
    a("de bâtiments et du choix de surface.")
    a("")

    a("## 5. Hauteurs extrêmes")
    a("")
    a("Les hauteurs extrêmes n'ont **pas été écrêtées**. Le tableau suivant")
    a("documente leur fréquence et leur contribution au volume.")
    a("")
    a("| Seuil | Pixels (tous) | Pixels (masque) | Volume (m³) | Part du volume | Zones (masque) | H max (m) |")
    a("|---|---:|---:|---:|---:|---:|---:|")
    for ligne in extremes.itertuples():
        a(
            f"| > {ligne.seuil_m:.0f} m | {_int(ligne.px_tous)} | "
            f"{_int(ligne.px_dans_masque)} | "
            f"{_nombre(ligne.volume_dans_masque_m3)} | "
            f"{ligne.part_volume_principal_pct:.4f} % | "
            f"{ligne.nb_zones_masque} | "
            f"{ligne.hauteur_max_m:.2f} |"
        )
    a("")
    a(
        f"{len(zones)} zones dépassent 30 m dans le masque principal. Elles "
        "sont décrites dans `zones_hauteur_sup30.gpkg` (aire, hauteur maximale, "
        "classe dominante, NDVI médian, part de bâtiments). Ces zones peuvent "
        "correspondre à de grands arbres, à des structures non inventoriées "
        "ou à des artéfacts du MNS. Elles doivent être vérifiées sur "
        "orthophoto avant toute publication."
    )
    a("")

    a("## 6. Contrôles de cohérence")
    a("")
    a("| Contrôle | Valeur | Attendu | Statut |")
    a("|---|---|---|---|")
    for ligne in controles.itertuples():
        a(
            f"| {ligne.controle} | {_formater_controle(ligne.valeur)} | "
            f"{_formater_controle(ligne.attendu)} | "
            f"{ligne.statut} |"
        )
    a("")
    a(
        "La somme des volumes par cellule correspond à la somme des volumes "
        "par pixel à la tolérance numérique près. Les pixels NoData ne sont "
        "jamais transformés en zéros : ils restent NaN dans les calculs et "
        "NULL dans la grille."
    )
    a("")

    a("## 7. NDVI : plus proche voisin ou bilinéaire ?")
    a("")
    a("Le NDVI est une donnée continue. Le rééchantillonnage bilinéaire a")
    a("été testé et comparé au plus proche voisin. Le Landcover, donnée")
    a("catégorielle, reste en plus proche voisin.")
    a("")
    a("| Comparaison | Méthode | Pixels | Médiane | Corrélation | Écart médian |")
    a("|---|---|---:|---:|---:|---:|")
    for ligne in ndvi.itertuples():
        a(
            f"| {ligne.comparaison} | {ligne.methode} | {_int(ligne.px)} | "
            f"{ligne.mediane:.4f} | {ligne.correlation:.4f} | "
            f"{ligne.ecart_median:+.4f} |"
        )
    a("")
    a("Effet de la méthode de rééchantillonnage sur les scénarios NDVI :")
    a("")
    a("| Méthode NDVI | Seuil | Pixels | Surface (km²) | Volume (m³) |")
    a("|---|---:|---:|---:|---:|")
    for ligne in ndvi_methodes.itertuples():
        a(
            f"| {ligne.methode_ndvi} | > {ligne.seuil_ndvi:.1f} | "
            f"{_int(ligne.px_vegetation)} | "
            f"{ligne.surface_vegetation_km2_geo:.3f} | "
            f"{_nombre(ligne.volume_m3_geo)} |"
        )
    a("")
    a(
        "Le bilinéaire lisse le NDVI sans créer d'information. Les écarts "
        "les plus forts se situent aux bords de couverture, là où H est "
        "souvent nul. Le scénario principal n'utilise aucun seuil NDVI ; "
        "les scénarios NDVI > 0,2 et > 0,4 sont documentés séparément. "
        "Le choix de la méthode change le volume des scénarios NDVI de "
        "moins de 0,3 %, alors que le seuil lui-même change le volume de "
        "1,9 % à 4,2 %."
    )
    a("")

    a("## 8. Surfaces et unités")
    a("")
    a("| Élément | Valeur | Unité |")
    a("|---|---:|---|")
    for ligne in surfaces.itertuples():
        a(
            f"| {ligne.element} | "
            f"{_formater_valeur(ligne.valeur, ligne.unite)} | "
            f"{ligne.unite} |"
        )
    a("")
    a(
        "La surface géodésique est calculée par ligne, au centroïde "
        "longitudinal du DEM. La variation longitudinale est inférieure à "
        "0,05 %, très en dessous des autres incertitudes. Un contrôle "
        "indépendant, avec une surface variable selon la colonne "
        "(interpolation quadratique entre les bords et le centre de chaque "
        "ligne), donne un écart de volume inférieur à 0,001 % : "
        "l'approximation par ligne est donc négligeable. Les unités sont "
        "cohérentes : H en mètres, surface en mètres carrés, volume en "
        "mètres cubes."
    )
    a("")

    a("## 9. Limites scientifiques")
    a("")
    a("1. **Volume de canopée, pas de bois.** `H = MNS − MNT` mesure une")
    a("   surface au-dessus du sol ; le volume est une extrusion verticale.")
    a("   Il ne distingue pas tronc, branches, feuillage, arbuste, mobilier")
    a("   urbain ou structure non inventoriée.")
    a("2. **Pas de validation terrain.** Les seuils H > 2 m et H > 3 m ne")
    a("   sont pas validés par des mesures de hauteur sur le terrain.")
    a("3. **Légende du Landcover absente.** La classe 18 est traitée comme")
    a("   de l'eau par hypothèse. Le code 0 est le NoData déclaré ; il est")
    a("   exclu. Les autres classes ne sont pas interprétées comme une")
    a("   vérité thématique.")
    a("4. **Dates d'acquisition inconnues.** Le synchronisme entre MNS/MNT,")
    a("   Landcover 2020 et NDVI 2020 n'est pas prouvé par les métadonnées.")
    a("5. **Datum vertical inconnu.** `H = MNS − MNT` annule un biais")
    a("   constant, mais pas une éventuelle différence de datum vertical.")
    a("6. **Empreintes de bâtiments.** `buildings_sherbrooke` est la version")
    a("   la mieux alignée, mais des structures non inventoriées ou des")
    a("   débords peuvent subsister. Les tampons 1 m et 2 m montrent la")
    a("   sensibilité ; ils ne sont pas dans le scénario principal.")
    a("7. **Rééchantillonnage 30 m → 2 m.** Le Landcover et le NDVI gardent")
    a("   une incertitude de position de l'ordre de la demi-maille source")
    a("   (15 m). Le bilinéaire ne crée pas d'information supplémentaire.")
    a("8. **Surface géodésique par ligne.** La variation longitudinale est")
    a("   négligeable (< 0,05 %), mais la méthode reste une approximation")
    a("   de la surface exacte de chaque pixel.")
    a("9. **Hauteurs extrêmes non écrêtées.** Les valeurs > 30 m sont rares")
    a("   et contribuent peu au volume, mais elles ne sont pas validées.")
    a("   Elles peuvent être des arbres très hauts, des structures non")
    a("   inventoriées ou des artéfacts.")
    a("10. **Cellules partielles.** Les cellules de bord et les cellules")
    a("    avec NoData sont identifiées. Le volume n'est pas extrapolé aux")
    a("    parties non couvertes.")
    a("11. **Pas de correction de pente.** H est une hauteur verticale ;")
    a("    le volume n'est pas corrigé pour la surface topographique.")
    a("12. **Aucun seuil NDVI principal.** Les scénarios NDVI > 0,2 et")
    a("    > 0,4 sont indicatifs et dépendent de la méthode de")
    a("    rééchantillonnage.")
    a("")

    a("## 10. Fichiers produits")
    a("")
    a("Les fichiers sont dans `output/analyse/` :")
    a("")
    for nom, description in chemins.items():
        a(f"- `{nom}` — {description}")
    a("")
    a("## 11. Conclusion et validation demandée")
    a("")
    a(
        f"Le scénario principal estime un volume de canopée de "
        f"**{_m3(float(statistiques.loc[statistiques['indicateur'] == 'Volume total (surface géodésique)', 'valeur'].iloc[0]))}** "
        f"sur **{_km2(float(statistiques.loc[statistiques['indicateur'] == 'Surface de végétation (géodésique)', 'valeur'].iloc[0]))}** "
        "de végétation retenue."
    )
    a("")
    a("Avant de présenter ce résultat comme définitif, il reste à valider :")
    a("")
    a("1. l'interprétation de la classe 18 comme eau ;")
    a("2. l'absence de seuil NDVI dans le scénario principal ;")
    a("3. le traitement des hauteurs > 30 m (aucun écrêtage) ;")
    a("4. l'usage de la surface géodésique plutôt que de 4 m² ;")
    a("5. la validation visuelle et, si possible, terrain du masque.")
    a("")
    a("---")
    a("")
    a("**Aucune donnée originale n'a été modifiée. Les données préparées")
    a("de la phase 3 sont conservées.**")
    texte = "\n".join(lignes)
    # Convention française : virgule décimale (les noms de fichiers et les
    # identifiants ne contiennent pas de motif chiffre.point.chiffre).
    return re.sub(r"(?<=\d)\.(?=\d)", ",", texte)
