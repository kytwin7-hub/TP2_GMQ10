"""Audit des données : point d'entrée.

Utilisation (depuis la racine du projet, environnement virtuel activé) :
    python audit_data.py

Déroulement :
    1. inventaire des fichiers réels de data/ ;
    2. inventaire du contenu des archives ZIP (sans extraction) ;
    3. audit des rasters (métadonnées + statistiques exactes) ;
    4. audit des vecteurs (entités, SCR, géométries, champs) ;
    5. audit des tables CSV (colonnes, doublons, coordonnées) ;
    6. contrôle qualité : règles appliquées à tous les résultats.

Sorties (dans output/) :
    inventaire.csv, audit_archives.csv, audit_rasters.csv,
    audit_vecteurs.csv, audit_tables.csv, problemes.csv

Aucune donnée originale n'est modifiée : les fichiers sont seulement lus.
"""
import os
os.environ.pop("PROJ_LIB", None)
os.environ.pop("PROJ_DATA", None)
from src.config import DOSSIER_DONNEES, DOSSIER_SORTIE
from src.etude import charger_limite_nations
from src.inventaire import (
    construire_sources,
    lister_contenu_archives,
    lister_fichiers,
)
from src.qualite import controler_tout
from src.raster import auditer_rasters
from src.table import auditer_tables
from src.vecteur import auditer_vecteurs


def enregistrer(tableau, chemin) -> None:
    """Enregistre un tableau en CSV, avec un message clair si le fichier est ouvert."""
    try:
        tableau.to_csv(chemin, index=False, encoding="utf-8-sig")
    except PermissionError:
        raise SystemExit(
            f"Impossible d'écrire {chemin}.\n"
            "Le fichier est probablement ouvert dans Excel : fermez-le et relancez."
        )
    except OSError as erreur:
        raise SystemExit(f"Impossible d'écrire {chemin} : {erreur}")
    print(f"Enregistré : {chemin}")


def main() -> None:
    if not DOSSIER_DONNEES.exists():
        raise SystemExit(f"Dossier de données introuvable : {DOSSIER_DONNEES}")

    # --- Étape 1 : inventaire des fichiers réels ---
    inventaire = lister_fichiers(DOSSIER_DONNEES)

    if inventaire.empty:
        print(f"Aucun fichier trouvé dans {DOSSIER_DONNEES}.")
        print("Placez les données originales dans ce dossier, puis relancez.")
        return

    print(f"Dossier audité : {DOSSIER_DONNEES}")
    print(f"Nombre de fichiers : {len(inventaire)}")
    print(inventaire["type"].value_counts().to_string())

    # --- Étape 2 : contenu des archives ZIP (sans extraction) ---
    print("Inventaire des archives ZIP...")
    audit_archives = lister_contenu_archives(DOSSIER_DONNEES)

    # --- Liste unifiée des objets à auditer (fichiers + entrées ZIP) ---
    sources = construire_sources(inventaire, audit_archives, DOSSIER_DONNEES)

    # --- Limite de la zone d'étude (utilisée par plusieurs contrôles) ---
    print("Recherche de la limite des Nations...")
    limite = charger_limite_nations(sources)
    if limite is None:
        print("  attention : limite des Nations introuvable")
    else:
        print(f"  limite trouvée : {len(limite)} polygone(s), SCR {limite.crs}")

    DOSSIER_SORTIE.mkdir(parents=True, exist_ok=True)

    # --- Étape 3 : rasters (métadonnées + statistiques exactes) ---
    print("Audit des rasters...")
    audit_rasters = auditer_rasters(sources)

    # --- Étape 4 : vecteurs (entités, SCR, géométries, champs) ---
    print("Audit des vecteurs...")
    audit_vecteurs = auditer_vecteurs(sources)

    # --- Étape 5 : tables CSV (adresses, etc.) ---
    print("Audit des tables CSV...")
    audit_tables = auditer_tables(sources, limite)

    # --- Étape 6 : contrôle qualité ---
    print("Contrôle qualité...")
    problemes = controler_tout(
        sources,
        audit_archives,
        audit_rasters,
        audit_vecteurs,
        audit_tables,
        limite,
    )

    # --- Enregistrement des rapports ---
    enregistrer(inventaire, DOSSIER_SORTIE / "inventaire.csv")
    enregistrer(audit_archives, DOSSIER_SORTIE / "audit_archives.csv")
    enregistrer(audit_rasters, DOSSIER_SORTIE / "audit_rasters.csv")
    enregistrer(audit_vecteurs, DOSSIER_SORTIE / "audit_vecteurs.csv")
    enregistrer(audit_tables, DOSSIER_SORTIE / "audit_tables.csv")
    enregistrer(problemes, DOSSIER_SORTIE / "problemes.csv")

    # --- Résumé à l'écran ---
    print()
    print(f"Problèmes détectés : {len(problemes)}")
    if not problemes.empty:
        print(
            problemes["gravite"]
            .value_counts()
            .reindex(["bloquant", "à corriger", "à noter"])
            .dropna()
            .astype(int)
            .to_string()
        )


if __name__ == "__main__":
    main()
