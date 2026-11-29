"""Inventaire des fichiers et des archives ZIP.

Étape 1 de l'audit : savoir ce qu'on a, sans extraire ni modifier les données.
Les fichiers présents dans data/ sont listés, puis le contenu des archives ZIP
est inventorié. Les données restent dans les archives : la lecture se fait avec
le chemin virtuel /vsizip/ de GDAL, ce qui évite de créer des copies.
"""

from pathlib import Path
import zipfile

import pandas as pd

from src.config import (
    EXTENSIONS_ARCHIVE,
    EXTENSIONS_RASTER,
    EXTENSIONS_TABLE,
    EXTENSIONS_VECTEUR,
)

# Colonnes du rapport inventaire.csv (fichiers réels de data/)
COLONNES_INVENTAIRE = ["chemin_relatif", "nom", "type", "taille_mo"]

# Colonnes du rapport audit_archives.csv (contenu des ZIP)
COLONNES_ARCHIVES = [
    "archive",
    "chemin_interne",
    "nom",
    "type",
    "taille_mo",
    "taille_compressee_mo",
    "methode_compression",
    "date_archive",
    "erreur",
]

# Colonnes internes utilisées pour auditer les rasters, vecteurs et tables.
# « chemin_lecture » est soit un chemin réel, soit un chemin /vsizip/.
COLONNES_SOURCES = [
    "origine",
    "archive",
    "chemin_interne",
    "chemin_relatif",
    "nom",
    "type",
    "chemin_lecture",
]


def classer_fichier(nom: str) -> str:
    """Retourne le type d'un fichier : raster, vecteur, table, archive, auxiliaire ou autre.

    Un fichier auxiliaire accompagne un autre fichier (ex. ndvi_a.tif.aux.xml,
    arrondissement_4_dsm.tif.ovr). Il ne contient pas de données à auditer.
    """
    nom_minuscule = nom.lower()
    extension = Path(nom_minuscule).suffix

    # Les auxiliaires de raster contiennent « .tif. » dans leur nom
    if ".tif." in nom_minuscule or ".tiff." in nom_minuscule:
        return "auxiliaire"

    if extension in EXTENSIONS_RASTER:
        return "raster"
    if extension in EXTENSIONS_VECTEUR:
        return "vecteur"
    if extension in EXTENSIONS_TABLE:
        return "table"
    if extension in EXTENSIONS_ARCHIVE:
        return "archive"
    return "autre"


def lister_fichiers(dossier: Path) -> pd.DataFrame:
    """Parcourt le dossier (sous-dossiers inclus) et retourne un tableau.

    Colonnes : chemin_relatif, nom, type, taille_mo.
    Les archives ZIP sont classées « archive » ; leur contenu est inventorié
    séparément par lister_contenu_archives().
    """
    lignes = []
    for chemin in sorted(dossier.rglob("*")):
        try:
            if not chemin.is_file():
                continue
            taille_mo = round(chemin.stat().st_size / (1024 * 1024), 2)
        except OSError as erreur:
            print(f"  fichier ignoré : {chemin.name} ({erreur})")
            continue

        lignes.append(
            {
                "chemin_relatif": str(chemin.relative_to(dossier)),
                "nom": chemin.name,
                "type": classer_fichier(chemin.name),
                "taille_mo": taille_mo,
            }
        )
    return pd.DataFrame(lignes, columns=COLONNES_INVENTAIRE)


def _ignorer_entree(nom: str) -> bool:
    """Ignore les dossiers et les fichiers système présents dans certaines archives."""
    nom = nom.replace("\\", "/")
    return (
        nom.endswith("/")
        or nom.startswith("__MACOSX/")
        or nom.endswith("/.DS_Store")
        or nom == ".DS_Store"
    )


def _methode_compression(type_compression: int) -> str:
    """Traduit le code de compression d'une entrée ZIP en texte lisible."""
    noms = {
        zipfile.ZIP_STORED: "STORED",
        zipfile.ZIP_DEFLATED: "DEFLATE",
        zipfile.ZIP_BZIP2: "BZIP2",
        zipfile.ZIP_LZMA: "LZMA",
    }
    return noms.get(type_compression, f"INCONNUE ({type_compression})")


def _chemin_vsizip(chemin_zip: Path, chemin_interne: str) -> str:
    """Construit le chemin virtuel /vsizip/ utilisé par rasterio et pyogrio."""
    return f"/vsizip/{chemin_zip.resolve().as_posix()}/{chemin_interne}"


def lister_contenu_archives(dossier: Path) -> pd.DataFrame:
    """Inventorie le contenu de toutes les archives ZIP sans les extraire.

    Colonnes : archive, chemin_interne, nom, type, taille_mo,
    taille_compressee_mo, methode_compression, date_archive, erreur.
    """
    lignes = []
    archives = sorted(
        chemin
        for chemin in dossier.rglob("*")
        if chemin.is_file() and chemin.suffix.lower() in EXTENSIONS_ARCHIVE
    )

    for chemin_zip in archives:
        nom_archive = str(chemin_zip.relative_to(dossier))
        taille_mo = round(chemin_zip.stat().st_size / (1024 * 1024), 2)
        try:
            with zipfile.ZipFile(chemin_zip) as archive:
                for entree in archive.infolist():
                    if _ignorer_entree(entree.filename):
                        continue
                    lignes.append(
                        {
                            "archive": nom_archive,
                            "chemin_interne": entree.filename,
                            "nom": Path(entree.filename).name,
                            "type": classer_fichier(entree.filename),
                            "taille_mo": round(entree.file_size / (1024 * 1024), 2),
                            "taille_compressee_mo": round(
                                entree.compress_size / (1024 * 1024), 2
                            ),
                            "methode_compression": _methode_compression(
                                entree.compress_type
                            ),
                            "date_archive": "{:04d}-{:02d}-{:02d} {:02d}:{:02d}:{:02d}".format(
                                *entree.date_time
                            ),
                            "erreur": "",
                        }
                    )
        except (zipfile.BadZipFile, OSError) as erreur:
            # On garde une ligne d'erreur pour que le contrôle qualité la voie.
            lignes.append(
                {
                    "archive": nom_archive,
                    "chemin_interne": "",
                    "nom": chemin_zip.name,
                    "type": "archive",
                    "taille_mo": taille_mo,
                    "taille_compressee_mo": pd.NA,
                    "methode_compression": "",
                    "date_archive": "",
                    "erreur": str(erreur),
                }
            )
            print(f"  archive illisible : {nom_archive} ({erreur})")

    return pd.DataFrame(lignes, columns=COLONNES_ARCHIVES)


def construire_sources(
    inventaire: pd.DataFrame,
    archives: pd.DataFrame,
    dossier: Path,
) -> pd.DataFrame:
    """Construit la liste des objets à auditer (fichiers réels + entrées ZIP).

    Seuls les rasters, vecteurs et tables sont retenus. Chaque ligne contient
    le chemin réel ou le chemin virtuel /vsizip/ à ouvrir.
    """
    lignes = []

    # 1) Fichiers réels de data/
    for _, ligne in inventaire.iterrows():
        if ligne["type"] not in {"raster", "vecteur", "table"}:
            continue
        lignes.append(
            {
                "origine": "fichier",
                "archive": "",
                "chemin_interne": "",
                "chemin_relatif": ligne["chemin_relatif"],
                "nom": ligne["nom"],
                "type": ligne["type"],
                "chemin_lecture": str(
                    (dossier / ligne["chemin_relatif"]).resolve()
                ),
            }
        )

    # 2) Entrées des archives ZIP
    for _, ligne in archives.iterrows():
        if ligne["type"] not in {"raster", "vecteur", "table"}:
            continue
        chemin_zip = dossier / ligne["archive"]
        lignes.append(
            {
                "origine": "archive",
                "archive": ligne["archive"],
                "chemin_interne": ligne["chemin_interne"],
                "chemin_relatif": f"{ligne['archive']}/{ligne['chemin_interne']}",
                "nom": ligne["nom"],
                "type": ligne["type"],
                "chemin_lecture": _chemin_vsizip(chemin_zip, ligne["chemin_interne"]),
            }
        )

    return pd.DataFrame(lignes, columns=COLONNES_SOURCES)
