#!/usr/bin/env python3
"""
installation.py — étapes communes des installeurs Mac et Windows.

  python installation.py config        crée ~/Pseudonymisation/config.json (questions, valeurs par défaut)
  python installation.py mot-de-passe  range le mot de passe de la table dans le trousseau du système
  python installation.py test          vérifie que l'OCR français et la pseudonymisation fonctionnent
"""

from __future__ import annotations

import getpass
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

APP = Path.home() / "Pseudonymisation"
CONFIG = APP / "config.json"


def config():
    if CONFIG.exists():
        print(f"   {CONFIG} existe déjà, conservé.")
        return
    docs = "~/Documents"
    src = input(f"   Dossier où sont vos documents [{docs}] : ").strip().strip('"') or docs
    dst_def = str(Path(src) / "Pseudonymisés") if src != docs else "~/Documents/Pseudonymisés"
    dst = input(f"   Dossier pour les versions pseudonymisées [{dst_def}] : ").strip().strip('"') or dst_def
    termes = input("   Termes à toujours masquer (entreprise, ville…), séparés par ; [aucun] : ").strip()
    APP.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps({
        "racine_source": src,
        "racine_sortie": dst,
        "table": "~/Pseudonymisation/table_correspondance.json",
        "dossier_par_date": "%Y-%m-%d",
        "chiffrer": True,
        "ouvrir_dossier_a_la_fin": True,
        "termes": termes,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"   -> {CONFIG} (modifiable à tout moment)")


def mot_de_passe():
    import keyring
    sys.path.insert(0, str(APP))
    try:
        from lanceur import mot_de_passe as existant
        deja = existant()
    except Exception:
        deja = keyring.get_password("pseudonymisation", "table")
    if deja:
        print("   Mot de passe déjà présent dans le trousseau, conservé.")
        if not keyring.get_password("pseudonymisation", "table"):
            keyring.set_password("pseudonymisation", "table", deja)
        return
    while True:
        m1 = getpass.getpass("   Choisissez un mot de passe (rien ne s'affiche, c'est normal) : ")
        m2 = getpass.getpass("   Confirmez : ")
        if m1 and m1 == m2:
            break
        print("   Mots de passe différents ou vides, recommencez.")
    keyring.set_password("pseudonymisation", "table", m1)
    print("   Rangé dans le trousseau. Notez-le aussi dans un gestionnaire de mots de passe :")
    print("   sans lui, la table de correspondance est illisible.")


def test():
    from PIL import Image, ImageDraw, ImageFont
    sys.path.insert(0, str(APP))
    import pseudonymiser  # configure aussi Tesseract
    import pytesseract

    print(f"   Tesseract : {pytesseract.get_tesseract_version()}")
    langues = pytesseract.get_languages(config="")
    if "fra" not in langues:
        sys.exit(f"   ✗ Le français n'est pas installé pour Tesseract (langues : {', '.join(langues)}).")
    img = Image.new("RGB", (1700, 260), "white")
    d = ImageDraw.Draw(img)
    police = pseudonymiser.police(46)
    d.text((40, 40), "Salarié : M. MARTIN Paul", fill="black", font=police)
    d.text((40, 140), "N° de sécurité sociale : 1 79 05 13 055 123 45", fill="black", font=police)
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "test.pdf"
        img.save(src, resolution=300)
        r = subprocess.run([sys.executable, str(APP / "pseudonymiser.py"), "anonymiser", str(src),
                            "--sortie", tmp, "--table", str(Path(tmp) / "t.json")],
                           capture_output=True, encoding="utf-8", errors="replace",
                           env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        texte = (Path(tmp) / "test_anonymise.txt").read_text(encoding="utf-8") if r.returncode == 0 else ""
    if "PERSONNE_001" in texte and "NIR_001" in texte and "MARTIN" not in texte:
        print("   ✓ Test réussi : nom et n° de sécurité sociale détectés et masqués.")
    else:
        print(r.stdout[-1500:], r.stderr[-1500:])
        sys.exit("   ✗ Le test a échoué (voir ci-dessus).")


if __name__ == "__main__":
    {"config": config, "mot-de-passe": mot_de_passe, "test": test}[sys.argv[1]]()
