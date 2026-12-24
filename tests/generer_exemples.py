#!/usr/bin/env python3
"""Crée des documents d'exemple 100 % fictifs dans tests/exemples/ :
une fiche de paie scannée (PDF image), un contrat Word et une promesse d'embauche Word."""
from pathlib import Path

import docx
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ICI = Path(__file__).resolve().parent / "exemples"


def police(taille, gras=False):
    for nom in (("DejaVuSans-Bold.ttf", "arialbd.ttf", "Arial Bold.ttf") if gras else
                ("DejaVuSans.ttf", "arial.ttf", "Arial.ttf")):
        for d in ("", "/usr/share/fonts/truetype/dejavu/", "C:/Windows/Fonts/", "/System/Library/Fonts/Supplemental/"):
            try:
                return ImageFont.truetype(d + nom, taille)
            except OSError:
                pass
    return ImageFont.load_default(size=taille)


def fiche_paie():
    img = Image.new("RGB", (2480, 3508), "white")
    d = ImageDraw.Draw(img)
    y = 150
    lignes = [
        ("BULLETIN DE PAIE", True, 110), ("Employeur : BOULANGERIE DU MARCHÉ SARL", False, 70),
        ("12 rue des Lilas", False, 70), ("69003 LYON", False, 70),
        ("SIRET : 823 456 789 00012     Code APE : 1071C", False, 120),
        ("Salarié : M. DUPONT Jean-Pierre", False, 70), ("Matricule : A4521", False, 70),
        ("N° de sécurité sociale : 1 85 03 75 112 345 67", False, 70), ("Né le 14/03/1985 à Paris", False, 70),
        ("Adresse : 45 avenue Victor Hugo", False, 70), ("75016 PARIS", False, 70),
        ("Email : jp.dupont@gmail.com     Tél : 06 12 34 56 78", False, 120),
        ("Période du 01/11/2026 au 30/11/2026", False, 70), ("Emploi : Boulanger     Coefficient : 185", False, 120),
        ("Salaire de base          151,67 h     2 150,00 €", False, 70),
        ("Total brut                              2 291,80 €", False, 70),
        ("Net à payer avant impôt                 1 786,55 €", False, 120),
        ("Virement sur IBAN FR76 3000 6000 0112 3456 7890 189", False, 70), ("BIC : AGRIFRPP882", False, 120),
        ("Bon pour accord, Dupont", False, 70),
    ]
    for texte, gras, dy in lignes:
        d.text((150, y), texte, fill="black", font=police(56 if gras else 40, gras))
        y += dy
    img = img.rotate(0.4, fillcolor="white").filter(ImageFilter.GaussianBlur(0.6))
    img.save(ICI / "fiche_paie_scan.pdf", resolution=300)


def contrat():
    d = docx.Document()
    d.sections[0].header.paragraphs[0].text = "Dossier de Mme MARTIN Sophie - confidentiel"
    d.add_heading("Contrat de travail", 1)
    p = d.add_paragraph("Entre la société BOULANGERIE DU MARCHÉ SARL et ")
    p.add_run("Monsieur ")
    r = p.add_run("DUP")
    r.bold = True
    p.add_run("ONT Jean-Pierre")  # nom coupé en deux morceaux de mise en forme
    p.add_run(", né le 14/03/1985, demeurant 45 avenue Victor Hugo 75016 PARIS.")
    d.add_paragraph("N° de sécurité sociale :\t1 85 03 75 112 345 67")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "Nom", "Salarié : M. DUPONT Jean-Pierre"
    t.cell(1, 0).text, t.cell(1, 1).text = "Contact", "jp.dupont@gmail.com / 06 12 34 56 78"
    d.add_paragraph("IBAN : FR76 3000 6000 0112 3456 7890 189")
    d.add_paragraph("Il réside au 12 rue des Lilas, 69003 LYON. Signature : Dupont. Salaire brut : 2 150,00 €.")
    d.core_properties.author = "Jean-Pierre Dupont"
    d.save(ICI / "contrat.docx")


def promesse():
    d = docx.Document()

    def para(*lignes, gras=False):
        p = d.add_paragraph()
        for i, l in enumerate(lignes):
            r = p.add_run(l)
            r.bold = gras
            if i < len(lignes) - 1:
                r.add_break()

    para("MAYOTTE CRONO POSE")
    para("15 r George Lemoine.", "97600 Mamoudzou")
    para("Abdallah OUSSENI SOIDIKI", gras=True)
    para("a.ousseni@exemple.fr")
    para("Fait à Majicavo-Lamir le 01/08/2025")
    para("Objet : Promesse d'embauche")
    para("Monsieur", "", "Veuillez considérer par la présente notre souhait de donner une suite positive "
         "à notre entretien du 19 Juillet 2025.")
    para("Nous vous proposons un emploi au sein de MAYOTTE CRONO POSE, au poste de maçon.")
    para("Le salaire correspondant est le SMIC applicable sur le département de Mayotte.")
    para("Veuillez agréer, Monsieur Abdallah, l'assurance de notre considération distinguée.")
    para("Le gérant, Said MADI")
    d.save(ICI / "promesse.docx")


if __name__ == "__main__":
    ICI.mkdir(exist_ok=True)
    fiche_paie()
    contrat()
    promesse()
    print(f"Exemples créés dans {ICI}")
