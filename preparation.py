"""Préparation des données pour l'analyse de la végétation (phase 3).

Ce module ne calcule PAS de volume. Il prépare et documente :

* la validation de la limite de l'arrondissement des Nations par ses
  attributs (NUMERO, NOM), et non par la seule plus grande entité ;
* la lecture du couple MNS/MNT (DSM/DTM) du secteur 4 et le calcul de la
  hauteur H = DSM - DTM ;
* l'alignement des différentes versions de bâtiments sur le DEM ;
* le rééchantillonnage du Landcover (30 m) et du NDVI (30 m) sur la grille
  du DEM (2 m), par plus proche voisin (aucune moyenne de codes) ;
* la construction de masques de végétation préparatoires pour deux seuils
  de hauteur (H > 2 m et H > 3 m), en excluant uniquement les empreintes
  réelles des bâtiments et l'eau.

Toutes les sorties sont écrites dans output/preparation/. Les fichiers de
data/ ne sont jamais modifiés.
"""

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import rasterio
from pyproj import Geod, Proj, Transformer
from rasterio import features
from rasterio.warp import Resampling, reproject

from src.config import CRS_REFERENCE, NODATA_PREPARE

# Grille et profil communs (remplis par charger_dem).
# On garde un dictionnaire simple pour éviter une classe inutile.
PROFIL_DEM = {}


def chemin_par_motif(sources: pd.DataFrame, motif: str) -> str:
    """Retourne le chemin de lecture du premier fichier dont le nom correspond.

    Le motif est une expression régulière appliquée au nom du fichier.
    """
    masque = sources["nom"].astype(str).str.match(motif, case=False, na=False)
    lignes = sources[masque]
    if lignes.empty:
        raise FileNotFoundError(f"Aucune source ne correspond à {motif}")
    return str(lignes.iloc[0]["chemin_lecture"])


# ---------------------------------------------------------------------------
# 1. Limite des Nations : validation par les attributs
# ---------------------------------------------------------------------------


def _lire_couches_avec_attributs(sources: pd.DataFrame) -> list:
    """Retourne les couches vectorielles qui possèdent les champs NUMERO et NOM."""
    candidats = []
    for _, source in sources[sources["type"] == "vecteur"].iterrows():
        try:
            couches = [nom for nom, _ in pyogrio.list_layers(source["chemin_lecture"])]
        except Exception:
            continue
        for couche in couches:
            try:
                gdf = gpd.read_file(source["chemin_lecture"], layer=couche)
            except Exception:
                continue
            if {"NUMERO", "NOM"}.issubset(gdf.columns):
                candidats.append((source, couche, gdf))
    return candidats


def valider_limite_par_attributs(sources: pd.DataFrame, surface_dem_km2: float):
    """Valide la limite des Nations avec NUMERO et NOM, puis la retourne.

    Retourne (limite_3979, tableau_de_controle).

    On ne choisit pas « le plus grand polygone » : on vérifie que le champ
    NUMERO vaut 4, que le champ NOM contient « Nations », que les doublons
    sont exactement deux copies de chaque arrondissement, et que la surface
    obtenue correspond à celle du DEM valide.
    """
    candidats = _lire_couches_avec_attributs(sources)
    if not candidats:
        raise ValueError("Aucune couche avec les champs NUMERO et NOM n'a été trouvée")

    # On privilégie le fichier dont le nom contient « Arrondissement ».
    candidats.sort(
        key=lambda item: "arrondissement" not in item[0]["nom"].lower()
    )
    source, couche, gdf = candidats[0]

    controles = []

    def ajouter(controle, valeur, attendu, statut, detail=""):
        controles.append(
            {
                "controle": controle,
                "valeur": valeur,
                "attendu": attendu,
                "statut": statut,
                "detail": detail,
            }
        )

    ajouter(
        "Couche utilisée",
        f"{source['nom']} / {couche}",
        "couche avec NUMERO et NOM",
        "information",
        "La limite est identifiée par ses attributs, pas par sa taille.",
    )
    ajouter("Nombre d'entités", len(gdf), "8 (4 arrondissements x 2)", "information")
    ajouter("SCR déclaré", str(gdf.crs), "SCR présent", "conforme" if gdf.crs else "non conforme")

    vides = int(gdf.geometry.isna().sum() + gdf.geometry.is_empty.sum())
    invalides = int((~gdf.geometry[gdf.geometry.notna()].is_valid).sum())
    ajouter("Géométries vides", vides, "0", "conforme" if vides == 0 else "non conforme")
    ajouter(
        "Géométries invalides",
        invalides,
        "0",
        "conforme" if invalides == 0 else "à corriger",
    )

    # Unicité des couples (NUMERO, NOM)
    couples = gdf.groupby(["NUMERO", "NOM"], dropna=False).size()
    doublons_exacts = bool((couples == 2).all()) and len(couples) == 4
    ajouter(
        "Unicité des arrondissements",
        f"{len(couples)} couples uniques, effectifs {sorted(couples.tolist())}",
        "4 couples, chacun répété 2 fois",
        "conforme" if doublons_exacts else "à vérifier",
        "Doublons attendus dans le fichier source.",
    )

    # Correspondance NUMERO -> NOM
    correspondance = (
        gdf[["NUMERO", "NOM"]]
        .drop_duplicates()
        .sort_values("NUMERO")
    )
    ajouter(
        "Correspondance NUMERO/NOM",
        " | ".join(
            f"{str(r.NUMERO)} = {r.NOM}" for r in correspondance.itertuples()
        ),
        "NUMERO 4 = Arrondissement des Nations",
        "information",
    )

    numero_nations = correspondance[
        correspondance["NOM"].astype(str).str.contains("Nations", case=False, na=False)
    ]
    numero_ok = (
        len(numero_nations) == 1
        and str(numero_nations.iloc[0]["NUMERO"]).strip() == "4"
    )
    ajouter(
        "NUMERO associé à Nations",
        ", ".join(numero_nations["NUMERO"].astype(str).tolist()) or "aucun",
        "4",
        "conforme" if numero_ok else "non conforme",
    )

    # Sélection par attributs
    masque = (
        gdf["NUMERO"].astype(str).str.strip().eq("4")
        & gdf["NOM"].astype(str).str.contains("Nations", case=False, na=False)
    )
    nb_selection = int(masque.sum())
    ajouter(
        "Sélection NUMERO=4 ET NOM contient Nations",
        nb_selection,
        "2 entités (doublon)",
        "conforme" if nb_selection == 2 else "non conforme",
    )
    if nb_selection == 0:
        raise ValueError("Aucune entité NUMERO=4 / NOM=Nations trouvée")

    limite = gdf[masque].dissolve().to_crs(CRS_REFERENCE)

    # Surfaces
    surface_3979 = float(limite.area.sum()) / 1e6
    ajouter(
        "Surface planimétrique (EPSG:3979)",
        f"{surface_3979:.3f} km²",
        f"{surface_dem_km2:.3f} km² (DEM valide)",
        "conforme"
        if abs(surface_3979 - surface_dem_km2) <= 0.05
        else "à vérifier",
        "Écart accepté : 0,05 km².",
    )

    # Emprise
    g = limite.total_bounds
    ajouter(
        "Emprise (EPSG:3979)",
        f"{g[0]:.0f}, {g[1]:.0f} → {g[2]:.0f}, {g[3]:.0f}",
        "emprise du DEM du secteur 4",
        "information",
    )

    return limite, pd.DataFrame(controles)


# ---------------------------------------------------------------------------
# 2. DEM : lecture et hauteur H = DSM - DTM
# ---------------------------------------------------------------------------


def charger_dem(sources: pd.DataFrame):
    """Lit le MNS et le MNT du secteur 4 et calcule H = DSM - DTM.

    Retourne (H, profil, surface_valide_km2, chemins).
    H vaut NaN là où l'un des deux rasters est sans valeur.
    """
    chemin_dsm = chemin_par_motif(sources, r"arrondissement_4_dsm\.tif$")
    chemin_dtm = chemin_par_motif(sources, r"arrondissement_4_dtm\.tif$")

    with rasterio.open(chemin_dsm) as src:
        dsm = src.read(1, masked=True).astype("float32")
        profil = {
            "height": src.height,
            "width": src.width,
            "crs": src.crs,
            "transform": src.transform,
        }
        grille_dsm = (src.width, src.height, src.transform, src.crs)

    with rasterio.open(chemin_dtm) as src:
        dtm = src.read(1, masked=True).astype("float32")
        grille_dtm = (src.width, src.height, src.transform, src.crs)

    if grille_dsm != grille_dtm:
        raise ValueError("Le MNS et le MNT ne sont pas sur la même grille")

    H = np.where(dsm.mask | dtm.mask, np.nan, (dsm - dtm).data)
    H = H.astype("float32")

    valide = np.isfinite(H)
    surface_valide_km2 = float(valide.sum()) * 4.0 / 1e6

    PROFIL_DEM.clear()
    PROFIL_DEM.update(profil)

    return H, profil, surface_valide_km2, (chemin_dsm, chemin_dtm)


# ---------------------------------------------------------------------------
# 3. Rééchantillonnage sur la grille du DEM (plus proche voisin)
# ---------------------------------------------------------------------------


def reprojecter_sur_grille(
    chemin: str,
    profil: dict,
    dtype: str,
    valeur_remplissage,
    nodata_destination,
    methode: Resampling,
) -> np.ndarray:
    """Rééchantillonne un raster sur la grille du DEM.

    Le plus proche voisin est utilisé pour les données catégorielles
    (Landcover) : on ne moyenne jamais des codes de classe.
    """
    sortie = np.full(
        (profil["height"], profil["width"]), valeur_remplissage, dtype=dtype
    )
    with rasterio.open(chemin) as src:
        reproject(
            source=src.read(1),
            destination=sortie,
            src_transform=src.transform,
            src_crs=src.crs,
            src_nodata=src.nodata,
            dst_transform=profil["transform"],
            dst_crs=profil["crs"],
            dst_nodata=nodata_destination,
            resampling=methode,
        )
    return sortie


def charger_landcover(sources: pd.DataFrame, profil: dict) -> np.ndarray:
    """Landcover 2020 du secteur 4, rééchantillonné à 2 m par plus proche voisin."""
    chemin = chemin_par_motif(sources, r"arrondissement_4_landcover_2020\.tif$")
    return reprojecter_sur_grille(
        chemin, profil, "uint8", 0, 0, Resampling.nearest
    )


def charger_ndvi(sources: pd.DataFrame, profil: dict) -> np.ndarray:
    """NDVI 2020 (ndvi_b), rééchantillonné à 2 m par plus proche voisin."""
    chemin = chemin_par_motif(sources, r"ndvi_b\.tif$")
    return reprojecter_sur_grille(
        chemin, profil, "float32", np.nan, np.nan, Resampling.nearest
    )


# ---------------------------------------------------------------------------
# 4. Empreintes des bâtiments
# ---------------------------------------------------------------------------


def rasteriser_empreintes(
    gdf: gpd.GeoDataFrame, profil: dict, limite: gpd.GeoDataFrame
) -> np.ndarray:
    """Rasterise les empreintes de bâtiments sur la grille du DEM (0/1).

    all_touched=False : on ne retient que les pixels dont le centre tombe
    dans l'empreinte réelle. On n'utilise ni buffer ni dilatation, afin de
    n'exclure que les empreintes réelles.
    """
    g = gdf.to_crs(CRS_REFERENCE)
    g = g[g.geometry.notna() & ~g.geometry.is_empty]
    g = g[g.intersects(limite.geometry.iloc[0])]

    if g.empty:
        return np.zeros((profil["height"], profil["width"]), dtype=bool)

    formes = ((geom, 1) for geom in g.geometry)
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
# 5. Masques de végétation préparatoires
# ---------------------------------------------------------------------------


def construire_masque(
    H: np.ndarray,
    batiments: np.ndarray,
    eau: np.ndarray,
    seuil: float,
) -> np.ndarray:
    """Construit un masque 1/0/255 pour un seuil de hauteur donné.

    1   = candidat végétation (H > seuil, hors bâtiment, hors eau)
    0   = pixel valide mais non retenu
    255 = NoData / hors zone d'étude
    """
    valide = np.isfinite(H)
    masque = np.full(H.shape, 255, dtype="uint8")

    masque[valide] = 0
    candidat = valide & (H > seuil) & ~batiments & ~eau
    masque[candidat] = 1
    return masque


def ecrire_raster(
    chemin, tableau: np.ndarray, profil: dict, dtype: str, nodata
) -> None:
    """Écrit un raster GeoTIFF compressé dans output/preparation/."""
    p = {
        "driver": "GTiff",
        "height": profil["height"],
        "width": profil["width"],
        "count": 1,
        "dtype": dtype,
        "crs": profil["crs"],
        "transform": profil["transform"],
        "nodata": nodata,
        "compress": "deflate",
    }
    if profil["width"] > 512 and profil["height"] > 512:
        p.update(tiled=True, blockxsize=512, blockysize=512)
    with rasterio.open(chemin, "w", **p) as dst:
        dst.write(tableau.astype(dtype), 1)


# ---------------------------------------------------------------------------
# 6. Métriques : seuils, classes, NDVI, surfaces
# ---------------------------------------------------------------------------


def statistiques_hauteur(H, masque_bool) -> dict:
    """Statistiques de hauteur sur un masque booléen."""
    valeurs = H[masque_bool]
    valeurs = valeurs[np.isfinite(valeurs)]
    if valeurs.size == 0:
        return {}
    return {
        "H_med": float(np.median(valeurs)),
        "H_moy": float(valeurs.mean()),
        "H_p90": float(np.percentile(valeurs, 90)),
        "H_p99": float(np.percentile(valeurs, 99)),
        "H_max": float(valeurs.max()),
        "somme_H_m": float(valeurs.sum()),
    }


def comparer_seuils(H, ndvi, batiments, eau, surface_pixel_m2: float):
    """Compare les seuils H > 2 m et H > 3 m (surfaces, hauteurs, NDVI)."""
    valide = np.isfinite(H)
    lignes = []
    for seuil in (2.0, 3.0):
        brut = valide & (H > seuil)
        sans_bat = brut & ~batiments
        final = sans_bat & ~eau
        stats = statistiques_hauteur(H, final)
        nv = ndvi[final & np.isfinite(ndvi)]
        lignes.append(
            {
                "seuil_m": seuil,
                "px_brut": int(brut.sum()),
                "px_sans_batiments": int(sans_bat.sum()),
                "px_final": int(final.sum()),
                "surface_finale_km2_plan": round(final.sum() * 4.0 / 1e6, 3),
                "surface_finale_km2_geod": round(
                    final.sum() * surface_pixel_m2 / 1e6, 3
                ),
                **{cle: round(val, 2) for cle, val in stats.items()},
                "NDVI_med": round(float(np.median(nv)), 3) if nv.size else np.nan,
                "NDVI_p10": (
                    round(float(np.percentile(nv, 10)), 3) if nv.size else np.nan
                ),
            }
        )
    return pd.DataFrame(lignes)


def statistiques_bande_delta(H, ndvi, batiments, eau):
    """Décrit la bande 2 m < H <= 3 m (ce que le seuil 3 m retire)."""
    valide = np.isfinite(H)
    bande = valide & (H > 2) & (H <= 3) & ~batiments & ~eau
    stats = statistiques_hauteur(H, bande)
    nv = ndvi[bande & np.isfinite(ndvi)]
    return {
        "px": int(bande.sum()),
        "surface_km2_plan": round(bande.sum() * 4.0 / 1e6, 3),
        **{cle: round(val, 2) for cle, val in stats.items()},
        "NDVI_med": round(float(np.median(nv)), 3) if nv.size else np.nan,
        "NDVI_p25": round(float(np.percentile(nv, 25)), 3) if nv.size else np.nan,
        "NDVI_p75": round(float(np.percentile(nv, 75)), 3) if nv.size else np.nan,
    }


def statistiques_classes(landcover, H, ndvi, batiments, eau):
    """Statistiques par classe de Landcover (sans interpréter la légende)."""
    valide = np.isfinite(H)
    lignes = []
    for classe in sorted(int(c) for c in np.unique(landcover)):
        m = valide & (landcover == classe)
        if not m.any():
            continue
        m_final = m & ~batiments & ~eau
        stats = statistiques_hauteur(H, m)
        nv = ndvi[m & np.isfinite(ndvi)]
        lignes.append(
            {
                "classe": classe,
                "px_total": int(m.sum()),
                "surface_totale_km2": round(m.sum() * 4.0 / 1e6, 3),
                "px_H2": int((m_final & (H > 2)).sum()),
                "px_H3": int((m_final & (H > 3)).sum()),
                "surface_H2_km2": round((m_final & (H > 2)).sum() * 4.0 / 1e6, 3),
                "surface_H3_km2": round((m_final & (H > 3)).sum() * 4.0 / 1e6, 3),
                "delta_2_3_km2": round(
                    ((m_final & (H > 2)).sum() - (m_final & (H > 3)).sum())
                    * 4.0
                    / 1e6,
                    3,
                ),
                "H_med": round(stats.get("H_med", np.nan), 2),
                "H_moy": round(stats.get("H_moy", np.nan), 2),
                "H_p90": round(stats.get("H_p90", np.nan), 2),
                "NDVI_med": round(float(np.median(nv)), 3) if nv.size else np.nan,
                "part_H2_pct": round(100 * (m_final & (H > 2)).sum() / m.sum(), 1),
                "part_H3_pct": round(100 * (m_final & (H > 3)).sum() / m.sum(), 1),
                "legende_officielle": "absente dans les métadonnées",
            }
        )
    return pd.DataFrame(lignes)


def sensibilite_ndvi(masque_H2, ndvi, seuils_ndvi=(0.0, 0.1, 0.2, 0.3, 0.4, 0.5)):
    """Montre l'effet de seuils NDVI, SANS en adopter un.

    Ces valeurs servent uniquement à documenter la sensibilité. Aucun seuil
    NDVI n'est choisi dans cette phase.
    """
    base = masque_H2 == 1
    lignes = []
    for seuil in seuils_ndvi:
        garde = base & np.isfinite(ndvi) & (ndvi > seuil)
        lignes.append(
            {
                "seuil_ndvi": seuil,
                "px_retenus": int(garde.sum()),
                "surface_km2": round(garde.sum() * 4.0 / 1e6, 3),
                "part_du_masque_pct": round(100 * garde.sum() / max(base.sum(), 1), 1),
                "statut": "seuil non adopté (documentation seulement)",
            }
        )
    return pd.DataFrame(lignes)


# ---------------------------------------------------------------------------
# 7. Alignement des bâtiments
# ---------------------------------------------------------------------------


def charger_adresses(sources: pd.DataFrame, limite: gpd.GeoDataFrame):
    """Charge les adresses, les reprojette et garde celles dans Nations."""
    chemin = chemin_par_motif(sources, r"^Adresse.*\.csv$")
    table = pd.read_csv(chemin, encoding="utf-8-sig", low_memory=False)
    points = gpd.GeoDataFrame(
        table[["x", "y"]].copy(),
        geometry=gpd.points_from_xy(table["x"], table["y"]),
        crs="EPSG:3857",  # SCR déduit, non déclaré dans le CSV
    ).to_crs(CRS_REFERENCE)
    return points[points.within(limite.geometry.iloc[0])]


def alignement_batiments(sources, H, profil, limite, adresses):
    """Mesure l'alignement de chaque version de bâtiments sur le DEM.

    Indicateurs :
    * hauteur médiane H = DSM - DTM sur les empreintes rasterisées : une
      version bien alignée donne ~6-8 m sur des bâtiments résidentiels ;
      une version décalée donne une valeur faible (~2 m) ;
    * distance médiane entre les adresses et les empreintes (point-polygone).
    """
    versions = [
        ("buildings_sherbrooke.gpkg", "référence candidate"),
        ("buildings_a.gpkg", "variante archive"),
        ("buildings_b.gpkg", "variante archive"),
        ("buildings_c.gpkg", "variante archive"),
        ("buildings_d.gpkg", "variante archive"),
    ]
    lignes = []
    for nom, role in versions:
        ligne = {"version": nom, "role": role}
        try:
            motif = "^" + nom.replace(".", r"\.") + "$"
            chemin = chemin_par_motif(sources, motif)
            gdf = gpd.read_file(chemin)
            ligne["scr"] = gdf.crs.to_string() if gdf.crs else "absent"
            ligne["nb_entites"] = len(gdf)
            ligne["emprise_gauche"] = round(float(gdf.total_bounds[0]), 1)
            ligne["emprise_bas"] = round(float(gdf.total_bounds[1]), 1)
            ligne["emprise_droite"] = round(float(gdf.total_bounds[2]), 1)
            ligne["emprise_haut"] = round(float(gdf.total_bounds[3]), 1)

            if gdf.crs is None:
                ligne["verdict"] = "inutilisable (SCR absent)"
                lignes.append(ligne)
                continue

            g3979 = gdf.to_crs(CRS_REFERENCE)
            dedans = g3979[g3979.intersects(limite.geometry.iloc[0])]
            ligne["nb_dans_zone"] = len(dedans)

            if dedans.empty:
                ligne["verdict"] = "inutilisable (hors zone d'étude)"
                lignes.append(ligne)
                continue

            # Rasterisation et hauteur
            empreintes = rasteriser_empreintes(dedans, profil, limite)
            stats = statistiques_hauteur(H, empreintes)
            ligne["px_empreintes"] = int(empreintes.sum())
            ligne["surface_km2"] = round(empreintes.sum() * 4.0 / 1e6, 3)
            ligne["H_med"] = round(stats.get("H_med", np.nan), 2)
            ligne["H_moy"] = round(stats.get("H_moy", np.nan), 2)
            ligne["H_p90"] = round(stats.get("H_p90", np.nan), 2)

            # Distance aux adresses (point -> polygone)
            jointure = gpd.sjoin_nearest(
                adresses[["geometry"]],
                dedans[["geometry"]],
                how="left",
                distance_col="distance",
            )
            distances = jointure["distance"].dropna()
            if len(distances):
                ligne["dist_adresse_med_m"] = round(float(distances.median()), 2)
                ligne["pct_dist_lt_10m"] = round(
                    100 * float((distances < 10).mean()), 1
                )
            else:
                ligne["dist_adresse_med_m"] = np.nan
                ligne["pct_dist_lt_10m"] = np.nan

            # Verdict simple et explicite
            h_med = ligne.get("H_med", np.nan)
            d_med = ligne.get("dist_adresse_med_m", np.nan)
            if pd.notna(h_med) and h_med >= 5 and pd.notna(d_med) and d_med <= 5:
                ligne["verdict"] = "aligné (recommandé)"
            elif pd.notna(h_med) and h_med < 3:
                ligne["verdict"] = "décalé (H trop faible sur les empreintes)"
            elif pd.notna(d_med) and d_med > 8:
                ligne["verdict"] = "décalé (distance aux adresses élevée)"
            else:
                ligne["verdict"] = "à vérifier"
        except Exception as erreur:
            ligne["verdict"] = f"erreur : {erreur}"
        lignes.append(ligne)

    return pd.DataFrame(lignes)


# ---------------------------------------------------------------------------
# 8. Décalage des rasters sources par rapport à la grille du DEM
# ---------------------------------------------------------------------------


def rapport_decalage_rasters(sources: pd.DataFrame, profil: dict) -> pd.DataFrame:
    """Documente le décalage d'origine entre Landcover/NDVI et le DEM.

    On compare les coins supérieurs gauches après reprojection dans
    EPSG:3979. Le décalage d'origine n'est pas une erreur de pixel : il
    explique pourquoi un rééchantillonnage est nécessaire. Le plus proche
    voisin est utilisé pour ne jamais moyenner des codes de classe.
    """
    dem_gauche = profil["transform"].c
    dem_haut = profil["transform"].f
    dem_res = abs(profil["transform"].a)

    couches = [
        ("Landcover 2020", r"arrondissement_4_landcover_2020\.tif$"),
        ("NDVI 2020 (ndvi_b)", r"ndvi_b\.tif$"),
    ]
    lignes = []
    for nom, motif in couches:
        chemin = chemin_par_motif(sources, motif)
        with rasterio.open(chemin) as src:
            meme_scr = src.crs == profil["crs"]
            if meme_scr:
                gauche_src, bas_src, droite_src, haut_src = (
                    Transformer.from_crs(
                        src.crs, CRS_REFERENCE, always_xy=True
                    ).transform_bounds(
                        src.bounds.left,
                        src.bounds.bottom,
                        src.bounds.right,
                        src.bounds.top,
                        densify_pts=21,
                    )
                )
            else:
                # SCR différent : comparer les origines XY n'a pas de sens
                # (rectangles non parallèles après changement de projection).
                gauche_src = haut_src = np.nan
            res_x = abs(src.res[0])
            scr = src.crs.to_string()

        if meme_scr:
            decalage_x = round(gauche_src - dem_gauche, 1)
            decalage_y = round(haut_src - dem_haut, 1)
            note = (
                "Décalage d'origine dans le même SCR, pas une erreur de pixel. "
                "L'incertitude de position reste de l'ordre de la demi-maille "
                "source (15 m pour 30 m)."
            )
        else:
            decalage_x = np.nan
            decalage_y = np.nan
            note = (
                "SCR différent du DEM : le décalage d'origine XY n'est pas "
                "comparable. La couche est reprojetée sur la grille du DEM "
                "par plus proche voisin."
            )

        lignes.append(
            {
                "couche": nom,
                "scr_source": scr,
                "scr_dem": profil["crs"].to_string(),
                "meme_scr": "oui" if meme_scr else "non",
                "resolution_source_m": round(res_x, 1),
                "resolution_dem_m": round(dem_res, 1),
                "origine_source_x": round(gauche_src, 1) if meme_scr else np.nan,
                "origine_source_y": round(haut_src, 1) if meme_scr else np.nan,
                "origine_dem_x": round(dem_gauche, 1),
                "origine_dem_y": round(dem_haut, 1),
                "decalage_x_m": decalage_x,
                "decalage_y_m": decalage_y,
                "methode": "plus proche voisin (aucune moyenne)",
                "note": note,
            }
        )
    return pd.DataFrame(lignes)


# ---------------------------------------------------------------------------
# 9. Surfaces et distorsion
# ---------------------------------------------------------------------------


def _boite_densifiee(profil: dict, n: int = 200):
    """Construit un polygone densifié de l'emprise du DEM (pour la géodésie)."""
    from shapely.geometry import Polygon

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


def rapport_surfaces(limite: gpd.GeoDataFrame, profil: dict) -> pd.DataFrame:
    """Compare surface nominale (4 m²) et surface géodésique réelle.

    Aucun facteur n'est choisi : on documente les deux méthodes.
    """
    geod = Geod(ellps="GRS80")

    # Limite des Nations
    g3979 = limite.to_crs(3979)
    g4326 = limite.to_crs(4326)
    g32619 = limite.to_crs(32619)
    area_3979 = float(g3979.area.iloc[0]) / 1e6
    area_geo, _ = geod.geometry_area_perimeter(g4326.geometry.iloc[0])
    area_geo = abs(area_geo) / 1e6
    area_utm = float(g32619.area.iloc[0]) / 1e6

    # Rectangle du DEM
    boite = _boite_densifiee(profil)
    boite_4326 = gpd.GeoSeries([boite], crs=CRS_REFERENCE).to_crs(4326).iloc[0]
    area_boite_geo, _ = geod.geometry_area_perimeter(boite_4326)
    area_boite_geo = abs(area_boite_geo) / 1e6
    area_boite_plan = boite.area / 1e6
    nb_pixels = profil["width"] * profil["height"]
    pixel_geo = area_boite_geo * 1e6 / nb_pixels

    # Facteurs d'échelle aux coins et au centroïde
    transformateur = Transformer.from_crs(CRS_REFERENCE, "EPSG:4326", always_xy=True)
    projection = Proj(3979)
    x0 = boite.bounds[0]
    y0 = boite.bounds[1]
    x1 = boite.bounds[2]
    y1 = boite.bounds[3]
    coins = {
        "coin bas-gauche": (x0, y0),
        "coin bas-droite": (x1, y0),
        "coin haut-gauche": (x0, y1),
        "coin haut-droite": (x1, y1),
        "centroïde": ((x0 + x1) / 2, (y0 + y1) / 2),
    }
    facteurs = {}
    for nom, (x, y) in coins.items():
        lon, lat = transformateur.transform(x, y)
        facteurs[nom] = projection.get_factors(lon, lat).areal_scale

    lignes = [
        {
            "element": "Surface du pixel (nominale)",
            "methode": "4 m × 4 m dans EPSG:3979",
            "valeur": 4.0,
            "unite": "m²",
            "note": "Valeur utilisée par défaut dans les SIG ; ne tient pas compte de la distorsion.",
        },
        {
            "element": "Surface du pixel (géodésique)",
            "methode": "Surface géodésique du rectangle DEM / nombre de pixels",
            "valeur": round(pixel_geo, 4),
            "unite": "m²",
            "note": "Calcul sur l'ellipsoïde GRS80, sans choisir de facteur correctif.",
        },
        {
            "element": "Facteur d'échelle surfacique (centroïde)",
            "methode": "pyproj.Proj.get_factors",
            "valeur": round(facteurs["centroïde"], 5),
            "unite": "sans unité",
            "note": "1,031 signifie que la surface planimétrique est ~3,1 % plus grande.",
        },
        {
            "element": "Facteur d'échelle surfacique (min/max des coins)",
            "methode": "pyproj.Proj.get_factors",
            "valeur": f"{min(facteurs.values()):.5f} – {max(facteurs.values()):.5f}",
            "unite": "sans unité",
            "note": "Variation spatiale faible mais non nulle sur l'emprise.",
        },
        {
            "element": "Surface des Nations (planimétrique)",
            "methode": "Aire dans EPSG:3979",
            "valeur": round(area_3979, 3),
            "unite": "km²",
            "note": "Valeur utilisée pour les comptages de pixels.",
        },
        {
            "element": "Surface des Nations (géodésique)",
            "methode": "pyproj.Geod sur la géométrie en EPSG:4326",
            "valeur": round(area_geo, 3),
            "unite": "km²",
            "note": "Surface vraie de référence.",
        },
        {
            "element": "Surface des Nations (UTM 19N)",
            "methode": "Aire dans EPSG:32619",
            "valeur": round(area_utm, 3),
            "unite": "km²",
            "note": "Contrôle indépendant, proche de la valeur géodésique.",
        },
        {
            "element": "Rectangle du DEM (planimétrique)",
            "methode": "Aire dans EPSG:3979",
            "valeur": round(area_boite_plan, 3),
            "unite": "km²",
            "note": "Inclut les pixels NoData.",
        },
        {
            "element": "Rectangle du DEM (géodésique)",
            "methode": "pyproj.Geod, contour densifié",
            "valeur": round(area_boite_geo, 3),
            "unite": "km²",
            "note": "Sert au calcul de la surface géodésique du pixel.",
        },
    ]
    return pd.DataFrame(lignes)


# ---------------------------------------------------------------------------
# 10. Hypothèses non vérifiées
# ---------------------------------------------------------------------------


def liste_hypotheses() -> pd.DataFrame:
    """Liste les hypothèses qui restent à vérifier avant le calcul final."""
    lignes = [
        (
            "H1",
            "Légende du Landcover absente des métadonnées du fichier : les "
            "classes sont interprétées d'après la légende NALCMS 2020 "
            "(1 = forêt de conifères, 5 = forêt feuillue, 6 = forêt mixte, "
            "8 = arbustaie, 10 = prairie, 14 = milieu humide, "
            "15 = terres cultivées, 16 = terre nue, 17 = bâti, 18 = eau).",
            "Élevé",
            "Légende tirée de la documentation NALCMS 2020 ; à recouper avec "
            "la page officielle de Ressources naturelles Canada.",
        ),
        (
            "H2",
            "La classe 18 est traitée comme de l'eau et exclue du masque.",
            "Moyen",
            "Conforme à la légende NALCMS 2020 (18 = eau) ; cohérent avec un H médian ≈ 0.",
        ),
        (
            "H3",
            "ndvi_b correspond au NDVI Landsat 2020.",
            "Moyen",
            "Cohérence constatée avec landsat_summer2020, sans date interne.",
        ),
        (
            "H4",
            "Aucun seuil NDVI n'est adopté : la sensibilité est documentée "
            "de 0,0 à 0,5 mais le choix reste à valider.",
            "Élevé",
            "Aucune source fournie ne justifie un seuil NDVI précis : "
            "le choix doit être argumenté avant d'être retenu.",
        ),
        (
            "H5",
            "Les dates d'acquisition du DEM/DSM/DTM sont inconnues.",
            "Élevé",
            "Aucune date dans les métadonnées ; synchronisme avec 2020 non prouvé.",
        ),
        (
            "H6",
            "La date du Landcover 2020 est supposée d'après le nom du fichier.",
            "Moyen",
            "Pas de date interne fiable.",
        ),
        (
            "H7",
            "Le datum vertical est inconnu ; H = DSM - DTM annule un biais "
            "constant mais pas une éventuelle différence de datum.",
            "Moyen",
            "Aucune information de datum vertical.",
        ),
        (
            "H8",
            "H > 2 m et H > 3 m sont des proxys de hauteur de végétation, "
            "non validés sur le terrain.",
            "Élevé",
            "Le DSM mesure une surface, pas un tronc ou un houppier réel.",
        ),
        (
            "H9",
            "La correction surfacique n'est pas tranchée : 4 m² nominal et "
            "3,878 m² géodésique sont présentés côte à côte.",
            "Élevé",
            "Choix méthodologique à trancher et à justifier dans le rapport.",
        ),
        (
            "H10",
            "Les empreintes de bâtiments sont exclues sans buffer ; des "
            "artefacts de bord (2-3 m) peuvent subsister.",
            "Moyen",
            "Seules les empreintes réelles sont exclues, sans zone tampon, "
            "pour ne pas retirer de végétation voisine.",
        ),
        (
            "H11",
            "Le Landcover 30 m et le NDVI 30 m sont rééchantillonnés à 2 m "
            "par plus proche voisin : l'incertitude de position reste de "
            "l'ordre de la maille source.",
            "Moyen",
            "Aucune moyenne de codes ; aucune interpolation inventée.",
        ),
        (
            "H12",
            "Aucune distinction arbre / arbuste / objet urbain n'est faite.",
            "Élevé",
            "Le masque est un candidat végétation, pas une classification.",
        ),
        (
            "H13",
            "Les hauteurs extrêmes (max ≈ 93,7 m) ne sont pas écrêtées.",
            "Moyen",
            "Un plafond devra être discuté avant le calcul final.",
        ),
        (
            "H14",
            "Le masque n'a pas été validé visuellement ni sur le terrain.",
            "Élevé",
            "Validation à prévoir avant toute publication.",
        ),
    ]
    return pd.DataFrame(
        lignes, columns=["id", "hypothese", "impact", "commentaire"]
    )