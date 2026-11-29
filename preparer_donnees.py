"""Phase 3 : préparation et validation méthodologique (sans calcul de volume).

Utilisation (depuis la racine du projet, environnement virtuel activé) :
    python preparer_donnees.py

Ce script ne calcule AUCUN volume final. Il produit :

* un rapport de validation de la limite des Nations (par attributs) ;
* un rapport d'alignement des versions de bâtiments sur le DEM ;
* un rapport comparatif des seuils H > 2 m et H > 3 m ;
* des masques de végétation préparatoires (bâtiments et eau exclus) ;
* un rapport sur les surfaces et la distorsion du SCR ;
* la liste des hypothèses non vérifiées.

Toutes les sorties vont dans output/preparation/. Les originaux de data/
ne sont jamais modifiés.
"""

import numpy as np
import pandas as pd

from src.config import (
    DOSSIER_DONNEES,
    DOSSIER_PREPARATION,
    NODATA_PREPARE,
)
from src.inventaire import (
    construire_sources,
    lister_contenu_archives,
    lister_fichiers,
)
from src.preparation import (
    alignement_batiments,
    charger_adresses,
    charger_dem,
    charger_landcover,
    charger_ndvi,
    comparer_seuils,
    construire_masque,
    ecrire_raster,
    liste_hypotheses,
    rapport_decalage_rasters,
    rapport_surfaces,
    rasteriser_empreintes,
    sensibilite_ndvi,
    statistiques_bande_delta,
    statistiques_classes,
    valider_limite_par_attributs,
)


def enregistrer(tableau, chemin) -> None:
    """Enregistre un tableau en CSV (UTF-8 avec BOM pour Excel)."""
    tableau.to_csv(chemin, index=False, encoding="utf-8-sig")
    print(f"Enregistré : {chemin.name}")


def construire_rapport_markdown(
    validation,
    alignement,
    decalage,
    seuils,
    delta,
    surfaces,
    classes,
    ndvi,
    hypotheses,
) -> str:
    """Assemble un rapport lisible qui renvoie vers les CSV détaillés."""
    lignes = []
    a = lignes.append

    a("# Phase 3 — Préparation et validation méthodologique")
    a("")
    a("Ce rapport ne contient **aucun volume final**. Il documente les données")
    a("préparées, les contrôles d'alignement et les hypothèses restantes.")
    a("")

    a("## 1. Validation de la limite des Nations")
    a("")
    for r in validation.itertuples():
        a(f"- **{r.controle}** : {r.valeur} — *{r.statut}*")
        if r.detail:
            a(f"  - {r.detail}")
    a("")

    a("## 2. Alignement des bâtiments sur le DEM")
    a("")
    a("| Version | SCR | Entités | Dans la zone | H médian (m) | Distance adresse médiane (m) | < 10 m | Verdict |")
    a("|---|---|---:|---:|---:|---:|---:|---|")
    for r in alignement.itertuples():
        a(
            f"| {r.version} | {getattr(r, 'scr', '')} | "
            f"{getattr(r, 'nb_entites', '')} | {getattr(r, 'nb_dans_zone', '')} | "
            f"{getattr(r, 'H_med', '')} | {getattr(r, 'dist_adresse_med_m', '')} | "
            f"{getattr(r, 'pct_dist_lt_10m', '')} | {r.verdict} |"
        )
    a("")

    a("## 2 bis. Décalage des rasters Landcover et NDVI")
    a("")
    a("| Couche | SCR source | Même SCR que le DEM | Résolution (m) | Décalage X (m) | Décalage Y (m) | Méthode |")
    a("|---|---|---|---:|---:|---:|---|")
    for r in decalage.itertuples():
        dx = "" if pd.isna(r.decalage_x_m) else f"{r.decalage_x_m:+.1f}"
        dy = "" if pd.isna(r.decalage_y_m) else f"{r.decalage_y_m:+.1f}"
        a(
            f"| {r.couche} | {r.scr_source} | {r.meme_scr} | "
            f"{r.resolution_source_m} | {dx} | {dy} | {r.methode} |"
        )
    a("")
    a(
        "Le Landcover 2020 (même SCR que le DEM) est décalé de 12 m vers "
        "l'ouest et de 2 m vers le nord. Il est rééchantillonné à 2 m par "
        "plus proche voisin : aucune moyenne de codes de classe n'est faite. "
        "L'incertitude de position reste de l'ordre de la demi-maille source "
        "(15 m pour 30 m)."
    )
    a("")
    a(
        "Le NDVI est en UTM 19N : son décalage d'origine XY n'est pas "
        "comparable à celui du DEM. Il est simplement reprojeté sur la "
        "grille du DEM par plus proche voisin."
    )
    a("")

    a("## 3. Comparaison des seuils de hauteur")
    a("")
    a("| Seuil | Pixels finaux | Surface planimétrique (km²) | Surface géodésique (km²) | H médian (m) | H p90 (m) | NDVI médian |")
    a("|---|---:|---:|---:|---:|---:|---:|")
    for r in seuils.itertuples():
        a(
            f"| H > {r.seuil_m:.0f} m | {r.px_final:,} | "
            f"{r.surface_finale_km2_plan:.2f} | {r.surface_finale_km2_geod:.2f} | "
            f"{r.H_med:.2f} | {r.H_p90:.2f} | {r.NDVI_med:.3f} |"
        )
    a("")
    a(
        "Bande retirée entre 2 et 3 m : "
        f"**{delta['surface_km2_plan']:.2f} km²**, "
        f"{delta['px']:,} pixels, H médian {delta['H_med']:.2f} m, "
        f"NDVI médian {delta['NDVI_med']:.3f}."
    )
    a("")
    a("**Recommandation provisoire : H > 3 m.**")
    a("")
    a(
        "Environ 70 % de la bande 2–3 m se trouve dans la classe 17 "
        "(zone bâtie) avec un NDVI plus faible : il s'agit probablement "
        "d'objets bas, d'arbustes ou d'artefacts de bord de bâtiment. "
        "Le seuil 3 m réduit ces faux positifs. Le seuil 2 m reste la borne "
        "inclusive (arbustes) et doit être conservé en analyse de sensibilité. "
        "Ce choix reste une recommandation, pas une vérité terrain."
    )
    a("")

    a("## 4. Surfaces et distorsion du SCR")
    a("")
    for r in surfaces.itertuples():
        a(f"- **{r.element}** : {r.valeur} {r.unite} — {r.note}")
    a("")
    a(
        "Le pixel nominal de 4 m² surestime la surface réelle d'environ 3,1 %. "
        "La valeur géodésique (≈ 3,878 m²) est fournie à titre de comparaison ; "
        "**aucun facteur n'est imposé** dans cette phase."
    )
    a("")

    a("## 5. Landcover et NDVI")
    a("")
    a(
        f"{len(classes)} classes de Landcover sont présentes. La légende "
        "officielle est absente : les classes ne sont pas interprétées comme "
        "une vérité. Le détail (surfaces, hauteurs, NDVI) est dans "
        "`classes_landcover.csv`."
    )
    a("")
    a(
        "Aucun seuil NDVI n'est adopté. Le tableau `sensibilite_ndvi.csv` "
        "montre l'effet de seuils de 0,0 à 0,5, à titre de documentation."
    )
    a("")

    a("## 6. Hypothèses non vérifiées")
    a("")
    for r in hypotheses.itertuples():
        a(f"- **{r.id}** ({r.impact}) : {r.hypothese}")
    a("")

    a("## 7. Fichiers produits")
    a("")
    a("Rapports CSV : `validation_limite.csv`, `alignement_batiments.csv`, "
      "`decalage_rasters.csv`, `comparaison_seuils.csv`, `bande_2_3m.csv`, "
      "`classes_landcover.csv`, `sensibilite_ndvi.csv`, "
      "`surfaces_distorsion.csv`, `hypotheses_non_verifiees.csv`.")
    a("")
    a("Données préparées : `nations_limite_3979.gpkg`, `hauteur_H_2m.tif`, "
      "`landcover_2020_2m.tif`, `ndvi_b_2m.tif`, "
      "`batiments_empreintes_2m.tif`, `masque_vegetation_H2.tif`, "
      "`masque_vegetation_H3.tif`.")
    a("")
    a("---")
    a("")
    a("**Aucun volume n'a été calculé.** Validation de l'utilisateur requise "
      "avant le calcul final.")
    return "\n".join(lignes)


def main() -> None:
    if not DOSSIER_DONNEES.exists():
        raise SystemExit(f"Dossier de données introuvable : {DOSSIER_DONNEES}")

    DOSSIER_PREPARATION.mkdir(parents=True, exist_ok=True)

    print("Inventaire des sources...")
    inventaire = lister_fichiers(DOSSIER_DONNEES)
    archives = lister_contenu_archives(DOSSIER_DONNEES)
    sources = construire_sources(inventaire, archives, DOSSIER_DONNEES)

    # --- DEM et hauteur H ---
    print("Lecture du MNS/MNT et calcul de H = DSM - DTM...")
    H, profil, surface_dem_km2, chemins_dem = charger_dem(sources)
    print(f"  grille : {profil['width']} x {profil['height']} px")
    print(f"  surface valide : {surface_dem_km2:.3f} km²")

    # --- Limite validée par attributs ---
    print("Validation de la limite des Nations par attributs...")
    limite, validation = valider_limite_par_attributs(sources, surface_dem_km2)
    enregistrer(validation, DOSSIER_PREPARATION / "validation_limite.csv")
    limite.to_file(
        DOSSIER_PREPARATION / "nations_limite_3979.gpkg", driver="GPKG"
    )
    print("  limite enregistrée : nations_limite_3979.gpkg")

    # --- Alignement des bâtiments ---
    print("Chargement des adresses et contrôle d'alignement des bâtiments...")
    adresses = charger_adresses(sources, limite)
    print(f"  {len(adresses)} adresses dans la zone d'étude")
    alignement = alignement_batiments(sources, H, profil, limite, adresses)
    enregistrer(alignement, DOSSIER_PREPARATION / "alignement_batiments.csv")

    print("Calcul du décalage des rasters Landcover/NDVI par rapport au DEM...")
    decalage = rapport_decalage_rasters(sources, profil)
    enregistrer(decalage, DOSSIER_PREPARATION / "decalage_rasters.csv")

    # Choix de la version de bâtiments la mieux alignée
    recommandes = alignement[alignement["verdict"] == "aligné (recommandé)"]
    if recommandes.empty:
        raise SystemExit(
            "Aucune version de bâtiments n'est jugée alignée : arrêt avant de "
            "construire le masque."
        )
    version_batiments = recommandes.iloc[0]["version"]
    print(f"  version retenue pour le masque : {version_batiments}")

    import geopandas as gpd

    from src.preparation import chemin_par_motif

    motif_batiments = "^" + version_batiments.replace(".", r"\.") + "$"
    gdf_batiments = gpd.read_file(
        chemin_par_motif(sources, motif_batiments)
    )

    # --- Rasters alignés ---
    print("Rééchantillonnage du Landcover (30 m -> 2 m, plus proche voisin)...")
    landcover = charger_landcover(sources, profil)
    print("Rééchantillonnage du NDVI (30 m -> 2 m, plus proche voisin)...")
    ndvi = charger_ndvi(sources, profil)

    print("Rasterisation des empreintes de bâtiments...")
    batiments = rasteriser_empreintes(gdf_batiments, profil, limite)

    # Hypothèse documentée : classe 18 = eau (légende officielle absente).
    eau = landcover == 18

    # --- Surfaces ---
    print("Calcul des surfaces et de la distorsion...")
    surfaces = rapport_surfaces(limite, profil)
    enregistrer(surfaces, DOSSIER_PREPARATION / "surfaces_distorsion.csv")
    pixel_geo = float(
        surfaces.loc[
            surfaces["element"] == "Surface du pixel (géodésique)", "valeur"
        ].iloc[0]
    )

    # --- Masques préparatoires ---
    print("Construction des masques de végétation (H > 2 m et H > 3 m)...")
    masque_H2 = construire_masque(H, batiments, eau, 2.0)
    masque_H3 = construire_masque(H, batiments, eau, 3.0)

    # --- Comparaison des seuils ---
    seuils = comparer_seuils(H, ndvi, batiments, eau, pixel_geo)
    enregistrer(seuils, DOSSIER_PREPARATION / "comparaison_seuils.csv")

    delta = statistiques_bande_delta(H, ndvi, batiments, eau)
    enregistrer(
        pd.DataFrame([delta]), DOSSIER_PREPARATION / "bande_2_3m.csv"
    )

    # --- Classes et NDVI ---
    print("Statistiques par classe de Landcover...")
    classes = statistiques_classes(landcover, H, ndvi, batiments, eau)
    enregistrer(classes, DOSSIER_PREPARATION / "classes_landcover.csv")

    print("Sensibilité au NDVI (aucun seuil adopté)...")
    ndvi_table = sensibilite_ndvi(masque_H2, ndvi)
    enregistrer(ndvi_table, DOSSIER_PREPARATION / "sensibilite_ndvi.csv")

    # --- Hypothèses ---
    hypotheses = liste_hypotheses()
    enregistrer(
        hypotheses, DOSSIER_PREPARATION / "hypotheses_non_verifiees.csv"
    )

    # --- Rasters préparés ---
    print("Écriture des rasters préparés...")
    H_sortie = np.where(np.isfinite(H), H, NODATA_PREPARE).astype("float32")
    ecrire_raster(
        DOSSIER_PREPARATION / "hauteur_H_2m.tif",
        H_sortie,
        profil,
        "float32",
        NODATA_PREPARE,
    )
    ecrire_raster(
        DOSSIER_PREPARATION / "landcover_2020_2m.tif",
        landcover,
        profil,
        "uint8",
        0,
    )
    ndvi_sortie = np.where(np.isfinite(ndvi), ndvi, NODATA_PREPARE).astype(
        "float32"
    )
    ecrire_raster(
        DOSSIER_PREPARATION / "ndvi_b_2m.tif",
        ndvi_sortie,
        profil,
        "float32",
        NODATA_PREPARE,
    )
    ecrire_raster(
        DOSSIER_PREPARATION / "batiments_empreintes_2m.tif",
        batiments.astype("uint8"),
        profil,
        "uint8",
        None,  # 0 = pas un bâtiment : ce n'est pas du NoData
    )
    ecrire_raster(
        DOSSIER_PREPARATION / "masque_vegetation_H2.tif",
        masque_H2,
        profil,
        "uint8",
        255,
    )
    ecrire_raster(
        DOSSIER_PREPARATION / "masque_vegetation_H3.tif",
        masque_H3,
        profil,
        "uint8",
        255,
    )

    # --- Rapport lisible ---
    rapport = construire_rapport_markdown(
        validation,
        alignement,
        decalage,
        seuils,
        delta,
        surfaces,
        classes,
        ndvi_table,
        hypotheses,
    )
    chemin_rapport = DOSSIER_PREPARATION / "rapport_phase3.md"
    chemin_rapport.write_text(rapport, encoding="utf-8")
    print(f"Enregistré : {chemin_rapport.name}")

    # --- Résumé écran ---
    print()
    print("=== RÉSUMÉ PHASE 3 (aucun volume calculé) ===")
    print(surfaces[["element", "valeur", "unite"]].to_string(index=False))
    print()
    print(seuils.to_string(index=False))
    print()
    print("Bande 2-3 m :", delta)
    print()
    print("Rapport complet :", chemin_rapport)


if __name__ == "__main__":
    main()
