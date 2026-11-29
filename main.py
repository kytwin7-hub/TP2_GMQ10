"""Point d'entrée unique du projet GMQ 710.

Enchaîne les quatre scripts existants dans l'ordre, sans saisie utilisateur :
1. audit_data.py       — audit des données
2. preparer_donnees.py — phase 3 : préparation et validation méthodologique
3. analyser_volume.py  — phase 4 : calcul du volume et agrégation 50 × 50 m
4. rues.py             — classement des rues selon le volume de végétation

Utilisation (depuis la racine du projet, environnement virtuel activé) :
    python main.py

Aucune donnée originale n'est modifiée. Les résultats existants dans output/
sont régénérés par ce script.
"""
import os
os.environ.pop("PROJ_LIB", None)
os.environ.pop("PROJ_DATA", None)
import subprocess
import sys
from pathlib import Path

SCRIPTS = ["audit_data.py", "preparer_donnees.py", "analyser_volume.py", "rues.py"]


def main() -> None:
    racine = Path(__file__).resolve().parent
    for script in SCRIPTS:
        chemin = racine / script
        if not chemin.exists():
            print(f"ERREUR : script introuvable : {chemin}")
            sys.exit(1)
        print(f"=== Exécution de {script} ===")
        subprocess.run([sys.executable, str(chemin)], check=True, cwd=racine)
        print(f"=== {script} terminé ===\n")


if __name__ == "__main__":
    main()
