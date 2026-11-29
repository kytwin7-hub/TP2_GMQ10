"""Contrôle qualité : applique des règles aux résultats de l'audit.

Entrée : les tableaux d'audit des archives, des rasters, des vecteurs et des
tables, ainsi que la limite de la zone d'étude.
Sortie : un tableau des problèmes détectés (fichier, source, règle, gravité,
détail), prêt à être copié dans le rapport.

Les comparaisons spatiales sont faites dans un SCR commun (EPSG:3979) pour
éviter de comparer des mètres UTM avec des mètres Web Mercator.
"""

import re

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from pyproj import Transformer

from src.config import (
    CRS_REFERENCE,
    TAILLE_MAX_COMPARAISON,
    TOLERANCE_ETENDUE_M,
)
from src.etude import facteur_echelle_surface, surface_km2

# Motif des familles de fichiers : ndvi_a.tif, roads_b.gpkg, buildings_c.gpkg...
FAMILLE = re.compile(r"^(ndvi|roads|buildings)_[a-z]\.(tif|gpkg)$", re.IGNORECASE)

# Coordonnées des emprises une fois reprojetées dans CRS_REFERENCE.
COORDONNEES_3979 = ["gauche_3979", "bas_3979", "droite_3979", "haut_3979"]

# Jeux de données indispensables à l'analyse de la zone d'étude.
# Ces motifs correspondent au jeu de données fourni pour le projet.
JEUX_CLES = {
    "MNS (DSM) du secteur 4": r"arrondissement_4_dsm\.tif$",
    "MNT (DTM) du secteur 4": r"arrondissement_4_dtm\.tif$",
    "Occupation du sol 2020 du secteur 4": r"arrondissement_4_landcover_2020\.tif$",
    "NDVI 2020 (ndvi_b)": r"ndvi_b\.tif$",
}

ORDRE_GRAVITE = {"bloquant": 0, "à corriger": 1, "à noter": 2}

# Colonnes utilisées par les règles. Elles sont ajoutées si un audit est vide
# ou si un fichier a échoué avant de produire toutes ses métadonnées.
COLONNES_ARCHIVES = ["archive", "chemin_interne", "nom", "type", "erreur"]
COLONNES_RASTERS = [
    "origine",
    "archive",
    "fichier",
    "chemin_relatif",
    "erreur",
    "scr_epsg",
    "scr_nom",
    "nodata_declare",
    "min",
    "max",
    "date_metadonnee",
    "colonnes",
    "lignes",
    "bandes",
    "gauche",
    "bas",
    "droite",
    "haut",
    "pct_sans_valeur",
]
COLONNES_VECTEURS = [
    "origine",
    "archive",
    "fichier",
    "chemin_relatif",
    "couche",
    "erreur",
    "scr_epsg",
    "scr_nom",
    "nb_entites",
    "nb_geometries_vides",
    "nb_geometries_invalides",
    "nb_doublons_geometrie",
    "gauche",
    "bas",
    "droite",
    "haut",
    "champs_vides",
]
COLONNES_TABLES = [
    "origine",
    "archive",
    "fichier",
    "chemin_relatif",
    "erreur",
    "nb_lignes",
    "doublons_lignes",
    "colonnes_coordonnees",
    "crs_probable",
    "x_min",
    "x_max",
    "y_min",
    "y_max",
    "nb_points_dans_etude",
    "champs_vides",
]


def _probleme(fichier, source, regle, gravite, detail):
    """Construit une ligne du tableau des problèmes."""
    return {
        "fichier": "" if pd.isna(fichier) else str(fichier),
        "source": "" if pd.isna(source) else str(source),
        "regle": regle,
        "gravite": gravite,
        "detail": detail,
    }


def _preparer_audit(tableau: pd.DataFrame, colonnes: list) -> pd.DataFrame:
    """Ajoute les colonnes absentes pour que les règles puissent s'appliquer."""
    tableau = tableau.copy()
    for colonne in colonnes:
        if colonne not in tableau.columns:
            tableau[colonne] = pd.NA
    return tableau


def _nom_famille(nom) -> str | None:
    """Retourne ndvi, roads ou buildings si le nom correspond à une famille."""
    if not isinstance(nom, str):
        return None
    correspondance = FAMILLE.match(nom)
    return correspondance.group(1).lower() if correspondance else None


def _etendue_en_3979(ligne) -> tuple | None:
    """Reprojette l'emprise d'une ligne d'audit dans CRS_REFERENCE.

    Retourne (gauche, bas, droite, haut) ou None si l'emprise ou le SCR
    n'est pas disponible.
    """
    if pd.isna(ligne.get("scr_epsg")) or pd.isna(ligne.get("gauche")):
        return None
    try:
        transformateur = Transformer.from_crs(
            int(ligne["scr_epsg"]), CRS_REFERENCE, always_xy=True
        )
        emprise = transformateur.transform_bounds(
            float(ligne["gauche"]),
            float(ligne["bas"]),
            float(ligne["droite"]),
            float(ligne["haut"]),
            densify_pts=21,
        )
    except Exception:
        return None

    if not all(np.isfinite(valeur) for valeur in emprise):
        return None
    return emprise


def _regrouper_par_etendue(lignes: list) -> list:
    """Regroupe les fichiers dont les emprises sont (presque) identiques."""
    groupes = []
    for ligne in lignes:
        for groupe in groupes:
            reference = groupe[0]
            if all(
                abs(ligne[coordonnee] - reference[coordonnee])
                <= TOLERANCE_ETENDUE_M
                for coordonnee in COORDONNEES_3979
            ):
                groupe.append(ligne)
                break
        else:
            groupes.append([ligne])
    return groupes


def controler_archives(audit_archives: pd.DataFrame) -> list:
    """Vérifie que les archives ZIP ont pu être lues."""
    problemes = []
    for _, ligne in audit_archives.iterrows():
        if pd.notna(ligne.get("erreur")) and str(ligne.get("erreur", "")).strip():
            problemes.append(
                _probleme(
                    ligne.get("nom", ligne.get("archive")),
                    ligne.get("archive"),
                    "Archive illisible",
                    "bloquant",
                    str(ligne["erreur"]),
                )
            )
    return problemes


def controler_rasters(audit: pd.DataFrame) -> list:
    """Règles propres à chaque raster."""
    problemes = []
    for _, ligne in audit.iterrows():
        fichier = ligne["fichier"]
        source = ligne["chemin_relatif"]

        if pd.notna(ligne["erreur"]):
            problemes.append(
                _probleme(fichier, source, "Fichier illisible", "bloquant", ligne["erreur"])
            )
            continue

        if pd.notna(ligne["scr_nom"]) and ligne["scr_nom"] == "absent":
            problemes.append(
                _probleme(fichier, source, "SCR absent", "bloquant", "Aucun système de coordonnées")
            )

        # Raster vide ou presque vide
        if pd.notna(ligne["pct_sans_valeur"]):
            sans_valeur = float(ligne["pct_sans_valeur"])
            if sans_valeur >= 100:
                problemes.append(
                    _probleme(fichier, source, "Raster entièrement vide", "bloquant", "Aucun pixel valide")
                )
            elif sans_valeur > 90:
                problemes.append(
                    _probleme(
                        fichier,
                        source,
                        "Plus de 90 % de pixels sans valeur",
                        "à noter",
                        f"{sans_valeur:.1f} % de pixels vides",
                    )
                )

        # NoData non déclaré : dangereux si des valeurs sentinelles existent
        if pd.notna(ligne["nodata_declare"]) and not bool(ligne["nodata_declare"]):
            if pd.notna(ligne["pct_sans_valeur"]) and float(ligne["pct_sans_valeur"]) > 0:
                gravite = "à corriger"
                detail = (
                    "NoData non déclaré alors que "
                    f"{float(ligne['pct_sans_valeur']):.1f} % des pixels sont vides "
                    "(NaN ou valeur sentinelle)"
                )
            else:
                gravite = "à noter"
                detail = "Aucun NoData déclaré (à vérifier si des valeurs sentinelles existent)"
            problemes.append(
                _probleme(fichier, source, "NoData non déclaré", gravite, detail)
            )

        # NDVI : valeurs possibles entre -1 et 1
        if str(fichier).lower().startswith("ndvi"):
            if (
                pd.notna(ligne["min"])
                and pd.notna(ligne["max"])
                and (ligne["min"] < -1 or ligne["max"] > 1)
            ):
                problemes.append(
                    _probleme(
                        fichier,
                        source,
                        "Valeurs hors de [-1, 1]",
                        "bloquant",
                        f"min = {ligne['min']:.4f}, max = {ligne['max']:.4f}",
                    )
                )

        # Les statistiques ne portent que sur la bande 1
        if pd.notna(ligne["bandes"]) and int(ligne["bandes"]) > 1:
            problemes.append(
                _probleme(
                    fichier,
                    source,
                    "Statistiques limitées à la bande 1",
                    "à noter",
                    f"{int(ligne['bandes'])} bandes : les min/max/moyenne décrivent seulement la bande 1",
                )
            )
    return problemes


def controler_vecteurs(audit: pd.DataFrame) -> list:
    """Règles propres à chaque couche vectorielle."""
    problemes = []
    for _, ligne in audit.iterrows():
        fichier = ligne["fichier"]
        source = ligne["chemin_relatif"]

        if pd.notna(ligne["erreur"]):
            problemes.append(
                _probleme(fichier, source, "Fichier illisible", "bloquant", ligne["erreur"])
            )
            continue

        if pd.isna(ligne["nb_entites"]):
            continue

        total = int(ligne["nb_entites"])
        if total == 0:
            problemes.append(
                _probleme(fichier, source, "Couche vide", "bloquant", "0 entité")
            )
            continue

        vides = 0 if pd.isna(ligne["nb_geometries_vides"]) else int(ligne["nb_geometries_vides"])
        if vides > 0:
            gravite = "bloquant" if vides == total else "à corriger"
            problemes.append(
                _probleme(
                    fichier,
                    source,
                    "Géométries vides ou nulles",
                    gravite,
                    f"{vides} sur {total} entités",
                )
            )

        invalides = (
            0
            if pd.isna(ligne["nb_geometries_invalides"])
            else int(ligne["nb_geometries_invalides"])
        )
        if invalides > 0:
            problemes.append(
                _probleme(
                    fichier,
                    source,
                    "Géométries invalides",
                    "à corriger",
                    f"{invalides} géométrie(s) invalide(s) sur {total}",
                )
            )

        doublons = (
            0
            if pd.isna(ligne["nb_doublons_geometrie"])
            else int(ligne["nb_doublons_geometrie"])
        )
        if doublons > 0:
            problemes.append(
                _probleme(
                    fichier,
                    source,
                    "Géométries en double",
                    "à corriger",
                    f"{doublons} géométrie(s) identique(s) en double",
                )
            )

        if pd.notna(ligne["scr_nom"]) and ligne["scr_nom"] == "absent":
            problemes.append(
                _probleme(fichier, source, "SCR absent", "bloquant", "Aucun système de coordonnées")
            )
        elif pd.notna(ligne["scr_epsg"]) and int(ligne["scr_epsg"]) == 3857:
            problemes.append(
                _probleme(
                    fichier,
                    source,
                    "CRS non adapté aux mesures",
                    "à noter",
                    "EPSG:3857 (Web Mercator) : reprojeter avant de mesurer des surfaces ou des distances",
                )
            )

        if pd.notna(ligne["champs_vides"]) and str(ligne["champs_vides"]).strip():
            problemes.append(
                _probleme(
                    fichier,
                    source,
                    "Valeurs manquantes dans les attributs",
                    "à noter",
                    str(ligne["champs_vides"]),
                )
            )
    return problemes


def controler_tables(audit: pd.DataFrame) -> list:
    """Règles propres aux tables CSV."""
    problemes = []
    for _, ligne in audit.iterrows():
        fichier = ligne["fichier"]
        source = ligne["chemin_relatif"]

        if pd.notna(ligne["erreur"]):
            problemes.append(
                _probleme(fichier, source, "Fichier illisible", "bloquant", ligne["erreur"])
            )
            continue

        if pd.notna(ligne["doublons_lignes"]) and int(ligne["doublons_lignes"]) > 0:
            problemes.append(
                _probleme(
                    fichier,
                    source,
                    "Lignes en double",
                    "à corriger",
                    f"{int(ligne['doublons_lignes'])} ligne(s) identique(s)",
                )
            )

        if pd.notna(ligne["colonnes_coordonnees"]) and pd.notna(ligne["crs_probable"]):
            if ligne["crs_probable"] == "inconnu":
                problemes.append(
                    _probleme(
                        fichier,
                        source,
                        "SCR non déterminable",
                        "à corriger",
                        "Les colonnes de coordonnées existent mais les plages ne correspondent à aucun SCR connu",
                    )
                )
            else:
                problemes.append(
                    _probleme(
                        fichier,
                        source,
                        "SCR non déclaré dans le CSV",
                        "à noter",
                        f"CRS probable déduit des coordonnées : {ligne['crs_probable']} (à confirmer par la source)",
                    )
                )

        if pd.notna(ligne["nb_points_dans_etude"]):
            if int(ligne["nb_points_dans_etude"]) == 0:
                problemes.append(
                    _probleme(
                        fichier,
                        source,
                        "Aucun point dans la zone d'étude",
                        "à corriger",
                        "Aucune coordonnée ne tombe dans la limite des Nations",
                    )
                )

        if pd.notna(ligne["champs_vides"]) and str(ligne["champs_vides"]).strip():
            problemes.append(
                _probleme(
                    fichier,
                    source,
                    "Valeurs manquantes dans la table",
                    "à noter",
                    str(ligne["champs_vides"]),
                )
            )
    return problemes


def _tableau_emprises(
    audit_rasters: pd.DataFrame, audit_vecteurs: pd.DataFrame
) -> pd.DataFrame:
    """Réunit les emprises des rasters et des vecteurs pour les comparer."""
    colonnes = [
        "fichier",
        "chemin_relatif",
        "scr_epsg",
        "gauche",
        "bas",
        "droite",
        "haut",
        "colonnes",
        "lignes",
    ]
    tableaux = []
    for audit in (audit_rasters, audit_vecteurs):
        if audit.empty:
            continue
        tableau = audit.copy()
        for colonne in colonnes:
            if colonne not in tableau.columns:
                tableau[colonne] = pd.NA
        tableaux.append(tableau[colonnes])

    if not tableaux:
        return pd.DataFrame(columns=colonnes)
    return pd.concat(tableaux, ignore_index=True)


def controler_familles(
    audit_rasters: pd.DataFrame, audit_vecteurs: pd.DataFrame
) -> list:
    """Compare les fichiers d'une même famille (ndvi_*, roads_*, buildings_*).

    Les emprises sont d'abord reprojetées dans CRS_REFERENCE, sinon on
    comparerait des coordonnées de SCR différents.
    """
    tout = _tableau_emprises(audit_rasters, audit_vecteurs)
    if tout.empty:
        return []

    tout["famille"] = tout["fichier"].apply(_nom_famille)
    tout = tout[tout["famille"].notna()].copy()
    if tout.empty:
        return []

    problemes = []

    for famille, groupe in tout.groupby("famille"):
        # --- SCR différents dans la famille ---
        epsg = groupe["scr_epsg"].dropna()
        if not epsg.empty:
            epsg = epsg.astype(int)
            if epsg.nunique() > 1:
                majoritaire = int(epsg.mode().iloc[0])
                for _, ligne in groupe.iterrows():
                    if pd.notna(ligne["scr_epsg"]) and int(ligne["scr_epsg"]) != majoritaire:
                        problemes.append(
                            _probleme(
                                ligne["fichier"],
                                ligne["chemin_relatif"],
                                "CRS différent dans la famille",
                                "bloquant",
                                f"EPSG:{int(ligne['scr_epsg'])} au lieu de EPSG:{majoritaire}",
                            )
                        )

        # --- Dimensions différentes (rasters uniquement) ---
        dimensions = groupe[["colonnes", "lignes"]].dropna()
        if len(dimensions) > 1 and dimensions.drop_duplicates().shape[0] > 1:
            for _, ligne in groupe.iterrows():
                if pd.notna(ligne["colonnes"]) and pd.notna(ligne["lignes"]):
                    problemes.append(
                        _probleme(
                            ligne["fichier"],
                            ligne["chemin_relatif"],
                            "Dimensions différentes dans la famille",
                            "à corriger",
                            f"{int(ligne['colonnes'])} x {int(ligne['lignes'])} pixels",
                        )
                    )

        # --- Emprises dans le SCR commun ---
        lignes = []
        for _, ligne in groupe.iterrows():
            emprise = _etendue_en_3979(ligne)
            if emprise is None:
                continue
            lignes.append(
                {
                    **ligne.to_dict(),
                    "gauche_3979": emprise[0],
                    "bas_3979": emprise[1],
                    "droite_3979": emprise[2],
                    "haut_3979": emprise[3],
                }
            )

        if len(lignes) < 2:
            continue

        groupes = _regrouper_par_etendue(lignes)
        if len(groupes) < 2:
            continue

        groupes.sort(key=len, reverse=True)

        if len(groupes[0]) == len(groupes[1]):
            # Égalité : on ne peut pas dire quel groupe est le bon
            description = " | ".join(
                ", ".join(ligne["fichier"] for ligne in groupe_)
                for groupe_ in groupes
            )
            for groupe_ in groupes:
                for ligne in groupe_:
                    problemes.append(
                        _probleme(
                            ligne["fichier"],
                            ligne["chemin_relatif"],
                            "Étendue différente dans la famille",
                            "à corriger",
                            "Groupes de même taille, référence indéterminable : "
                            f"{description}",
                        )
                    )
        else:
            reference = groupes[0][0]
            for groupe_ in groupes[1:]:
                for ligne in groupe_:
                    dx = ligne["gauche_3979"] - reference["gauche_3979"]
                    dy = ligne["haut_3979"] - reference["haut_3979"]
                    problemes.append(
                        _probleme(
                            ligne["fichier"],
                            ligne["chemin_relatif"],
                            "Étendue décalée",
                            "bloquant",
                            "Décalage par rapport à "
                            f"{len(groupes[0])} fichier(s) de la famille : "
                            f"gauche {dx:+.0f} m, haut {dy:+.0f} m (EPSG:3979)",
                        )
                    )
    return problemes


def _lire_pixels_ndvi(chemin_lecture: str) -> np.ndarray:
    """Lit un NDVI et retourne ses valeurs brutes (NoData déclaré → NaN).

    On ne masque PAS la valeur sentinelle -9999 : deux fichiers ne sont
    déclarés identiques que si leurs valeurs stockées le sont réellement.
    Sinon un fichier propre (NoData = NaN) paraîtrait identique à une copie
    corrompue (NoData = -9999 non déclaré).
    """
    with rasterio.open(chemin_lecture) as src:
        bande = src.read(1, masked=True).astype("float64")
    return np.ma.filled(bande, np.nan)


def _memes_bornes(a: dict, b: dict, tolerance: float = 1.0) -> bool:
    """Vrai si deux lignes d'audit ont la même emprise (à la tolérance près)."""
    for coordonnee in ["gauche", "bas", "droite", "haut"]:
        if pd.isna(a[coordonnee]) or pd.isna(b[coordonnee]):
            return False
        if abs(float(a[coordonnee]) - float(b[coordonnee])) > tolerance:
            return False
    return True


def _support_emprises(lignes: list) -> dict:
    """Compte, pour chaque fichier, combien de fichiers partagent son emprise.

    Sert à désigner le fichier « hors groupe » quand deux rasters ont des
    pixels identiques mais des emprises différentes : celui dont l'emprise
    est partagée par le plus de fichiers est le plus probablement correct.
    """
    support = {}
    for fichier in lignes:
        support[fichier["fichier"]] = sum(
            1 for autre in lignes if _memes_bornes(fichier, autre)
        )
    return support


def controler_doublons_pixels(
    sources: pd.DataFrame, audit_rasters: pd.DataFrame
) -> list:
    """Cherche les rasters NDVI dont les valeurs de pixels sont identiques."""
    if audit_rasters.empty:
        return []

    # On ajoute le chemin de lecture (réel ou /vsizip/) pour pouvoir ouvrir
    # les fichiers d'archive dans cette règle.
    audit = audit_rasters.merge(
        sources[["chemin_relatif", "chemin_lecture"]],
        on="chemin_relatif",
        how="left",
    )

    masque_ndvi = audit["fichier"].astype(str).str.lower().str.startswith("ndvi")
    lignes = audit[masque_ndvi].to_dict("records")
    if len(lignes) < 2:
        return []

    support = _support_emprises(lignes)
    problemes = []
    deja_signales = set()
    illisibles = set()

    for i, premier in enumerate(lignes):
        for second in lignes[i + 1:]:
            if (
                premier["fichier"] in illisibles
                or second["fichier"] in illisibles
                or second["fichier"] in deja_signales
            ):
                continue
            if pd.isna(premier["colonnes"]) or pd.isna(second["colonnes"]):
                continue
            if (int(premier["colonnes"]), int(premier["lignes"])) != (
                int(second["colonnes"]),
                int(second["lignes"]),
            ):
                continue
            if int(premier["colonnes"]) * int(premier["lignes"]) > TAILLE_MAX_COMPARAISON:
                continue
            if pd.isna(premier["chemin_lecture"]) or pd.isna(second["chemin_lecture"]):
                continue

            try:
                pixels_premier = _lire_pixels_ndvi(premier["chemin_lecture"])
            except Exception as erreur:
                illisibles.add(premier["fichier"])
                problemes.append(
                    _probleme(
                        premier["fichier"],
                        premier["chemin_relatif"],
                        "Lecture des pixels impossible",
                        "bloquant",
                        str(erreur),
                    )
                )
                break

            try:
                pixels_second = _lire_pixels_ndvi(second["chemin_lecture"])
            except Exception as erreur:
                illisibles.add(second["fichier"])
                problemes.append(
                    _probleme(
                        second["fichier"],
                        second["chemin_relatif"],
                        "Lecture des pixels impossible",
                        "bloquant",
                        str(erreur),
                    )
                )
                continue

            if not np.array_equal(pixels_premier, pixels_second, equal_nan=True):
                continue

            meme_emprise = _memes_bornes(premier, second)

            if meme_emprise:
                # Doublon exact : on signale le second rencontré.
                cible, reference = second, premier
                detail = (
                    f"Mêmes valeurs de pixels que {reference['fichier']} "
                    "(doublon probable)"
                )
            else:
                # Pixels identiques mais emprises différentes : le fichier
                # dont l'emprise est la moins partagée est le suspect.
                if support.get(premier["fichier"], 0) >= support.get(
                    second["fichier"], 0
                ):
                    cible, reference = second, premier
                else:
                    cible, reference = premier, second
                detail = (
                    f"Mêmes valeurs de pixels que {reference['fichier']} "
                    "mais emprise différente (géoréférencement suspect : "
                    "l'un des deux fichiers est mal calé)"
                )

            if cible["fichier"] in deja_signales:
                continue
            deja_signales.add(cible["fichier"])

            if pd.notna(cible["nodata_declare"]) and not bool(cible["nodata_declare"]):
                detail += " ; NoData non déclaré"

            problemes.append(
                _probleme(
                    cible["fichier"],
                    cible["chemin_relatif"],
                    "Pixels identiques à un autre fichier",
                    "à corriger",
                    detail,
                )
            )

    return problemes


def controler_dates(audit_rasters: pd.DataFrame) -> list:
    """Signale les rasters sans date d'acquisition dans leurs métadonnées."""
    if audit_rasters.empty:
        return []

    sans_date = (audit_rasters["date_metadonnee"] == "absente").sum()
    if sans_date == len(audit_rasters):
        return [
            _probleme(
                "(tous les rasters)",
                "",
                "Date d'acquisition absente",
                "à noter",
                "Aucune date dans l'étiquette TIFFTAG_DATETIME "
                f"({sans_date} fichiers) : cohérence temporelle impossible "
                "à vérifier avec ces métadonnées",
            )
        ]

    problemes = []
    for _, ligne in audit_rasters.iterrows():
        if ligne["date_metadonnee"] == "absente":
            problemes.append(
                _probleme(
                    ligne["fichier"],
                    ligne["chemin_relatif"],
                    "Date d'acquisition absente",
                    "à noter",
                    "Aucune date dans TIFFTAG_DATETIME",
                )
            )
    return problemes


def _contient(emprise: tuple, reference: tuple, marge: float = 5) -> bool:
    """Vrai si l'emprise contient la référence (avec une petite marge)."""
    return (
        emprise[0] <= reference[0] + marge
        and emprise[1] <= reference[1] + marge
        and emprise[2] >= reference[2] - marge
        and emprise[3] >= reference[3] - marge
    )


def controler_couverture_etude(
    audit_rasters: pd.DataFrame, limite: gpd.GeoDataFrame | None
) -> list:
    """Vérifie que les jeux de données clés couvrent la zone d'étude."""
    if limite is None:
        return [
            _probleme(
                "(limite des Nations)",
                "",
                "Limite de la zone d'étude introuvable",
                "bloquant",
                "Aucune couche ne contient un champ NOM avec la valeur Nations",
            )
        ]

    problemes = []
    reference = tuple(float(valeur) for valeur in limite.total_bounds)

    for nom_jeu, motif in JEUX_CLES.items():
        masque = audit_rasters["fichier"].astype(str).str.match(
            motif, case=False, na=False
        )
        lignes = audit_rasters[masque]
        if lignes.empty:
            problemes.append(
                _probleme(nom_jeu, "", "Jeu de données clé absent", "bloquant", motif)
            )
            continue

        ligne = lignes.iloc[0]
        emprise = _etendue_en_3979(ligne)
        if emprise is None:
            problemes.append(
                _probleme(
                    ligne["fichier"],
                    ligne["chemin_relatif"],
                    "Emprise non vérifiable",
                    "à corriger",
                    "SCR ou emprise indisponible",
                )
            )
            continue

        if not _contient(emprise, reference):
            problemes.append(
                _probleme(
                    ligne["fichier"],
                    ligne["chemin_relatif"],
                    "Couverture incomplète de la zone d'étude",
                    "bloquant",
                    "L'emprise du raster ne contient pas toute la limite des Nations",
                )
            )

    return problemes


def controler_crs_surface(limite: gpd.GeoDataFrame | None) -> list:
    """Documente la distorsion surfacique du SCR de référence.

    Ce n'est pas une erreur : c'est un avertissement à traiter avant de
    calculer des volumes ou des surfaces en mètres carrés.
    """
    if limite is None:
        return []

    facteur = facteur_echelle_surface(limite)
    surface = surface_km2(limite)
    surface_vraie = surface / facteur

    return [
        _probleme(
            "(CRS de référence)",
            CRS_REFERENCE,
            "Distorsion surfacique du SCR",
            "à noter",
            f"Facteur d'échelle surfacique au centroïde = {facteur:.5f} ; "
            f"surface planimétrique = {surface:.2f} km² ; "
            f"surface vraie approximative = {surface_vraie:.2f} km². "
            "Décision à prendre avant le calcul de volume.",
        )
    ]


def controler_tout(
    sources: pd.DataFrame,
    audit_archives: pd.DataFrame,
    audit_rasters: pd.DataFrame,
    audit_vecteurs: pd.DataFrame,
    audit_tables: pd.DataFrame,
    limite: gpd.GeoDataFrame | None,
) -> pd.DataFrame:
    """Applique toutes les règles et retourne le tableau des problèmes."""
    audit_archives = _preparer_audit(audit_archives, COLONNES_ARCHIVES)
    audit_rasters = _preparer_audit(audit_rasters, COLONNES_RASTERS)
    audit_vecteurs = _preparer_audit(audit_vecteurs, COLONNES_VECTEURS)
    audit_tables = _preparer_audit(audit_tables, COLONNES_TABLES)

    problemes = (
        controler_archives(audit_archives)
        + controler_rasters(audit_rasters)
        + controler_vecteurs(audit_vecteurs)
        + controler_tables(audit_tables)
        + controler_familles(audit_rasters, audit_vecteurs)
        + controler_doublons_pixels(sources, audit_rasters)
        + controler_dates(audit_rasters)
        + controler_couverture_etude(audit_rasters, limite)
        + controler_crs_surface(limite)
    )

    tableau = pd.DataFrame(
        problemes,
        columns=["fichier", "source", "regle", "gravite", "detail"],
    )
    if tableau.empty:
        return tableau

    tableau["ordre"] = tableau["gravite"].map(ORDRE_GRAVITE).fillna(99)
    tableau = tableau.sort_values(
        ["ordre", "fichier", "regle"]
    ).drop(columns="ordre")
    return tableau.reset_index(drop=True)
