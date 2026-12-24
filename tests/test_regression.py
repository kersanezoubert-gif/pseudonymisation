#!/usr/bin/env python3
"""Tests de non-régression : python tests/test_regression.py
Génère les exemples fictifs, pseudonymise, vérifie ce qui doit (et ne doit pas) être masqué,
puis dépseudonymise et vérifie qu'on retrouve l'original. Nécessite Tesseract + français."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
SCRIPT = RACINE / "pseudonymiser.py"
ECHECS = []


def verifier(condition, message):
    print(("  ok   " if condition else "  ÉCHEC ") + message)
    if not condition:
        ECHECS.append(message)


def lancer(*args, cwd):
    r = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd, capture_output=True,
                       encoding="utf-8", env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    if r.returncode != 0:
        print(r.stdout, r.stderr)
    return r


def test_lanceur_journal(ex: Path):
    """Le clic droit ne doit laisser aucune donnée réelle dans le dossier destiné à l'IA."""
    import shutil
    with tempfile.TemporaryDirectory() as maison:
        maison = Path(maison)
        (maison / "Documents" / "Clients" / "X").mkdir(parents=True)
        shutil.copy(ex / "promesse.docx", maison / "Documents" / "Clients" / "X" / "promesse.docx")
        (maison / "Pseudonymisation").mkdir()
        (maison / "Pseudonymisation" / "config.json").write_text(json.dumps({
            "racine_source": str(maison / "Documents"),
            "racine_sortie": str(maison / "Documents" / "Pseudonymisés"),
            "table": str(maison / "Pseudonymisation" / "table_correspondance.json"),
            "ouvrir_dossier_a_la_fin": False,
        }), encoding="utf-8")
        env = dict(os.environ, HOME=str(maison), USERPROFILE=str(maison), PSEUDO_MDP="test",
                   PYTHONIOENCODING="utf-8")
        subprocess.run([sys.executable, str(RACINE / "lanceur.py"), str(maison / "Documents" / "Clients")],
                       env=env, capture_output=True, encoding="utf-8")
        sortie = maison / "Documents" / "Pseudonymisés"
        fichiers = sorted(f.name for f in sortie.rglob("*") if f.is_file()) if sortie.exists() else []
        verifier(fichiers == ["promesse_anonymise.docx", "promesse_anonymise.txt"],
                 f"clic droit : le dossier pseudonymisé ne contient que le .docx et le .txt ({fichiers})")
        journal = maison / "Pseudonymisation" / "journal.log"
        texte = journal.read_text(encoding="utf-8") if journal.exists() else ""
        verifier("PERSONNE_001" in texte, "clic droit : journal.log (dossier de l'outil) contient PERSONNE_001")
        verifier("OUSSENI" not in texte and "Majicavo" not in texte,
                 "clic droit : journal.log ne contient ni OUSSENI ni Majicavo")
        verifier("promesse" not in texte and "Clients" not in texte,
                 "clic droit : journal.log ne contient ni nom de fichier ni nom de dossier")


def main():
    subprocess.run([sys.executable, str(RACINE / "tests" / "generer_exemples.py")], check=True)
    ex = RACINE / "tests" / "exemples"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        r = lancer("anonymiser", str(ex / "fiche_paie_scan.pdf"), str(ex / "contrat.docx"), str(ex / "promesse.docx"),
                   "--sortie", str(tmp / "out"), "--table", str(tmp / "table.json"), cwd=tmp)
        verifier(r.returncode == 0, "anonymiser se termine sans erreur")
        verifier("⚠" not in r.stdout, "aucune fuite signalée par la vérification")
        table = json.loads((tmp / "table.json").read_text(encoding="utf-8"))
        valeurs = {e["valeur"] for e in table["entites"].values()}
        for attendu in ["DUPONT Jean-Pierre", "MARTIN Sophie", "Abdallah OUSSENI SOIDIKI", "Said MADI",
                        "MAYOTTE CRONO POSE", "BOULANGERIE DU MARCHÉ SARL", "Majicavo-Lamir", "15 r George Lemoine",
                        "1 85 03 75 112 345 67", "FR76 3000 6000 0112 3456 7890 189", "jp.dupont@gmail.com"]:
            verifier(attendu in valeurs, f"détecté : {attendu}")
        for intrus in ["Veuillez", "Mayotte", "SMIC", "Objet", "BULLETIN DE PAIE"]:
            verifier(intrus not in valeurs, f"pas pris pour une donnée personnelle : {intrus}")
        personnes = [e["valeur"] for e in table["entites"].values() if e["categorie"] == "PERSONNE"]
        verifier("Abdallah" not in personnes, "« Monsieur Abdallah » rattaché à la personne déjà connue")

        txt = (tmp / "out" / "promesse_anonymise.txt").read_text(encoding="utf-8")
        verifier("OUSSENI" not in txt and "Majicavo" not in txt, "promesse : plus aucun nom ni lieu dans le texte")
        verifier("SMIC applicable sur le département de Mayotte" in txt, "promesse : le contenu utile reste lisible")

        r = lancer("depseudonymiser", str(tmp / "out" / "promesse_anonymise.docx"),
                   str(tmp / "out" / "fiche_paie_scan_anonymise.pdf"), str(tmp / "out" / "promesse_anonymise.txt"),
                   "--sortie", str(tmp / "retour"), "--table", str(tmp / "table.json"), cwd=tmp)
        verifier(r.returncode == 0 and r.stdout.count("->") == 3, "depseudonymiser produit les 3 fichiers")
        import docx
        retour = "\n".join(p.text for p in docx.Document(str(tmp / "retour" / "promesse_depseudonymise.docx")).paragraphs)
        original = "\n".join(p.text for p in docx.Document(str(ex / "promesse.docx")).paragraphs)
        # « Monsieur Abdallah » revient sous la forme complète de la personne (comportement voulu)
        attendu = original.replace("Monsieur Abdallah,", "Monsieur Abdallah OUSSENI SOIDIKI,")
        verifier(retour == attendu, "Word : l'aller-retour redonne le texte d'origine")
        import pymupdf
        from PIL import Image, ImageChops
        def page(chemin):
            pix = pymupdf.open(chemin)[0].get_pixmap(dpi=72)
            return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        diff = ImageChops.difference(page(ex / "fiche_paie_scan.pdf"), page(tmp / "retour" / "fiche_paie_scan_depseudonymise.pdf"))
        verifier(max(max(b) for b in diff.getextrema()) < 60, "PDF : l'aller-retour redonne l'image d'origine")

    test_lanceur_journal(ex)

    print(f"\n{'TOUS LES TESTS PASSENT' if not ECHECS else f'{len(ECHECS)} ÉCHEC(S)'}")
    sys.exit(1 if ECHECS else 0)


if __name__ == "__main__":
    main()
