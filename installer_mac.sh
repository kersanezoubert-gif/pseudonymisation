#!/bin/bash
# installer_mac.sh — installe la pseudonymisation sur macOS (Apple Silicon ou Intel).
# Usage : ouvrez le Terminal dans ce dossier et lancez :  bash installer_mac.sh
# Réinstallable à volonté : garde les réglages, le mot de passe et la table existants.
set -euo pipefail

ICI="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/Pseudonymisation"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

echo "== 1/6 Outils Apple et Homebrew"
if ! xcode-select -p >/dev/null 2>&1; then
  xcode-select --install || true
  echo "Une fenêtre d'installation des outils Apple s'est ouverte : terminez-la, puis relancez ce script."
  exit 1
fi
if ! command -v brew >/dev/null; then
  echo "Installation de Homebrew (votre mot de passe de session Mac sera demandé)…"
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
  eval "$(/opt/homebrew/bin/brew shellenv 2>/dev/null || /usr/local/bin/brew shellenv)"
  grep -q 'brew shellenv' ~/.zprofile 2>/dev/null || echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> ~/.zprofile
fi

echo "== 2/6 Tesseract (lecture des scans) et français"
command -v tesseract >/dev/null || brew install tesseract
tesseract --list-langs 2>/dev/null | grep -qx fra || brew install tesseract-lang

echo "== 3/6 Bibliothèques Python (dans $APP/venv)"
mkdir -p "$APP"
cp "$ICI/pseudonymiser.py" "$ICI/lanceur.py" "$ICI/installation.py" "$ICI/requirements.txt" "$APP/"
rm -f "$APP/pseudonymiser_finder.py"   # ancien nom du lanceur
[ -x "$APP/venv/bin/python" ] || python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install -q --upgrade pip
"$APP/venv/bin/pip" install -q -r "$APP/requirements.txt"

echo "== 4/6 Réglages"
"$APP/venv/bin/python" "$APP/installation.py" config

echo "== 5/6 Mot de passe de la table (rangé dans le trousseau macOS)"
"$APP/venv/bin/python" "$APP/installation.py" mot-de-passe

echo "== 6/6 Actions rapides Finder et commande « pseudo »"
"$APP/venv/bin/python" - <<'EOF'
import plistlib, uuid
from pathlib import Path

def action_rapide(titre: str, option: str):
  wf = Path.home() / f"Library/Services/{titre}.workflow/Contents"
  wf.mkdir(parents=True, exist_ok=True)
  commande = ('"$HOME/Pseudonymisation/venv/bin/python" '
              f'"$HOME/Pseudonymisation/lanceur.py" {option}"$@" '
              '>> "$HOME/Pseudonymisation/action_rapide.log" 2>&1')

  plistlib.dump({
      "NSServices": [{
          "NSMenuItem": {"default": titre},
          "NSMessage": "runWorkflowAsService",
          "NSRequiredContext": {"NSApplicationIdentifier": "com.apple.finder"},
          "NSSendFileTypes": ["public.item"],
      }]
  }, open(wf / "Info.plist", "wb"))

  u = lambda: str(uuid.uuid4()).upper()
  action = {
      "AMAccepts": {"Container": "List", "Optional": True, "Types": ["com.apple.cocoa.string"]},
      "AMActionVersion": "2.0.3",
      "AMApplication": ["Automator"],
      "AMParameterProperties": {k: {} for k in
                                ["COMMAND_STRING", "CheckedForUserDefaultShell", "inputMethod", "shell", "source"]},
      "AMProvides": {"Container": "List", "Types": ["com.apple.cocoa.string"]},
      "ActionBundlePath": "/System/Library/Automator/Run Shell Script.action",
      "ActionName": "Run Shell Script",
      "ActionParameters": {"COMMAND_STRING": commande, "CheckedForUserDefaultShell": True,
                           "inputMethod": 1, "shell": "/bin/bash", "source": ""},
      "BundleIdentifier": "com.apple.RunShellScript",
      "CFBundleVersion": "2.0.3",
      "CanShowSelectedItemsWhenRun": False,
      "CanShowWhenRun": True,
      "Category": ["AMCategoryUtilities"],
      "Class Name": "RunShellScriptAction",
      "InputUUID": u(), "OutputUUID": u(), "UUID": u(),
      "Keywords": ["Shell", "Script", "Command", "Run", "Unix"],
      "UnlocalizedApplications": ["Automator"],
      "arguments": {}, "isViewVisible": 1, "location": "309.000000:253.000000",
      "nibPath": "/System/Library/Automator/Run Shell Script.action/Contents/Resources/Base.lproj/main.nib",
  }
  plistlib.dump({
      "AMApplicationBuild": "523", "AMApplicationVersion": "2.10", "AMDocumentVersion": "2",
      "actions": [{"action": action}],
      "connectors": {},
      "workflowMetaData": {
          "applicationBundleIDsByPath": {}, "applicationPaths": [],
          "inputTypeIdentifier": "com.apple.Automator.fileSystemObject",
          "outputTypeIdentifier": "com.apple.Automator.nothing",
          "presentationMode": 15, "processesInput": 0,
          "serviceInputTypeIdentifier": "com.apple.Automator.fileSystemObject",
          "serviceOutputTypeIdentifier": "com.apple.Automator.nothing",
          "serviceProcessesInput": 0,
          "workflowTypeIdentifier": "com.apple.Automator.servicesMenu",
      },
  }, open(wf / "document.wflow", "wb"))
  print(f"   -> ~/Library/Services/{titre}.workflow")

action_rapide("Pseudonymiser", "")
action_rapide("Dépseudonymiser", "--inverse ")
EOF
/System/Library/CoreServices/pbs -flush >/dev/null 2>&1 || true

if ! grep -q "# pseudonymisation-cli" ~/.zprofile 2>/dev/null; then
  cat >> ~/.zprofile <<'EOF'
# pseudonymisation-cli
pseudo() { "$HOME/Pseudonymisation/venv/bin/python" "$HOME/Pseudonymisation/lanceur.py" --cli "$@"; }
EOF
fi

echo "== Test final"
"$APP/venv/bin/python" "$APP/installation.py" test

echo
echo "Terminé. Dans le Finder : clic droit sur un fichier ou un dossier → Actions rapides →"
echo "  « Pseudonymiser »   : crée la version sans données personnelles"
echo "  « Dépseudonymiser » : remet les vraies données (PDF, Word ou texte), côté documents d'origine"
echo "Dans un nouveau Terminal : pseudo presse-papiers | pseudo lister | pseudo depseudonymiser <fichier>"
echo "Si les actions n'apparaissent pas : Réglages Système → Général → Éléments de connexion et extensions"
echo "→ Finder (ou « Actions rapides ») → cochez « Pseudonymiser » et « Dépseudonymiser »."
