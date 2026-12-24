#!/usr/bin/env python3
"""
pseudonymiser.py — pseudonymisation réversible de documents scannés (PDF ou images) et de documents Word.

Ce que fait le script
  1. Lit chaque page (couche texte du PDF si elle existe, sinon OCR Tesseract en français).
  2. Repère les données personnelles : noms (après M., Mme, Nom, Salarié…), n° de sécurité
     sociale (NIR), IBAN, BIC, e-mails, téléphones, adresses, dates de naissance, matricules,
     SIRET/SIREN, plus tout terme que vous lui donnez (--noms, --termes).
  3. Produit :
       - <doc>_anonymise.pdf : les zones sont effacées et remplacées par PERSONNE_001, NIR_001…
         Le PDF est une image pure (aucune couche texte cachée, métadonnées vidées).
       - <doc>_anonymise.txt : le texte pseudonymisé, prêt à être envoyé à une IA.
       - la table de correspondance (JSON, chiffrable par mot de passe) : pseudonyme -> valeur
         réelle, et les morceaux d'image d'origine pour retrouver le PDF à l'identique.
  4. Chemin inverse :
       - depseudonymiser : remet les vraies données dans un PDF, un Word ou un texte.
       - reidentifier : remplace PERSONNE_001… par les vraies valeurs dans un texte
                        (par exemple la réponse d'une IA à qui vous avez envoyé le document).

Installation
  pip install pymupdf pytesseract pillow cryptography python-docx
  + Tesseract avec le français :
      Linux : sudo apt install tesseract-ocr tesseract-ocr-fra
      macOS : brew install tesseract tesseract-lang
      Windows : installeur UB-Mannheim (cocher "French"), puis ajouter tesseract au PATH
  Optionnel (meilleure détection des noms) :
      pip install spacy && python -m spacy download fr_core_news_md

Exemples
  python pseudonymiser.py anonymiser fiche_paie.pdf
  python pseudonymiser.py anonymiser *.pdf --noms "Dupont;Jean Dupont" --chiffrer
  python pseudonymiser.py depseudonymiser anonymises/fiche_paie_anonymise.pdf
  python pseudonymiser.py reidentifier reponse_ia.txt
  python pseudonymiser.py lister

La même table est réutilisée d'un document à l'autre : une même personne garde
le même pseudonyme dans tous vos documents.

IMPORTANT : la détection automatique n'est jamais parfaite. Relisez toujours le PDF
anonymisé avant de le transmettre, et ajoutez avec --noms / --termes ce qui aurait échappé.
La table de correspondance permet de ré-identifier tout le monde : gardez-la chez vous
(idéalement avec --chiffrer) et ne l'envoyez jamais avec les documents.
"""

from __future__ import annotations

import argparse
import base64
import csv
import getpass
import hashlib
import io
import json
import os
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

try:
    import pymupdf
except ImportError:  # anciennes versions
    import fitz as pymupdf  # type: ignore

import pytesseract
from PIL import Image, ImageDraw, ImageFont

DPI = 300


def configurer_tesseract():
    """Windows : Tesseract n'est souvent pas dans le PATH, et le français peut être installé à part."""
    import shutil
    if not shutil.which("tesseract"):
        for c in (r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                  os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe"),
                  "/opt/homebrew/bin/tesseract", "/usr/local/bin/tesseract"):
            if os.path.isfile(c):
                pytesseract.pytesseract.tesseract_cmd = c
                break
    perso = Path.home() / "Pseudonymisation" / "tessdata"
    if (perso / "fra.traineddata").exists() and "TESSDATA_PREFIX" not in os.environ:
        os.environ["TESSDATA_PREFIX"] = str(perso)


configurer_tesseract()
FORMAT = "pseudonymisation-v1"
TABLE_DEFAUT = "table_correspondance.json"
MAGIC_CHIFFRE = b"PSEUDO-ENC1\n"

# ---------------------------------------------------------------------------
# Outils texte
# ---------------------------------------------------------------------------

def sans_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def normaliser(cat: str, valeur: str) -> str:
    v = sans_accents(valeur).upper().strip()
    if cat in {"NIR", "IBAN", "TELEPHONE", "SIRET", "BIC", "MATRICULE"}:
        return re.sub(r"[\s.\-]", "", v)
    return re.sub(r"\s+", " ", v)


# Mots qui ne sont jamais des noms (en-têtes de fiche de paie, etc.)
MOTS_VIDES = {sans_accents(m).upper() for m in """
nom noms prenom prenoms date adresse emploi poste matricule salarie salariee employe employee
qualification coefficient niveau echelon statut cadre convention collective periode
du au le la les de des et ou entree sortie anciennete numero n securite sociale
brut net base taux montant total cotisations salariales patronales heures mois
societe entreprise etablissement employeur code ape naf siret siren urssaf
monsieur madame mademoiselle m mme mlle dr sa sas sarl eurl paris
un une ce cet cette ces je tu il elle nous vous ils elles on mon ma mes ton ta tes son sa ses notre nos
votre vos leur leurs pour par sur sous dans avec sans chez entre vers selon objet fait mais donc car
ainsi aussi alors veuillez merci cordialement bonjour madame dans si que qui quoi dont tout tous
smic cdi cdd rib iban bic tva cpam caf rsa cse drh rh btp eur ttc ht pdf ok sms tel fax cedex bp cs
janvier fevrier mars avril mai juin juillet aout septembre octobre novembre decembre
lundi mardi mercredi jeudi vendredi samedi dimanche page annexe article
""".split()}

CIVILITE = r"(?i:\b(?:M\.|Mr\.?|Mme\.?|Mlle\.?|Monsieur|Madame|Mademoiselle|Dr\.?))"
LIBELLE_NOM = (r"(?i:\b(?:Nom\s+(?:et\s+)?pr[ée]noms?|Nom\s+de\s+naissance|Nom\s+d['’]usage|"
               r"Noms?|Pr[ée]noms?|Salari[ée]e?|Employ[ée]e?|B[ée]n[ée]ficiaire|Titulaire|"
               r"Patient|Assur[ée]e?)\s*:?)")
MOT_NOM = r"[A-ZÀ-ÖØ-Þ][A-Za-zÀ-ÖØ-öø-ÿ'’\-]+"
RE_NOM = re.compile(rf"(?:{CIVILITE}|{LIBELLE_NOM})[ \t]+({MOT_NOM}(?:[ \t]+{MOT_NOM}){{0,3}})")
MAJ = r"[A-ZÀ-ÖØ-Þ]{2,}(?:[\-'’][A-ZÀ-ÖØ-Þ]{2,})*"            # DUPONT, OUSSENI, N'DIAYE
CAP = r"[A-ZÀ-ÖØ-Þ][a-zß-öø-ÿ]+(?:-[A-ZÀ-ÖØ-Þ][a-zß-öø-ÿ]+)*"   # Jean, Jean-Pierre, Abdallah
RE_PRENOM_NOM = re.compile(rf"(?<![\w'’])(?:{CAP}(?:[ \t]+{MAJ}){{1,3}}|{MAJ}(?:[ \t]+{MAJ}){{0,2}}[ \t]+{CAP})(?![\w'’])")
RE_LIGNE_ORGA = re.compile(r"^\s*[A-ZÀ-ÖØ-Þ0-9&'’\-]{2,}(?:[ \t]+[A-ZÀ-ÖØ-Þ0-9&'’\-]{2,}){1,4}\s*$")
RE_ORGA = re.compile(r"(?i:\b(?:employeur|raison[ \t]+sociale|entreprise|soci[ée]t[ée])\b[ \t]*:?)[ \t]+"
                     rf"({MAJ}(?:[ \t]+(?:{MAJ}|&))*)")
RE_LIEU = re.compile(r"(?i:\b(?:fait|n[ée]e?|domicili[ée]e?|demeurant|r[ée]sidant|habitant)\b[^.\n]{0,30}?\bà)"
                     rf"[ \t]+({CAP}(?:[ \t\-]+(?:{CAP}|{MAJ}))*|{MAJ}(?:[ \t\-]+{MAJ})*)")

MOTIFS: list[tuple[str, re.Pattern, int]] = [
    # (catégorie, motif, groupe à masquer)
    ("NIR", re.compile(r"(?<![\dA-Z])[12]\s?\d{2}\s?\d{2}\s?(?:\d{2}|2A|2B)\s?\d{3}\s?\d{3}(?:\s?\d{2})?(?!\d)"), 0),
    ("IBAN", re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){2,7}(?:\s?[A-Z0-9]{1,4})?\b"), 0),
    ("BIC", re.compile(r"(?i:\bBIC|SWIFT)\s*:?\s*([A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)\b"), 1),
    ("EMAIL", re.compile(r"[\w.+\-]+@[\w\-]+\.[\w.\-]+"), 0),
    ("TELEPHONE", re.compile(r"(?<!\d)(?:\+33\s?|0)[1-9](?:[\s.\-]?\d{2}){4}(?!\d)"), 0),
    ("SIRET", re.compile(r"(?<!\d)\d{3}\s?\d{3}\s?\d{3}\s?\d{5}(?!\d)"), 0),
    ("SIRET", re.compile(r"(?i:\bSIREN)\s*:?\s*(\d{3}\s?\d{3}\s?\d{3})(?!\d)"), 1),
    ("MATRICULE", re.compile(r"(?i:\b(?:matricule|n°\s*salari[ée]|n°\s*(?:d['’])?adh[ée]rent|"
                             r"n°\s*client|n°\s*dossier|r[ée]f[ée]rence\s+salari[ée]))\s*:?\s*([A-Z0-9][A-Z0-9\-/]{2,})"), 1),
    ("ADRESSE", re.compile(r"\b\d{1,4}\s?(?i:bis|ter|b)?,?[ \t]+(?:(?i:rue|avenue|boulevard|chemin|all[ée]e|impasse|"
                           r"place|route|quai|cours|lotissement|r[ée]sidence|square|passage|voie|sentier|hameau|"
                           r"lieu[\s-]dit|cit[ée]|quartier|village|rond[\s-]point)\b|"
                           r"(?i:r|av|bd|bld|bvd|ch|che|imp|pl|rte|all|sq|lot|res|qu|crs)\.?(?=[ \t]+[A-ZÀ-Þ0-9]))"
                           r"[^,;.\n\t]{1,50}"), 0),
    ("ADRESSE", re.compile(r"\b(?i:rue|avenue|boulevard|impasse|chemin|all[ée]e|lotissement|r[ée]sidence|"
                           r"quartier|village|lieu[\s-]dit|cit[ée])[ \t]+(?:(?i:de[ \t]+la|de[ \t]+l['’]|du|des|de|d['’])[ \t]*)?"
                           r"[A-ZÀ-Þ][^,;.\n\t]{1,40}"), 0),
    ("ADRESSE", re.compile(r"(?<!\d)(?:\d{5}|\d{2}\s\d{3})\s+[A-ZÀ-Þ][\wÀ-ÿ'’]*(?:[ \-]+[A-ZÀ-Þ][\wÀ-ÿ'’]*){0,3}"
                           r"(?:\s+(?i:cedex)(?:\s*\d+)?)?"), 0),
    ("ADRESSE", re.compile(r"(?i:\b(?:BP|CS)\s*\d+)"), 0),
]
RE_DATE = re.compile(r"\b\d{1,2}[/.\-]\d{1,2}[/.\-](?:\d{4}|\d{2})\b")
RE_NAISSANCE = re.compile(r"(?i:naiss|\bn[ée]e?\s+le\b)")

# ---------------------------------------------------------------------------
# Structures
# ---------------------------------------------------------------------------

@dataclass
class Mot:
    texte: str
    x0: float
    y0: float
    x1: float
    y1: float
    ligne: tuple


@dataclass
class Ligne:
    mots: list
    texte: str = ""
    debuts: list = field(default_factory=list)

    def __post_init__(self):
        morceaux, pos = [], 0
        for m in self.mots:
            self.debuts.append(pos)
            morceaux.append(m.texte)
            pos += len(m.texte) + 1
        self.texte = " ".join(morceaux)


@dataclass
class Detection:
    debut: int
    fin: int
    categorie: str
    valeur: str
    pseudo: str = ""


# ---------------------------------------------------------------------------
# Table de correspondance
# ---------------------------------------------------------------------------

class Table:
    def __init__(self, chemin: Path, mdp: str | None):
        self.chemin = chemin
        self.mdp = mdp
        self.donnees = {"format": FORMAT, "entites": {}, "documents": {}}
        self.index: dict[str, str] = {}      # "CAT|valeur normalisée" -> pseudo
        self.jetons_noms: dict[str, str] = {}  # mot de nom normalisé -> pseudo PERSONNE
        if chemin.exists():
            self.donnees = charger_json(chemin, mdp)
        for pseudo, e in self.donnees["entites"].items():
            self.index[f"{e['categorie']}|{normaliser(e['categorie'], e['valeur'])}"] = pseudo
            if e["categorie"] == "PERSONNE":
                self._enregistrer_jetons(e["valeur"], pseudo)

    def _enregistrer_jetons(self, valeur: str, pseudo: str):
        for j in re.split(r"[\s\-]+", valeur):
            jn = sans_accents(j).upper()
            if len(jn) >= 3 and jn not in MOTS_VIDES:
                self.jetons_noms.setdefault(jn, pseudo)

    def phrases_connues(self):
        return [(e["categorie"], e["valeur"]) for e in self.donnees["entites"].values()
                if e["categorie"] in ("ORGANISATION", "LIEU", "AUTRE") and len(e["valeur"]) >= 3]

    def pseudo(self, cat: str, valeur: str) -> str:
        cle = f"{cat}|{normaliser(cat, valeur)}"
        if cle in self.index:
            return self.index[cle]
        if cat == "PERSONNE":  # « Abdallah » seul = la personne « Abdallah OUSSENI SOIDIKI » déjà connue
            jetons = [sans_accents(j).upper() for j in re.split(r"[\s\-]+", valeur) if len(j) >= 3]
            connus = {self.jetons_noms.get(j) for j in jetons}
            if jetons and len(connus) == 1 and None not in connus:
                return connus.pop()
        n = 1 + sum(1 for e in self.donnees["entites"].values() if e["categorie"] == cat)
        p = f"{cat}_{n:03d}"
        while p in self.donnees["entites"]:
            n += 1
            p = f"{cat}_{n:03d}"
        self.donnees["entites"][p] = {"categorie": cat, "valeur": valeur.strip()}
        self.index[cle] = p
        if cat == "PERSONNE":
            self._enregistrer_jetons(valeur, p)
        return p

    def enregistrer(self):
        sauver_json(self.chemin, self.donnees, self.mdp)
        if self.mdp:  # une table chiffrée ne doit pas laisser de copie lisible à côté
            self.chemin.with_suffix(".csv").unlink(missing_ok=True)
        else:  # vue lisible, seulement si la table n'est pas chiffrée
            with open(self.chemin.with_suffix(".csv"), "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f, delimiter=";")
                w.writerow(["pseudonyme", "categorie", "valeur_reelle"])
                for p, e in sorted(self.donnees["entites"].items()):
                    w.writerow([p, e["categorie"], e["valeur"]])


def _fernet(mdp: str, sel: bytes):
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=sel, iterations=600_000)
    return Fernet(base64.urlsafe_b64encode(kdf.derive(mdp.encode())))


def sauver_json(chemin: Path, donnees: dict, mdp: str | None):
    brut = json.dumps(donnees, ensure_ascii=False, indent=1).encode("utf-8")
    if mdp:
        sel = os.urandom(16)
        brut = MAGIC_CHIFFRE + base64.b64encode(sel) + b"\n" + _fernet(mdp, sel).encrypt(brut)
    tmp = chemin.with_suffix(chemin.suffix + ".tmp")
    tmp.write_bytes(brut)
    tmp.replace(chemin)


def charger_json(chemin: Path, mdp: str | None) -> dict:
    brut = chemin.read_bytes()
    if brut.startswith(MAGIC_CHIFFRE):
        if not mdp:
            sys.exit(f"La table {chemin} est chiffrée : ajoutez --chiffrer pour saisir le mot de passe.")
        _, sel_b64, jeton = brut.split(b"\n", 2)
        try:
            brut = _fernet(mdp, base64.b64decode(sel_b64)).decrypt(jeton)
        except Exception:
            sys.exit("Mot de passe incorrect.")
    d = json.loads(brut.decode("utf-8"))
    if d.get("format") != FORMAT:
        sys.exit(f"{chemin} n'est pas une table de correspondance valide.")
    return d


def demander_mdp(confirmer: bool) -> str:
    mdp = os.environ.get("PSEUDO_MDP")
    if mdp:
        return mdp
    mdp = getpass.getpass("Mot de passe de la table : ")
    if confirmer and getpass.getpass("Confirmez : ") != mdp:
        sys.exit("Les mots de passe ne correspondent pas.")
    return mdp


# ---------------------------------------------------------------------------
# Lecture des pages
# ---------------------------------------------------------------------------

def image_page(page) -> Image.Image:
    pix = page.get_pixmap(dpi=DPI, alpha=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def mots_page(page, img: Image.Image, forcer_ocr: bool, langue: str) -> list[Mot]:
    if not forcer_ocr:
        ws = page.get_text("words")
        if len(ws) >= 15:  # vraie couche texte : plus fiable que l'OCR
            k = DPI / 72
            return [Mot(w[4], w[0] * k, w[1] * k, w[2] * k, w[3] * k, (w[5], w[6])) for w in ws]
    d = pytesseract.image_to_data(img, lang=langue, config="--psm 3",
                                  output_type=pytesseract.Output.DICT)
    mots = []
    for i, t in enumerate(d["text"]):
        if t and t.strip():
            x, y, w, h = d["left"][i], d["top"][i], d["width"][i], d["height"][i]
            mots.append(Mot(t.strip(), x, y, x + w, y + h,
                            (d["block_num"][i], d["par_num"][i], d["line_num"][i])))
    return mots


def regrouper_lignes(mots: list[Mot]) -> list[Ligne]:
    groupes: dict[tuple, list[Mot]] = {}
    for m in mots:
        groupes.setdefault(m.ligne, []).append(m)
    return [Ligne(sorted(g, key=lambda m: m.x0)) for g in groupes.values()]


# ---------------------------------------------------------------------------
# Détection
# ---------------------------------------------------------------------------

def _nlp():
    if not hasattr(_nlp, "modele"):
        _nlp.modele = None
        try:
            import spacy
            for nom in ("fr_core_news_lg", "fr_core_news_md", "fr_core_news_sm"):
                try:
                    _nlp.modele = spacy.load(nom)
                    break
                except OSError:
                    continue
        except ImportError:
            pass
    return _nlp.modele


def nettoyer_nom(nom: str) -> str:
    garde = []
    for j in nom.split():
        if not garde and sans_accents(j).upper().strip(".:") in MOTS_VIDES:
            return ""
        if sans_accents(j).upper().strip(".:") in MOTS_VIDES:
            break
        garde.append(j)
    return " ".join(garde)


RE_PSEUDO = re.compile(r"\[?\b[A-Z_]+_\d{3}\b\]?")


def detecter_ligne(ligne: Ligne, table: Table, termes: list[tuple[str, str]]) -> list[Detection]:
    return detecter_texte(ligne.texte, table, termes)


def detecter_texte(t: str, table: Table, termes: list[tuple[str, str]]) -> list[Detection]:
    dets: list[Detection] = []

    for cat, motif, g in MOTIFS:
        for m in motif.finditer(t):
            dets.append(Detection(m.start(g), m.end(g), cat, m.group(g)))

    if RE_NAISSANCE.search(t):
        for m in RE_DATE.finditer(t):
            dets.append(Detection(m.start(), m.end(), "DATE_NAISSANCE", m.group()))

    for m in RE_NOM.finditer(t):
        nom = nettoyer_nom(m.group(1))
        if nom and len(nom) >= 2:
            dets.append(Detection(m.start(1), m.start(1) + len(nom), "PERSONNE", nom))

    for m in RE_PRENOM_NOM.finditer(t):  # « Abdallah OUSSENI SOIDIKI », « DUPONT Jean »
        mots = m.group().split()
        if not any(sans_accents(x).upper() in MOTS_VIDES for x in mots):
            dets.append(Detection(m.start(), m.end(), "PERSONNE", m.group()))

    for m in RE_ORGA.finditer(t):  # « Employeur : BOULANGERIE DU MARCHÉ SARL », « la société XYZ »
        dets.append(Detection(m.start(1), m.end(1), "ORGANISATION", m.group(1)))

    for m in RE_LIEU.finditer(t):  # « Fait à Majicavo-Lamir », « né à Paris »
        dets.append(Detection(m.start(1), m.end(1), "LIEU", m.group(1)))

    for ligne in re.finditer(r"[^\n]+", t):  # ligne seule en majuscules : nom d'entreprise
        mots = ligne.group().split()
        if RE_LIGNE_ORGA.match(ligne.group()) and not any(
                sans_accents(x).upper() in MOTS_VIDES or x.isdigit() for x in mots):
            debut = ligne.start() + len(ligne.group()) - len(ligne.group().lstrip())
            dets.append(Detection(debut, debut + len(ligne.group().strip()), "ORGANISATION", ligne.group().strip()))

    for cat, valeur in table.phrases_connues():  # entreprises et lieux déjà repérés, partout
        motif = re.compile(r"(?<!\w)" + r"[\s\-]+".join(re.escape(sans_accents(x)) for x in re.split(r"[\s\-]+", valeur))
                           + r"(?!\w)", re.IGNORECASE)
        for m in motif.finditer(sans_accents(t)):
            dets.append(Detection(m.start(), m.end(), cat, valeur))

    nlp = _nlp()
    if nlp is not None:
        for ent in nlp(t).ents:
            if ent.label_ == "PER" and nettoyer_nom(ent.text) == ent.text and len(ent.text) >= 3:
                dets.append(Detection(ent.start_char, ent.end_char, "PERSONNE", ent.text))

    for cat, terme in termes:  # --noms / --termes : correspondance insensible à la casse et aux accents
        motif = re.compile(r"(?<!\w)" + r"\s+".join(re.escape(sans_accents(x)) for x in terme.split()) + r"(?!\w)",
                           re.IGNORECASE)
        for m in motif.finditer(sans_accents(t)):
            dets.append(Detection(m.start(), m.end(), cat, terme))
    # ne jamais re-pseudonymiser un pseudonyme déjà posé (PERSONNE_001…)
    deja = [(m.start(), m.end()) for m in RE_PSEUDO.finditer(t)]
    return [d for d in dets if all(d.fin <= a or d.debut >= b for a, b in deja)]


def propager_noms(ligne: Ligne, table: Table) -> list[Detection]:
    return propager_noms_texte(ligne.texte, table)


def propager_noms_texte(t: str, table: Table) -> list[Detection]:
    """Masque partout les mots d'un nom déjà repéré (ex. « Dupont » seul en bas de page)."""
    dets = []
    for j in re.finditer(r"[A-Za-zÀ-ÖØ-öø-ÿ'’]+(?:-[A-Za-zÀ-ÖØ-öø-ÿ'’]+)*", t):
        if j.start() and t[j.start() - 1] in "_@.":  # partie d'un pseudonyme ou d'une adresse e-mail
            continue
        p = table.jetons_noms.get(sans_accents(j.group()).upper())
        if p:
            d = Detection(j.start(), j.end(), "PERSONNE", j.group())
            d.pseudo = p
            dets.append(d)
    return dets


def fusionner(dets: list[Detection]) -> list[Detection]:
    """Supprime les chevauchements en gardant la détection la plus longue."""
    dets = sorted(dets, key=lambda d: (-(d.fin - d.debut), d.debut))
    gardees: list[Detection] = []
    for d in dets:
        if all(d.fin <= g.debut or d.debut >= g.fin for g in gardees):
            gardees.append(d)
    return sorted(gardees, key=lambda d: d.debut)


def boites(ligne: Ligne, d: Detection, img_w: int, my: int = 6):
    """Zone à effacer, élargie jusqu'aux mots voisins (les boîtes OCR sont souvent un peu
    trop serrées), et la limite à droite à ne pas dépasser."""
    xs0, ys0, xs1, ys1, avant, apres = [], [], [], [], [0], [img_w]
    for m, debut in zip(ligne.mots, ligne.debuts):
        fin = debut + len(m.texte)
        if fin <= d.debut:
            avant.append(m.x1)
            continue
        if debut >= d.fin:
            apres.append(m.x0)
            continue
        n = max(len(m.texte), 1)
        a, b = max(d.debut, debut) - debut, min(d.fin, fin) - debut
        larg = m.x1 - m.x0
        xs0.append(m.x0 + larg * a / n - (25 if a == 0 else 3))
        xs1.append(m.x0 + larg * b / n + (25 if b == n else 3))
        ys0.append(m.y0)
        ys1.append(m.y1)
    if not xs0:
        return None, img_w
    g, dr = max(avant) + 4, min(apres) - 4
    x0 = int(max(min(xs0), g if g < min(xs0) + 25 else min(xs0)))
    x1 = int(min(max(xs1), dr if dr > max(xs1) - 25 else max(xs1)))
    return (x0, int(min(ys0)) - my, x1, int(max(ys1)) + my), max(int(dr), x1)


# ---------------------------------------------------------------------------
# Rendu
# ---------------------------------------------------------------------------

def police(taille: int):
    for chemin in ("DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                   "arialbd.ttf", "C:/Windows/Fonts/arialbd.ttf", "/Library/Fonts/Arial Bold.ttf",
                   "/System/Library/Fonts/Supplemental/Arial Bold.ttf"):
        try:
            return ImageFont.truetype(chemin, taille)
        except OSError:
            continue
    return ImageFont.load_default(size=taille)


def masquer(img: Image.Image, boite, texte: str, limite: int):
    dessin = ImageDraw.Draw(img)
    x0, y0, x1, y1 = boite
    h = y1 - y0
    taille = max(int(h * 0.6), 10)
    place = max(x1, limite) - x0 - 6  # on peut déborder sur le blanc jusqu'au mot suivant
    f = police(taille)
    while taille > 9 and dessin.textlength(texte, font=f) > place:
        taille -= 1
        f = police(taille)
    # si le pseudonyme reste plus long que la zone, le fond blanc s'élargit pour rester lisible
    x1 = min(max(x1, int(x0 + dessin.textlength(texte, font=f) + 8)), max(x1, limite), img.width)
    dessin.rectangle((x0, y0, x1, y1), fill="white")
    dessin.text((x0 + 3, (y0 + y1) / 2), texte, fill=(20, 20, 140), font=f, anchor="lm")
    return (x0, y0, x1, y1)


def png_b64(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def images_vers_pdf(images: list[Image.Image], sortie: Path):
    doc = pymupdf.open()
    for img in images:
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=88)
        w, h = img.size
        page = doc.new_page(width=w * 72 / DPI, height=h * 72 / DPI)
        page.insert_image(page.rect, stream=buf.getvalue())
    doc.set_metadata({})
    doc.save(sortie, garbage=4, deflate=True)
    doc.close()


def sha256(chemin: Path) -> str:
    return hashlib.sha256(chemin.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# Documents Word (.docx ; .doc, .rtf, .odt convertis via textutil sur Mac)
# ---------------------------------------------------------------------------

EXT_WORD = {".docx", ".doc", ".rtf", ".odt"}
RE_PARTIES_WORD = re.compile(r"/word/(document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml$")


def ouvrir_word(source: Path):
    import docx  # pip install python-docx
    if source.suffix.lower() == ".docx":
        return docx.Document(str(source))
    import shutil, subprocess, tempfile
    if not shutil.which("textutil"):
        raise RuntimeError("ouvrez-le dans Word et enregistrez-le au format .docx, puis recommencez.")
    tmp = Path(tempfile.mkdtemp()) / (source.stem + ".docx")
    subprocess.run(["textutil", "-convert", "docx", "-output", str(tmp), str(source)], check=True,
                   capture_output=True)
    return docx.Document(str(tmp))


def racines_word(document):
    """Toutes les parties XML qui contiennent du texte : corps, en-têtes, pieds, notes, commentaires."""
    from docx.opc.part import XmlPart
    from lxml import etree
    for part in document.part.package.iter_parts():
        if not RE_PARTIES_WORD.search(str(part.partname)):
            continue
        if isinstance(part, XmlPart):
            yield part, part.element, None
        else:  # partie non gérée par python-docx : on la modifie en XML brut
            racine = etree.fromstring(part.blob)
            yield part, racine, lambda p=part, r=racine: setattr(
                p, "_blob", etree.tostring(r, xml_declaration=True, encoding="UTF-8", standalone=True))


def segments_paragraphe(p):
    """Texte d'un paragraphe en morceaux (w:t modifiables, tabulations et sauts en espaces)."""
    from docx.oxml.ns import qn
    W_P = qn("w:p")
    textes = {qn("w:t"), qn("w:delText"), qn("w:instrText")}
    blancs = {qn("w:tab"), qn("w:br"), qn("w:cr")}
    segs, pos = [], 0
    for el in p.iter(*textes, *blancs):
        if next(el.iterancestors(W_P), None) is not p:
            continue  # appartient à un paragraphe imbriqué (zone de texte), traité séparément
        txt = (el.text or "") if el.tag in textes else ("\t" if el.tag == qn("w:tab") else "\n")
        segs.append([el, pos, txt, el.tag in textes])
        pos += len(txt)
    return segs, "".join(x[2] for x in segs)


def remplacer_segments(segs, remplacements):
    """remplacements : [(debut, fin, nouveau)] ; appliqués de la fin vers le début."""
    for debut, fin, nouveau in sorted(remplacements, reverse=True):
        place = False
        for seg in segs:
            el, d, txt, modifiable = seg
            f = d + len(txt)
            if f <= debut or d >= fin or not modifiable:
                continue
            a, b = max(debut, d) - d, min(fin, f) - d
            seg[2] = txt[:a] + ("" if place else nouveau) + txt[b:]
            place = True
            el.text = seg[2]
            el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")


def paragraphes_word(document):
    from docx.oxml.ns import qn
    for part, racine, sauver in racines_word(document):
        yield from ((part, p) for p in racine.iter(qn("w:p")))
        if sauver:
            sauver()


def anonymiser_word(source: Path, table: Table, termes, ignores, dossier: Path, verifier_apres: bool):
    from docx.oxml.ns import qn
    document = ouvrir_word(source)

    # Passe 1 : repérer les noms
    for _, p in paragraphes_word(document):
        for d in detecter_texte(segments_paragraphe(p)[1], table, termes):
            if d.categorie in ("PERSONNE", "ORGANISATION", "LIEU") and normaliser("X", d.valeur) not in ignores:
                table.pseudo(d.categorie, d.valeur)

    # Passe 2 : remplacer dans le texte
    compte: dict[str, int] = {}
    lignes_txt = []
    for part, p in paragraphes_word(document):
        segs, t = segments_paragraphe(p)
        dets = fusionner([d for d in detecter_texte(t, table, termes) + propager_noms_texte(t, table)
                          if normaliser("X", d.valeur) not in ignores])
        rempl = []
        for d in dets:
            d.pseudo = d.pseudo or table.pseudo(d.categorie, d.valeur)
            rempl.append((d.debut, d.fin, f"[{d.pseudo}]"))
            compte[d.pseudo] = compte.get(d.pseudo, 0) + 1
        remplacer_segments(segs, rempl)
        if "document.xml" in str(part.partname):
            lignes_txt.append(segments_paragraphe(p)[1])

    # Auteurs, métadonnées, liens mailto
    for part, racine, sauver in racines_word(document):
        for el in racine.iter():
            for attr in (qn("w:author"), qn("w:initials")):
                if el.get(attr):
                    el.set(attr, "AUTEUR")
        if sauver:
            sauver()
        for rel in list(getattr(part, "rels", {}).values()):
            if rel.is_external and ("@" in rel.target_ref or "mailto" in rel.target_ref.lower()):
                rel._target = "#"
    cp = document.core_properties
    for champ in ("author", "last_modified_by", "title", "subject", "keywords", "comments", "category"):
        setattr(cp, champ, "")
    paquet = document.part.package
    for rid, rel in list(paquet.rels.items()):  # miniature d'aperçu : peut montrer la 1re page d'origine
        if rel.reltype.endswith("/thumbnail"):
            del paquet.rels[rid]
    images = sum(1 for prt in paquet.iter_parts()
                 if prt.content_type.startswith("image/") and "/word/media/" in str(prt.partname))

    sortie = dossier / f"{source.stem}_anonymise.docx"
    document.save(str(sortie))
    (dossier / f"{source.stem}_anonymise.txt").write_text("\n".join(lignes_txt) + "\n", encoding="utf-8")
    table.donnees["documents"][sortie.name] = {"source": source.name, "sha256": sha256(sortie), "type": "word"}

    for p, n in sorted(compte.items()):
        print(f"  {p:<20} {table.donnees['entites'][p]['valeur'][:40]:<42} x{n}")
    print(f"  -> {sortie}")
    if images:
        print(f"  ⚠ ATTENTION, {images} image(s) dans le document (scan, signature, photo) non vérifiée(s) : "
              "regardez-les, ou supprimez-les dans Word.")
    if verifier_apres:
        import docx
        relu = docx.Document(str(sortie))
        texte = "\n".join(segments_paragraphe(p)[1] for _, p in paragraphes_word(relu))
        afficher_fuites(fuites_texte(texte, table), "le document Word", "Vérification du texte")


def depseudonymiser_word(chemin: Path, table: Table, dossier_sortie):
    import docx
    ent = table.donnees["entites"]
    motif = re.compile(r"\[?\b(" + "|".join(sorted(map(re.escape, ent), key=len, reverse=True)) + r")\b\]?")
    document = docx.Document(str(chemin))
    for _, p in paragraphes_word(document):
        segs, t = segments_paragraphe(p)
        remplacer_segments(segs, [(m.start(), m.end(), ent[m.group(1)]["valeur"]) for m in motif.finditer(t)])
    sortie = nom_sortie(chemin, dossier_sortie, ".docx")
    document.save(str(sortie))
    print(f"{chemin.name} -> {sortie}")


# ---------------------------------------------------------------------------
# Commandes
# ---------------------------------------------------------------------------

def lire_termes(texte: str | None) -> list[str]:
    if not texte:
        return []
    if Path(texte).is_file():
        texte = Path(texte).read_text(encoding="utf-8")
    return [x.strip() for x in re.split(r"[;\n]", texte) if x.strip()]


def anonymiser_pdf(source: Path, table: Table, termes, ignores, dossier: Path, args):
    doc = pymupdf.open(source)
    pages_img, pages_lignes, zones, textes = [], [], [], []

    # Passe 1 : lecture + détection directe (enrichit la liste des noms)
    for num, page in enumerate(doc):
        img = image_page(page)
        lignes = regrouper_lignes(mots_page(page, img, args.forcer_ocr, args.langue))
        pages_img.append(img)
        pages_lignes.append(lignes)
        for l in lignes:
            for d in detecter_ligne(l, table, termes):
                if d.categorie in ("PERSONNE", "ORGANISATION", "LIEU") and normaliser("X", d.valeur) not in ignores:
                    table.pseudo(d.categorie, d.valeur)

    # Passe 2 : masquage (détections + propagation des noms connus)
    for num, (img, lignes) in enumerate(zip(pages_img, pages_lignes)):
        original = img.copy()
        texte_page = []
        for l in sorted(lignes, key=lambda l: (l.mots[0].y0, l.mots[0].x0)):
            dets = [d for d in detecter_ligne(l, table, termes) + propager_noms(l, table)
                    if normaliser("X", d.valeur) not in ignores]
            dets = fusionner(dets)
            ligne_txt, curseur = [], 0
            for d in dets:
                d.pseudo = d.pseudo or table.pseudo(d.categorie, d.valeur)
                b, limite = boites(l, d, img.width)
                if b:
                    b = (max(b[0], 0), max(b[1], 0), min(b[2], img.width), min(b[3], img.height))
                    b = masquer(img, b, d.pseudo, limite)
                    zones.append({"page": num, "bbox": list(b), "pseudo": d.pseudo,
                                  "image": png_b64(original.crop(b))})
                ligne_txt.append(l.texte[curseur:d.debut] + f"[{d.pseudo}]")
                curseur = d.fin
            ligne_txt.append(l.texte[curseur:])
            texte_page.append("".join(ligne_txt))
        textes.append(f"--- Page {num + 1} ---\n" + "\n".join(texte_page))
    doc.close()

    pdf_sortie = dossier / f"{source.stem}_anonymise.pdf"
    images_vers_pdf(pages_img, pdf_sortie)
    (dossier / f"{source.stem}_anonymise.txt").write_text("\n\n".join(textes) + "\n", encoding="utf-8")
    table.donnees["documents"][pdf_sortie.name] = {
        "source": source.name, "sha256": sha256(pdf_sortie), "dpi": DPI, "zones": zones}

    compte: dict[str, int] = {}
    for z in zones:
        compte[z["pseudo"]] = compte.get(z["pseudo"], 0) + 1
    for p, n in sorted(compte.items()):
        print(f"  {p:<20} {table.donnees['entites'][p]['valeur'][:40]:<42} x{n}")
    print(f"  -> {pdf_sortie}")

    if not args.sans_verification:
        verifier(pdf_sortie, table, args.langue)


def cmd_anonymiser(args):
    mdp = demander_mdp(confirmer=not Path(args.table).exists()) if args.chiffrer else None
    table = Table(Path(args.table), mdp)
    termes = [("PERSONNE", n) for n in lire_termes(args.noms)] + [("AUTRE", n) for n in lire_termes(args.termes)]
    for _, n in termes:
        if _ == "PERSONNE":
            table.pseudo("PERSONNE", n)
    ignores = {normaliser("X", x) for x in lire_termes(args.ignorer)}
    dossier = Path(args.sortie)
    dossier.mkdir(parents=True, exist_ok=True)
    erreurs = 0

    for source in map(Path, args.fichiers):
        print(f"\n== {source.name}")
        try:
            if source.suffix.lower() in EXT_WORD:
                anonymiser_word(source, table, termes, ignores, dossier, not args.sans_verification)
            else:
                anonymiser_pdf(source, table, termes, ignores, dossier, args)
        except Exception as e:  # un fichier illisible ne doit pas bloquer les autres
            erreurs += 1
            print(f"  ✗ ERREUR sur {source.name} : {e}")

    table.enregistrer()
    print(f"\nTable de correspondance : {table.chemin}" + (" (chiffrée)" if mdp else
          f" + {table.chemin.with_suffix('.csv')}"))
    print("Relisez les documents anonymisés avant de les envoyer. Ne partagez jamais la table.")
    if erreurs:
        sys.exit(2)


def verifier(pdf: Path, table: Table, langue: str):
    """Relit le PDF anonymisé par OCR et signale toute valeur réelle encore lisible."""
    doc = pymupdf.open(pdf)
    lu = " ".join(pytesseract.image_to_string(image_page(p), lang=langue) for p in doc)
    doc.close()
    afficher_fuites(fuites_texte(lu, table), "le PDF anonymisé", "Vérification OCR")


def fuites_texte(lu: str, table: Table) -> list[str]:
    lu = RE_PSEUDO.sub(" ", lu)
    lu_n = sans_accents(lu).upper()
    lu_compact = re.sub(r"[\s.\-]", "", lu_n)
    fuites = []
    for p, e in table.donnees["entites"].items():
        v = normaliser(e["categorie"], e["valeur"])
        if e["categorie"] == "PERSONNE":
            if any(len(j) >= 3 and re.search(rf"\b{re.escape(j)}\b", lu_n) for j in v.split()
                   if j not in MOTS_VIDES):
                fuites.append(f"{p} ({e['valeur']})")
        elif len(v) >= 6 and re.sub(r"[\s.\-]", "", v) in lu_compact:
            fuites.append(f"{p} ({e['valeur']})")
    return fuites


def afficher_fuites(fuites: list[str], ou: str, quoi: str):
    if fuites:
        print(f"  ⚠ ATTENTION, encore lisible dans {ou} : " + ", ".join(fuites))
        print("    Relancez avec --noms / --termes, ou vérifiez à la main.")
    else:
        print(f"  ✓ {quoi} : aucune valeur réelle connue n'est encore lisible.")


EXT_TEXTE = {".txt", ".md", ".csv", ".json", ".html", ".htm"}


def nom_sortie(chemin: Path, dossier, suffixe: str) -> Path:
    nom = chemin.stem.removesuffix("_anonymise") + "_depseudonymise" + suffixe
    sortie = Path(dossier or chemin.parent) / nom
    sortie.parent.mkdir(parents=True, exist_ok=True)
    return sortie


def remplacer_pseudos(texte: str, ent: dict) -> str:
    if not ent:
        return texte
    motif = re.compile(r"\[?\b(" + "|".join(sorted(map(re.escape, ent), key=len, reverse=True)) + r")\b\]?")
    return motif.sub(lambda m: ent[m.group(1)]["valeur"], texte)


def cmd_depseudonymiser(args):
    mdp = demander_mdp(False) if args.chiffrer else None
    table = Table(Path(args.table), mdp)
    docs = table.donnees["documents"]
    for chemin in map(Path, args.fichiers):
        ext = chemin.suffix.lower()
        if ext in EXT_TEXTE:  # texte (par ex. une réponse d'IA) : on remplace les pseudonymes
            sortie = nom_sortie(chemin, args.sortie, chemin.suffix)
            sortie.write_text(remplacer_pseudos(chemin.read_text(encoding="utf-8"), table.donnees["entites"]),
                              encoding="utf-8")
            print(f"{chemin.name} -> {sortie}")
            continue
        if ext == ".docx":  # même un document Word modifié ou écrit ailleurs
            depseudonymiser_word(chemin, table, args.sortie)
            continue
        empreinte = sha256(chemin)
        info = next((d for d in docs.values() if d["sha256"] == empreinte), None) or docs.get(chemin.name)
        if not info or "zones" not in info:
            print(f"{chemin.name} : introuvable dans la table (PDF modifié, ou pseudonymisé avec une autre table).")
            continue
        doc = pymupdf.open(chemin)
        images = []
        for page in doc:
            xref = page.get_images(full=True)[0][0]
            images.append(Image.open(io.BytesIO(doc.extract_image(xref)["image"])).convert("RGB"))
        doc.close()
        for z in info["zones"]:
            morceau = Image.open(io.BytesIO(base64.b64decode(z["image"])))
            images[z["page"]].paste(morceau, tuple(z["bbox"][:2]))
        sortie = nom_sortie(chemin, args.sortie, ".pdf")
        images_vers_pdf(images, sortie)
        print(f"{chemin.name} -> {sortie}")


def cmd_reidentifier(args):
    mdp = demander_mdp(False) if args.chiffrer else None
    table = Table(Path(args.table), mdp)
    ent = table.donnees["entites"]
    motif = re.compile(r"\[?\b(" + "|".join(sorted(map(re.escape, ent), key=len, reverse=True)) + r")\b\]?") \
        if ent else None
    texte = sys.stdin.read() if args.fichier == "-" else Path(args.fichier).read_text(encoding="utf-8")
    resultat = motif.sub(lambda m: ent[m.group(1)]["valeur"], texte) if motif else texte
    if args.fichier == "-" or args.stdout:
        sys.stdout.write(resultat)
    else:
        p = Path(args.fichier)
        sortie = p.with_name(p.stem + "_reidentifie" + p.suffix)
        sortie.write_text(resultat, encoding="utf-8")
        print(f"-> {sortie}")


def cmd_lister(args):
    mdp = demander_mdp(False) if args.chiffrer else None
    table = Table(Path(args.table), mdp)
    for p, e in sorted(table.donnees["entites"].items()):
        print(f"{p:<20} {e['valeur']}")
    print(f"\n{len(table.donnees['entites'])} entités, {len(table.donnees['documents'])} documents.")


def main():
    for flux in (sys.stdout, sys.stderr):  # Windows : éviter les erreurs d'affichage des accents et symboles
        try:
            flux.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Pseudonymisation réversible de documents scannés.",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    sp = ap.add_subparsers(dest="commande", required=True)

    def communs(p):
        p.add_argument("--table", default=TABLE_DEFAUT, help=f"table de correspondance (défaut : {TABLE_DEFAUT})")
        p.add_argument("--chiffrer", action="store_true",
                       help="table chiffrée par mot de passe (demandé, ou variable PSEUDO_MDP)")

    a = sp.add_parser("anonymiser", help="pseudonymiser un ou plusieurs PDF / images")
    a.add_argument("fichiers", nargs="+")
    a.add_argument("--sortie", default="anonymises", help="dossier de sortie (défaut : anonymises)")
    a.add_argument("--noms", help="noms à masquer en plus, séparés par ; (ou un fichier, un par ligne)")
    a.add_argument("--termes", help="autres termes à masquer (employeur, ville…), séparés par ; ou fichier")
    a.add_argument("--ignorer", help="termes à ne pas masquer (faux positifs), séparés par ;")
    a.add_argument("--langue", default="fra", help="langue Tesseract (défaut : fra)")
    a.add_argument("--forcer-ocr", action="store_true", help="ignorer la couche texte du PDF et tout OCRiser")
    a.add_argument("--sans-verification", action="store_true", help="ne pas relire le résultat par OCR")
    communs(a)
    a.set_defaults(func=cmd_anonymiser)

    r = sp.add_parser("depseudonymiser", aliases=["restaurer"],
                      help="remettre les vraies données dans un PDF, un Word ou un texte pseudonymisé")
    r.add_argument("fichiers", nargs="+")
    r.add_argument("--sortie", help="dossier de sortie (défaut : à côté du fichier)")
    communs(r)
    r.set_defaults(func=cmd_depseudonymiser)

    t = sp.add_parser("reidentifier", help="remplacer les pseudonymes par les vraies valeurs dans un texte")
    t.add_argument("fichier", help="fichier texte, ou - pour l'entrée standard")
    t.add_argument("--stdout", action="store_true", help="afficher au lieu d'écrire un fichier")
    communs(t)
    t.set_defaults(func=cmd_reidentifier)

    l = sp.add_parser("lister", help="afficher la table de correspondance")
    communs(l)
    l.set_defaults(func=cmd_lister)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
