"""Phase 4 : calcul du volume de végétation et agrégation 50 x 50 m.

Utilisation (depuis la racine du projet, environnement virtuel activé) :
    python analyser_volume.py

Le script :

* relit les données préparées de la phase 3, sans jamais modifier data/ ;
* vérifie les NoData, les unités et la rasterisation des bâtiments ;
* compare le NDVI en plus proche voisin et en bilinéaire ;
* calcule le volume de canopée par pixel avec la surface géodésique ;
* agrège le volume dans une grille de 50 x 50 m en EPSG:3979 ;
* produit les scénarios de sensibilité, les contrôles, les cartes et le
  rapport méthodologique.

Toutes les sorties vont dans output/analyse/.
"""

import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio

from src.analyse import (
    agreger_grille,
    charger_batiments,
    charger_hauteur,
    charger_landcover,
    charger_ndvi_bilineaire,
    charger_ndvi_plus_proche,
    comparer_ndvi,
    comparer_scenarios,
    construire_geometries_grille,
    construire_rapport,
    indices_grille,
    rasteriser_batiments,
    sensibilite_ndvi_methodes,
    statistiques_generales,
    surface_geodesique_par_ligne,
    tableau_hauteurs_extremes,
    tracer_carte,
    verifications,
    zones_hauteur_extreme,
)
from src.config import (
    DOSSIER_ANALYSE,
    DOSSIER_DONNEES,
    DOSSIER_PREPARATION,
    NODATA_PREPARE,
    SEUIL_HAUTEUR_PRINCIPAL,
    TAILLE_CELLULE_M,
)
from src.inventaire import (
    construire_sources,
    lister_contenu_archives,
    lister_fichiers,
)
from src.preparation import ecrire_raster


def enregistrer(tableau, chemin) -> None:
    """Enregistre un tableau en CSV (UTF-8 avec BOM pour Excel)."""
    tableau.to_csv(chemin, index=False, encoding="utf-8-sig")
    print(f"Enregistré : {chemin.name}")


def ecrire_geopackage(gdf, chemin, couche: str) -> None:
    """Écrit un GeoPackage en remplaçant le fichier existant."""
    if chemin.exists():
        chemin.unlink()
    gdf.to_file(chemin, driver="GPKG", layer=couche)
    print(f"Enregistré : {chemin.name}")


def main() -> None:
    if not DOSSIER_PREPARATION.exists():
        raise SystemExit(
            f"Dossier de préparation introuvable : {DOSSIER_PREPARATION}. "
            "Exécutez d'abord preparer_donnees.py."
        )

    DOSSIER_ANALYSE.mkdir(parents=True, exist_ok=True)

    print("Inventaire des sources...")
    inventaire = lister_fichiers(DOSSIER_DONNEES)
    archives = lister_contenu_archives(DOSSIER_DONNEES)
    sources = construire_sources(inventaire, archives, DOSSIER_DONNEES)

    # --- Données préparées de la phase 3 ---
    print("Lecture de la hauteur H...")
    H, profil, _ = charger_hauteur(
        DOSSIER_PREPARATION / "hauteur_H_2m.tif"
    )
    valide = np.isfinite(H)
    print(f"  pixels valides : {int(valide.sum()):,}".replace(",", " "))

    print("Lecture du Landcover et du NDVI...")
    landcover = charger_landcover(
        DOSSIER_PREPARATION / "landcover_2020_2m.tif"
    )
    landcover_nodata = landcover == 255
    eau = landcover == 18

    ndvi_proche = charger_ndvi_plus_proche(
        DOSSIER_PREPARATION / "ndvi_b_2m.tif"
    )

    print("Reprojection du NDVI en bilinéaire...")
    ndvi_bilin = charger_ndvi_bilineaire(sources, profil)

    # --- Limite et bâtiments ---
    print("Lecture de la limite des Nations...")
    limite = gpd.read_file(
        DOSSIER_PREPARATION / "nations_limite_3979.gpkg"
    )

    print("Lecture et rasterisation des bâtiments...")
    batiments = charger_batiments(sources, limite)
    print(f"  {len(batiments):,} empreintes dans la zone".replace(",", " "))
    batiments_strict = rasteriser_batiments(batiments, profil, 0.0)
    batiments_tampon_1m = rasteriser_batiments(batiments, profil, 1.0)
    batiments_tampon_2m = rasteriser_batiments(batiments, profil, 2.0)

    with rasterio.open(
        DOSSIER_PREPARATION / "batiments_empreintes_2m.tif"
    ) as src:
        batiments_prepares = src.read(1).astype(bool)

    # --- Surfaces géodésiques ---
    print("Calcul de la surface géodésique des pixels...")
    surface_ligne, tableau_surfaces = surface_geodesique_par_ligne(
        profil, valide
    )
    enregistrer(tableau_surfaces, DOSSIER_ANALYSE / "surfaces_pixels.csv")

    # --- Masque principal ---
    print("Construction du masque principal (H > 3 m)...")
    base = valide & ~batiments_strict & ~eau & ~landcover_nodata
    masque = base & (H > SEUIL_HAUTEUR_PRINCIPAL)
    print(f"  pixels retenus : {int(masque.sum()):,}".replace(",", " "))

    # --- Comparaison NDVI ---
    print("Comparaison du NDVI (plus proche voisin / bilinéaire)...")
    tableau_ndvi = comparer_ndvi(ndvi_proche, ndvi_bilin, masque)
    enregistrer(tableau_ndvi, DOSSIER_ANALYSE / "comparaison_ndvi.csv")

    # --- Grille 50 x 50 m ---
    print("Calcul des indices de cellule 50 x 50 m...")
    index_cellule, nb_lignes, nb_colonnes = indices_grille(
        profil, TAILLE_CELLULE_M
    )
    print(f"  grille : {nb_colonnes} x {nb_lignes} cellules")

    print("Agrégation des volumes par cellule...")
    grille = agreger_grille(
        H,
        masque,
        valide,
        landcover_nodata,
        eau,
        batiments_strict,
        profil,
        surface_ligne,
        index_cellule,
        nb_lignes,
        nb_colonnes,
        TAILLE_CELLULE_M,
    )

    grille_gdf = construire_geometries_grille(grille, profil)
    ecrire_geopackage(
        grille_gdf,
        DOSSIER_ANALYSE / "grille_volume_50m.gpkg",
        "grille_volume_50m",
    )
    enregistrer(grille, DOSSIER_ANALYSE / "resultats_grille_50m.csv")

    volume_total = float(np.nansum(grille["volume_m3"].values))
    print(
        f"  volume total (géodésique) : {volume_total:,.0f} m³".replace(
            ",", " "
        )
    )

    # --- Statistiques et scénarios ---
    print("Calcul des statistiques générales...")
    statistiques = statistiques_generales(
        grille,
        H,
        masque,
        valide,
        landcover_nodata,
        eau,
        batiments_strict,
        profil,
    )
    enregistrer(
        statistiques, DOSSIER_ANALYSE / "statistiques_generales.csv"
    )

    print("Calcul des scénarios de sensibilité...")
    scenarios = comparer_scenarios(
        H,
        valide,
        landcover_nodata,
        eau,
        batiments_strict,
        batiments_tampon_1m,
        batiments_tampon_2m,
        ndvi_proche,
        ndvi_bilin,
        profil,
        surface_ligne,
        masque,
    )
    enregistrer(
        scenarios, DOSSIER_ANALYSE / "comparaison_scenarios.csv"
    )

    print("Comparaison des méthodes NDVI pour les seuils...")
    ndvi_methodes = sensibilite_ndvi_methodes(
        H, masque, ndvi_proche, ndvi_bilin, profil, surface_ligne
    )
    enregistrer(
        ndvi_methodes,
        DOSSIER_ANALYSE / "sensibilite_ndvi_methodes.csv",
    )

    # --- Hauteurs extrêmes ---
    print("Examen des hauteurs extrêmes...")
    extremes = tableau_hauteurs_extremes(
        H, valide, masque, profil, surface_ligne, volume_total
    )
    enregistrer(extremes, DOSSIER_ANALYSE / "hauteurs_extremes.csv")

    zones = zones_hauteur_extreme(
        H, masque, landcover, ndvi_bilin, batiments_strict, profil, 30.0
    )
    if len(zones):
        ecrire_geopackage(
            zones,
            DOSSIER_ANALYSE / "zones_hauteur_sup30.gpkg",
            "zones_hauteur_sup30",
        )
    else:
        print("Aucune zone > 30 m : pas de GeoPackage de zones.")

    # --- Rasters de sortie ---
    print("Écriture des rasters de sortie...")

    surface_2d = np.broadcast_to(surface_ligne[:, None], H.shape)

    hauteur_sortie = np.full(H.shape, NODATA_PREPARE, dtype="float32")
    hauteur_sortie[masque] = H[masque]

    volume_sortie = np.full(H.shape, NODATA_PREPARE, dtype="float32")
    volume_sortie[masque] = (
        H[masque].astype("float64") * surface_2d[masque]
    ).astype("float32")

    masque_sortie = np.full(H.shape, 255, dtype="uint8")
    masque_sortie[valide] = 0
    masque_sortie[masque] = 1

    ndvi_sortie = np.where(
        np.isfinite(ndvi_bilin), ndvi_bilin, NODATA_PREPARE
    ).astype("float32")

    ecrire_raster(
        DOSSIER_ANALYSE / "hauteur_vegetale_retention_m.tif",
        hauteur_sortie,
        profil,
        "float32",
        NODATA_PREPARE,
    )
    ecrire_raster(
        DOSSIER_ANALYSE / "volume_vegetal_par_pixel_m3.tif",
        volume_sortie,
        profil,
        "float32",
        NODATA_PREPARE,
    )
    ecrire_raster(
        DOSSIER_ANALYSE / "masque_vegetation_principal.tif",
        masque_sortie,
        profil,
        "uint8",
        255,
    )
    ecrire_raster(
        DOSSIER_ANALYSE / "ndvi_b_2m_bilin.tif",
        ndvi_sortie,
        profil,
        "float32",
        NODATA_PREPARE,
    )
    ecrire_raster(
        DOSSIER_ANALYSE / "batiments_empreintes_tampon_1m.tif",
        batiments_tampon_1m.astype("uint8"),
        profil,
        "uint8",
        None,
    )
    ecrire_raster(
        DOSSIER_ANALYSE / "batiments_empreintes_tampon_2m.tif",
        batiments_tampon_2m.astype("uint8"),
        profil,
        "uint8",
        None,
    )
    for nom in (
        "hauteur_vegetale_retention_m.tif",
        "volume_vegetal_par_pixel_m3.tif",
        "masque_vegetation_principal.tif",
        "ndvi_b_2m_bilin.tif",
        "batiments_empreintes_tampon_1m.tif",
        "batiments_empreintes_tampon_2m.tif",
    ):
        print(f"Enregistré : {nom}")

    # --- Contrôles ---
    print("Contrôles de cohérence...")
    controles = verifications(
        H,
        masque,
        valide,
        landcover_nodata,
        eau,
        batiments_strict,
        batiments_prepares,
        ndvi_bilin,
        grille,
        profil,
        surface_ligne,
        volume_total,
        tableau_ndvi,
    )
    enregistrer(controles, DOSSIER_ANALYSE / "verifications.csv")

    # --- Cartes ---
    print("Carte du volume par cellule...")
    tracer_carte(
        grille,
        profil,
        limite,
        DOSSIER_ANALYSE / "carte_volume_50m.png",
        "volume_m3",
        "Volume de végétation estimé par cellule de 50 × 50 m",
        "Scénario principal : H > 3 m, bâtiments et eau exclus, surface géodésique",
        "Volume estimé (m³ par cellule de 50 × 50 m)",
    )
    print("Enregistré : carte_volume_50m.png")

    print("Carte de la densité de volume...")
    tracer_carte(
        grille,
        profil,
        limite,
        DOSSIER_ANALYSE / "carte_volume_par_ha.png",
        "volume_m3_par_ha",
        "Densité de volume de végétation par hectare",
        "Scénario principal : H > 3 m, surface valide de chaque cellule",
        "Volume estimé (m³/ha de surface valide)",
    )
    print("Enregistré : carte_volume_par_ha.png")

    # --- Rapport ---
    chemins = {
        "rapport_phase4.md": "rapport méthodologique (ce document)",
        "statistiques_generales.csv": "statistiques du scénario principal",
        "comparaison_scenarios.csv": "scénarios de sensibilité",
        "sensibilite_ndvi_methodes.csv": "effet de la méthode NDVI sur les seuils",
        "comparaison_ndvi.csv": "comparaison plus proche voisin / bilinéaire",
        "surfaces_pixels.csv": "surfaces nominales et géodésiques",
        "hauteurs_extremes.csv": "fréquence et contribution des hauteurs extrêmes",
        "verifications.csv": "contrôles de cohérence",
        "resultats_grille_50m.csv": "tableau complet de la grille 50 m",
        "grille_volume_50m.gpkg": "grille 50 m avec volume et statut",
        "zones_hauteur_sup30.gpkg": "zones de hauteur > 30 m",
        "hauteur_vegetale_retention_m.tif": "hauteur de la végétation retenue",
        "volume_vegetal_par_pixel_m3.tif": "volume par pixel",
        "masque_vegetation_principal.tif": "masque 1/0/255 du scénario principal",
        "ndvi_b_2m_bilin.tif": "NDVI bilinéaire sur la grille du DEM",
        "batiments_empreintes_tampon_1m.tif": "empreintes avec tampon de 1 m",
        "batiments_empreintes_tampon_2m.tif": "empreintes avec tampon de 2 m",
        "carte_volume_50m.png": "carte du volume par cellule",
        "carte_volume_par_ha.png": "carte de la densité de volume",
    }
    rapport = construire_rapport(
        statistiques,
        scenarios,
        extremes,
        controles,
        tableau_ndvi,
        ndvi_methodes,
        tableau_surfaces,
        zones,
        chemins,
    )
    chemin_rapport = DOSSIER_ANALYSE / "rapport_phase4.md"
    chemin_rapport.write_text(rapport, encoding="utf-8")
    print(f"Enregistré : {chemin_rapport.name}")

    # --- Résumé écran ---
    print()
    print("=== RÉSUMÉ PHASE 4 ===")
    print(
        statistiques[
            ["indicateur", "valeur", "unite"]
        ].to_string(index=False)
    )
    print()
    print("Scénarios de sensibilité :")
    print(
        scenarios[
            [
                "scenario",
                "px_vegetation",
                "surface_vegetation_km2_utilisee",
                "volume_m3_utilise",
                "delta_volume_pct_vs_principal",
            ]
        ].to_string(index=False)
    )
    print()
    print("Contrôles :")
    print(controles[["controle", "statut"]].to_string(index=False))
    print()
    print("Rapport complet :", chemin_rapport)


if __name__ == "__main__":
    main()
