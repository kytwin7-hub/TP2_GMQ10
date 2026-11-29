"""Audit des tables CSV (adresses, points, etc.).

Un fichier CSV n'a pas de SCR dans son en-tête. On vérifie donc les colonnes,
les valeurs manquantes, les doublons et les plages de coordonnées. Le SCR est
seulement *deviné* à partir des coordonnées : c'est une indication à confirmer,
pas une métadonnée officielle.
"""

from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

COLONNES_TABLE = [
    "origine",
    "archive",
    "fichier",
    "chemin_relatif",
    "nb_lignes",
    "nb_colonnes",
    "champs",
    "champs_vides",
    "doublons_lignes",
    "colonnes_coordonnees",
    "crs_probable",
    "x_min",
    "x_max",
    "y_min",
    "y_max",
    "nb_points_dans_etude",
    "pct_points_dans_etude",
    "erreur",
]


def _lire_csv(chemin_lecture: str) -> pd.DataFrame:
    """Lit un CSV en essayant deux encodages courants."""
    for encodage in ("utf-8-sig", "latin-1"):
        try:
            return pd.read_csv(
                chemin_lecture, encoding=encodage, low_memory=False
            )
        except UnicodeDecodeError:
            continue
    raise ValueError("Encodage non reconnu (utf-8-sig et latin-1 essayés)")


def _resume_champs_vides(table: pd.DataFrame) -> str:
    """Résume les colonnes qui contiennent des valeurs manquantes."""
    vides = table.isna().sum()
    vides = vides[vides > 0]
    if vides.empty:
        return ""
    return "; ".join(f"{colonne}: {int(nombre)}" for colonne, nombre in vides.items())


def _deviner_crs(x_min: float, x_max: float, y_min: float, y_max: float) -> str:
    """Devine un SCR probable à partir des plages de coordonnées.

    Ce n'est pas une preuve : le SCR réel doit être confirmé par la source.
    """
    if x_min < -1_000_000:
        return "EPSG:3857"
    if 1_500_000 < x_min < 2_000_000 and -200_000 < y_min < 100_000:
        return "EPSG:3979"
    if 200_000 < x_min < 800_000 and 4_500_000 < y_min < 6_500_000:
        return "EPSG:32619"
    return "inconnu"


def _trouver_colonnes_coordonnees(table: pd.DataFrame) -> tuple[str | None, str | None]:
    """Cherche des colonnes x/y ou longitude/latitude (insensible à la casse)."""
    correspondance = {colonne.lower(): colonne for colonne in table.columns}
    col_x = correspondance.get("x") or correspondance.get("longitude")
    col_y = correspondance.get("y") or correspondance.get("latitude")
    return col_x, col_y


def auditer_table(source: dict, limite: gpd.GeoDataFrame | None) -> dict:
    """Retourne les métadonnées et les contrôles de base d'une table CSV."""
    infos = {
        "origine": source["origine"],
        "archive": source["archive"],
        "fichier": source["nom"],
        "chemin_relatif": source["chemin_relatif"],
    }
    try:
        table = _lire_csv(source["chemin_lecture"])
        infos["nb_lignes"] = len(table)
        infos["nb_colonnes"] = len(table.columns)
        infos["champs"] = ", ".join(str(colonne) for colonne in table.columns)
        infos["champs_vides"] = _resume_champs_vides(table)
        infos["doublons_lignes"] = int(table.duplicated().sum())

        col_x, col_y = _trouver_colonnes_coordonnees(table)
        if col_x is None or col_y is None:
            return infos

        x = pd.to_numeric(table[col_x], errors="coerce")
        y = pd.to_numeric(table[col_y], errors="coerce")
        infos["colonnes_coordonnees"] = f"{col_x}, {col_y}"
        infos["x_min"] = round(float(x.min()), 2) if x.notna().any() else pd.NA
        infos["x_max"] = round(float(x.max()), 2) if x.notna().any() else pd.NA
        infos["y_min"] = round(float(y.min()), 2) if y.notna().any() else pd.NA
        infos["y_max"] = round(float(y.max()), 2) if y.notna().any() else pd.NA

        if x.notna().any() and y.notna().any():
            crs_probable = _deviner_crs(
                float(x.min()), float(x.max()), float(y.min()), float(y.max())
            )
            infos["crs_probable"] = crs_probable

            # Nombre de points dans la zone d'étude (si le SCR est plausible)
            if crs_probable != "inconnu" and limite is not None:
                points = gpd.GeoDataFrame(
                    table[[col_x, col_y]].copy(),
                    geometry=gpd.points_from_xy(x, y),
                    crs=crs_probable,
                )
                points = points[points.geometry.notna()]
                points = points.to_crs(limite.crs)
                nb_dans_etude = int(points.within(limite.geometry.iloc[0]).sum())
                infos["nb_points_dans_etude"] = nb_dans_etude
                if len(table) > 0:
                    infos["pct_points_dans_etude"] = round(
                        100 * nb_dans_etude / len(table), 1
                    )
    except Exception as erreur:  # fichier illisible, colonnes absentes, etc.
        infos["erreur"] = str(erreur)
    return infos


def auditer_tables(
    sources: pd.DataFrame, limite: gpd.GeoDataFrame | None
) -> pd.DataFrame:
    """Audite toutes les tables CSV de l'inventaire."""
    tables = sources[sources["type"] == "table"]
    resultats = []
    for _, source in tables.iterrows():
        print(f"  lecture : {source['chemin_relatif']}")
        infos = auditer_table(source.to_dict(), limite)
        resultats.append(infos)
    return pd.DataFrame(resultats, columns=COLONNES_TABLE)
