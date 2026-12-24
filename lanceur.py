#!/usr/bin/env python3
"""
lanceur.py — point d'entrée « clic droit » de la pseudonymisation (Mac et Windows).

  Mac     : Finder → clic droit → Actions rapides → Pseudonymiser / Dépseudonymiser
  Windows : Explorateur → clic droit → (Afficher plus d'options) → Envoyer vers → Pseudonymiser / Dépseudonymiser

Modes
  lanceur.py <fichiers ou dossiers>            pseudonymise, range dans le dossier miroir daté
  lanceur.py --inverse <fichiers ou dossiers>  dépseudonymise, renvoie le résultat côté documents d'origine
  lanceur.py --cli <commande> [args]           commande « pseudo » (lister, reidentifier, depseudonymiser…)
                                               avec la table et le mot de passe déjà configurés
  lanceur.py --cli presse-papiers              remet les vrais noms dans le texte copié (ex. une réponse d'IA)

Exemple de rangement
    <racine_source>/Clients/Durand/fiche.pdf
 -> <racine_sortie>/Clients/Durand/2026-12-20/fiche_anonymise.pdf (+ .txt)
 -> (retour) <racine_source>/Clients/Durand/fiche_depseudonymise.pdf

Réglages : ~/Pseudonymisation/config.json (créé par l'installeur).
Mot de passe de la table : trousseau du système (keyring : service « pseudonymisation », compte « table » ;
sur Mac, repli sur l'entrée « pseudonymisation » créée par les premières versions de l'installeur).
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

WINDOWS = os.name == "nt"
MAC = sys.platform == "darwin"
DOSSIER_APP = Path.home() / "Pseudonymisation"
CONFIG = DOSSIER_APP / "config.json"
SCRIPT = Path(__file__).resolve().with_name("pseudonymiser.py")
EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".docx", ".doc", ".rtf", ".odt"}
EXTENSIONS_TEXTE = {".txt", ".md", ".csv", ".html", ".htm"}
DEFAUT = {
    "racine_source": "~/Documents",
    "racine_sortie": "~/Documents/Pseudonymisés",
    "table": "~/Pseudonymisation/table_correspondance.json",
    "dossier_par_date": "%Y-%m-%d",
    "chiffrer": True,
    "ouvrir_dossier_a_la_fin": True,
    "termes": "",
}

if MAC:  # l'action rapide démarre avec un PATH minimal : on ajoute Homebrew pour trouver tesseract
    os.environ["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + os.environ.get("PATH", "")


# ---------------------------------------------------------------------------
# Messages à l'écran
# ---------------------------------------------------------------------------

def _osa(script: str):
    if shutil.which("osascript"):
        subprocess.run(["osascript", "-e", script], capture_output=True, text=True)


def _q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def notifier(titre: str, message: str):
    print(f"[{titre}] {message}")
    if MAC:
        _osa(f"display notification {_q(message)} with title {_q(titre)}")


def alerte(titre: str, message: str):
    print(f"[{titre}] {message}")
    if MAC:
        _osa(f"display alert {_q(titre)} message {_q(message)} as warning")
    elif WINDOWS:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, titre, 0x30 | 0x40000)  # avertissement, au premier plan


def ouvrir(dossier: Path):
    if WINDOWS:
        os.startfile(str(dossier))  # type: ignore[attr-defined]
    elif MAC:
        subprocess.run(["open", str(dossier)])


# ---------------------------------------------------------------------------
# Configuration et mot de passe
# ---------------------------------------------------------------------------

def charger_config() -> dict:
    cfg = dict(DEFAUT)
    if CONFIG.exists():
        cfg.update(json.loads(CONFIG.read_text(encoding="utf-8-sig")))
    for cle in ("racine_source", "racine_sortie", "table"):
        cfg[cle] = Path(os.path.expandvars(cfg[cle])).expanduser()
    return cfg


def mot_de_passe() -> str | None:
    if os.environ.get("PSEUDO_MDP"):
        return os.environ["PSEUDO_MDP"]
    try:
        import keyring
        mdp = keyring.get_password("pseudonymisation", "table")
        if mdp:
            return mdp
    except Exception:
        pass
    if MAC and shutil.which("security"):  # installations Mac antérieures
        r = subprocess.run(["security", "find-generic-password", "-s", "pseudonymisation", "-w"],
                           capture_output=True, text=True)
        if r.returncode == 0:
            return r.stdout.rstrip("\n")
    return None


def env_et_args(cfg: dict):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    args = ["--table", str(cfg["table"])]
    if cfg["chiffrer"]:
        mdp = mot_de_passe()
        if not mdp:
            alerte("Pseudonymisation", "Mot de passe introuvable dans le trousseau. Relancez l'installeur.")
            return None, None
        env["PSEUDO_MDP"] = mdp
        args.append("--chiffrer")
    return env, args


def lancer(cmd: list[str], env: dict):
    return subprocess.run([sys.executable, str(SCRIPT), *cmd], capture_output=True, env=env,
                          encoding="utf-8", errors="replace",
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


# ---------------------------------------------------------------------------
# Fichiers et dossiers
# ---------------------------------------------------------------------------

def lister_fichiers(chemins: list[str], exclure: Path | None, extensions: set[str]) -> list[Path]:
    fichiers = []
    for c in map(Path, chemins):
        if c.is_dir():
            fichiers += [f for f in sorted(c.rglob("*")) if f.is_file()]
        elif c.is_file():
            fichiers.append(c)
    return [f for f in fichiers
            if f.suffix.lower() in extensions and not f.name.startswith((".", "~$"))
            and (exclure is None or exclure not in f.resolve().parents)]


def dossier_aller(f: Path, cfg: dict, date: str) -> Path:
    try:
        relatif = f.resolve().parent.relative_to(cfg["racine_source"].resolve())
    except ValueError:  # fichier hors de la racine : on garde juste le nom de son dossier
        relatif = Path(f.parent.name)
    cible = cfg["racine_sortie"] / relatif
    return cible / date if date else cible


def dossier_retour(f: Path, cfg: dict) -> Path:
    """Dossier d'origine correspondant à un fichier du dossier pseudonymisé (sinon : à côté du fichier)."""
    try:
        relatif = f.resolve().parent.relative_to(cfg["racine_sortie"].resolve())
    except ValueError:
        return f.parent
    if cfg["dossier_par_date"] and relatif.parts:
        try:  # on retire le sous-dossier daté
            dt.datetime.strptime(relatif.name, cfg["dossier_par_date"])
            relatif = relatif.parent
        except ValueError:
            pass
    return cfg["racine_source"] / relatif


# ---------------------------------------------------------------------------
# Modes
# ---------------------------------------------------------------------------

RE_LIGNE_TABLEAU = re.compile(r"^\s+([A-Z][A-Z_]*_\d{3})\s")


def empreinte(texte: str) -> str:
    import hashlib
    return hashlib.sha256(texte.strip().encode("utf-8")).hexdigest()[:8]


def sans_valeurs(texte: str) -> str:
    """Garde seulement des lignes sûres de la sortie de pseudonymiser.py : ni vraies valeurs,
    ni noms de fichiers ou de dossiers (ils contiennent souvent le nom d'une personne)."""
    gardees = []
    for ligne in texte.splitlines():
        m = RE_LIGNE_TABLEAU.match(ligne)
        nette = ligne.strip()
        if m:  # « PERSONNE_001   Abdallah OUSSENI…   x3 » -> seulement l'étiquette
            gardees.append("  " + m.group(1))
        elif "encore lisible dans" in ligne:  # « ⚠ … encore lisible dans … : PERSONNE_001 (valeur) »
            gardees.append(ligne.split(":", 1)[0])
        elif nette.startswith("=="):  # nom du fichier source -> empreinte
            gardees.append(f"== document #{empreinte(nette[2:])}")
        elif nette.startswith("->"):  # chemin de sortie -> seulement l'extension
            gardees.append(f"  -> fichier créé ({Path(nette[2:].strip()).suffix})")
        elif nette.startswith("✗"):  # le message peut citer un nom de fichier
            gardees.append("  ✗ erreur sur ce document (détail affiché à l'écran)")
        elif nette.startswith(("✓", "⚠")):
            gardees.append(ligne)
        elif nette.startswith("Table de correspondance"):
            gardees.append("Table de correspondance enregistrée")
    return "\n".join(gardees) + "\n"


def aller(chemins: list[str]):
    cfg = charger_config()
    date = dt.date.today().strftime(cfg["dossier_par_date"]) if cfg["dossier_par_date"] else ""
    fichiers = lister_fichiers(chemins, cfg["racine_sortie"].resolve(), EXTENSIONS)
    if not fichiers:
        alerte("Pseudonymisation", "Aucun PDF, image ou document Word à traiter dans la sélection.")
        return
    env, args_communs = env_et_args(cfg)
    if env is None:
        return
    if cfg.get("termes"):
        args_communs += ["--termes", cfg["termes"]]

    groupes: dict[Path, list[Path]] = {}
    for f in fichiers:
        groupes.setdefault(dossier_aller(f, cfg, date), []).append(f)

    cfg["table"].parent.mkdir(parents=True, exist_ok=True)
    cfg["racine_sortie"].mkdir(parents=True, exist_ok=True)
    journal = DOSSIER_APP / "journal.log"  # jamais dans racine_sortie : ce dossier est destiné à l'IA
    DOSSIER_APP.mkdir(parents=True, exist_ok=True)
    fuites, erreurs, ok = [], [], 0
    notifier("Pseudonymisation", f"{len(fichiers)} fichier(s) en cours…")

    with open(journal, "a", encoding="utf-8") as log:
        for cible, lot in groupes.items():
            r = lancer(["anonymiser", *map(str, lot), "--sortie", str(cible), *args_communs], env)
            log.write(f"\n### {dt.datetime.now():%Y-%m-%d %H:%M}\n{sans_valeurs(r.stdout)}"
                      + ("  (messages techniques non journalisés)\n" if r.stderr.strip() else ""))
            courant = ""
            for ligne in r.stdout.splitlines():
                if ligne.startswith("== "):
                    courant = ligne[3:]
                elif "⚠" in ligne:
                    fuites.append(f"{courant} : {ligne.split(':', 1)[-1].strip()}")
                elif "✗" in ligne:
                    erreurs.append(ligne.strip(" ✗"))
                elif ligne.strip().startswith("-> "):
                    ok += 1
            if r.returncode not in (0, 2):
                erreurs.append(f"{', '.join(f.name for f in lot)} : {(r.stderr or r.stdout).strip()[-300:]}")

    if ok and cfg.get("ouvrir_dossier_a_la_fin"):
        ouvrir(next(iter(groupes)) if len(groupes) == 1 else cfg["racine_sortie"])
    if erreurs:
        alerte("Pseudonymisation : erreurs", "\n\n".join(erreurs) + f"\n\nDétails : {journal}")
    if fuites:
        alerte("À vérifier avant d'envoyer",
               "Encore lisible après pseudonymisation :\n\n" + "\n".join(fuites) +
               f"\n\nAjoutez ces termes dans « termes » de {CONFIG}, puis relancez.")
    if ok:
        notifier("Pseudonymisation terminée", f"{ok} fichier(s) → {cfg['racine_sortie'].name}. Pensez à relire.")


def inverse(chemins: list[str]):
    cfg = charger_config()
    fichiers = lister_fichiers(chemins, None, EXTENSIONS | EXTENSIONS_TEXTE)
    if not fichiers:
        alerte("Dépseudonymisation", "Aucun PDF, document Word ou texte dans la sélection.")
        return
    if not cfg["table"].exists():
        alerte("Dépseudonymisation", f"Table de correspondance introuvable : {cfg['table']}")
        return
    env, args_communs = env_et_args(cfg)
    if env is None:
        return
    groupes: dict[Path, list[Path]] = {}
    for f in fichiers:
        groupes.setdefault(dossier_retour(f, cfg), []).append(f)
    ok, problemes = [], []
    for cible, lot in groupes.items():
        r = lancer(["depseudonymiser", *map(str, lot), "--sortie", str(cible), *args_communs], env)
        for ligne in r.stdout.splitlines():
            if ligne.strip():
                (ok if " -> " in ligne else problemes).append(ligne)
        if r.returncode != 0:
            problemes.append((r.stderr or r.stdout).strip()[-300:])
    if problemes:
        alerte("Dépseudonymisation", "\n".join(problemes))
    if ok:
        if cfg.get("ouvrir_dossier_a_la_fin"):
            ouvrir(next(iter(groupes)))
        notifier("Dépseudonymisation terminée",
                 f"{len(ok)} fichier(s) avec les vraies données, rangé(s) côté documents d'origine.")


def cli(args: list[str]):
    """Commande « pseudo » : la table et le mot de passe configurés sont ajoutés automatiquement."""
    cfg = charger_config()
    env, args_communs = env_et_args(cfg)
    if env is None:
        sys.exit(1)
    if args[:1] == ["presse-papiers"]:
        import pyperclip
        texte = pyperclip.paste()
        r = subprocess.run([sys.executable, str(SCRIPT), "reidentifier", "-", *args_communs], input=texte,
                           capture_output=True, env=env, encoding="utf-8", errors="replace",
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode != 0:
            alerte("Dépseudonymisation", r.stderr.strip()[-500:] or "Échec.")
            sys.exit(1)
        pyperclip.copy(r.stdout)
        notifier("Presse-papiers dépseudonymisé", "Les vrais noms sont dans le presse-papiers : collez-les.")
        if WINDOWS and not sys.stdout:  # lancé par un raccourci, sans fenêtre : petit message de confirmation
            alerte("Presse-papiers dépseudonymisé", "Les vrais noms sont dans le presse-papiers : collez-les.")
        return
    if not args or args[0] in ("-h", "--help"):
        args = ["--help"]
        args_communs = []
    r = subprocess.run([sys.executable, str(SCRIPT), *args, *args_communs], env=env)
    sys.exit(r.returncode)


def main():
    if sys.argv[1:2] == ["--cli"]:
        return cli(sys.argv[2:])
    try:
        if sys.argv[1:2] == ["--inverse"]:
            return inverse(sys.argv[2:])
        return aller(sys.argv[1:])
    except Exception:  # lancé par un clic droit : pas de console, on journalise et on prévient
        import traceback
        DOSSIER_APP.mkdir(parents=True, exist_ok=True)
        with open(DOSSIER_APP / "erreurs.log", "a", encoding="utf-8") as f:
            f.write(f"\n### {dt.datetime.now():%Y-%m-%d %H:%M}\n{traceback.format_exc()}")
        alerte("Pseudonymisation : erreur inattendue", f"Détails dans {DOSSIER_APP / 'erreurs.log'}")


if __name__ == "__main__":
    main()
