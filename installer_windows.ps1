# installer_windows.ps1 — installe la pseudonymisation sur Windows 10/11.
# Lancement le plus simple : double-cliquer sur « Installer-Windows.bat » (dans le même dossier).
# Réinstallable à volonté : garde les réglages, le mot de passe et la table existants.

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # sinon les téléchargements sont très lents sous PowerShell 5
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Ici = Split-Path -Parent $MyInvocation.MyCommand.Path
$App = Join-Path $env:USERPROFILE "Pseudonymisation"
New-Item -ItemType Directory -Force -Path $App | Out-Null

function Titre($t) { Write-Host "`n== $t" -ForegroundColor Cyan }
function Stop-Erreur($t) { Write-Host "`n$t" -ForegroundColor Red; Read-Host "Appuyez sur Entrée pour fermer"; exit 1 }
function A-Winget { return [bool](Get-Command winget -ErrorAction SilentlyContinue) }

# ---------------------------------------------------------------- 1. Python
Titre "1/7 Python"
function Trouver-Python {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        try { $p = (& py -3 -c "import sys; print(sys.executable)" 2>$null); if ($LASTEXITCODE -eq 0 -and $p) { return $p.Trim() } } catch {}
    }
    foreach ($v in "313", "312", "311", "310") {
        $c = Join-Path $env:LOCALAPPDATA "Programs\Python\Python$v\python.exe"
        if (Test-Path $c) { return $c }
    }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -notlike "*WindowsApps*") { return $cmd.Source }
    return $null
}
$Python = Trouver-Python
if (-not $Python) {
    if (-not (A-Winget)) { Stop-Erreur "Python est absent et winget n'est pas disponible. Installez Python depuis https://www.python.org/downloads/ (cochez « Add python.exe to PATH »), puis relancez." }
    Write-Host "   Installation de Python 3.12…"
    winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
    $Python = Trouver-Python
    if (-not $Python) { Stop-Erreur "Python n'a pas été trouvé après l'installation. Fermez cette fenêtre et relancez l'installeur." }
}
Write-Host "   $Python"

# ---------------------------------------------------------------- 2. Tesseract
Titre "2/7 Tesseract (lecture des scans)"
function Trouver-Tesseract {
    foreach ($c in "$env:ProgramFiles\Tesseract-OCR\tesseract.exe", "$env:LOCALAPPDATA\Programs\Tesseract-OCR\tesseract.exe") {
        if (Test-Path $c) { return $c }
    }
    $cmd = Get-Command tesseract -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    return $null
}
$Tess = Trouver-Tesseract
if (-not $Tess) {
    if (-not (A-Winget)) { Stop-Erreur "Tesseract est absent et winget n'est pas disponible. Installez-le depuis https://github.com/UB-Mannheim/tesseract/wiki puis relancez." }
    Write-Host "   Installation de Tesseract (Windows va demander l'autorisation : acceptez)…"
    winget install -e --id UB-Mannheim.TesseractOCR --accept-package-agreements --accept-source-agreements
    $Tess = Trouver-Tesseract
    if (-not $Tess) { Stop-Erreur "Tesseract n'a pas été trouvé après l'installation." }
}
Write-Host "   $Tess"

# ---------------------------------------------------------------- 3. Français pour Tesseract
Titre "3/7 Langue française pour Tesseract"
$Td = Join-Path $App "tessdata"
New-Item -ItemType Directory -Force -Path $Td | Out-Null
$TdSys = Join-Path (Split-Path $Tess) "tessdata"
foreach ($l in "eng", "osd", "fra") {
    $dest = Join-Path $Td "$l.traineddata"
    if (Test-Path $dest) { continue }
    $sys = Join-Path $TdSys "$l.traineddata"
    if (Test-Path $sys) { Copy-Item $sys $dest; continue }
    Write-Host "   Téléchargement de $l.traineddata…"
    Invoke-WebRequest "https://github.com/tesseract-ocr/tessdata_fast/raw/main/$l.traineddata" -OutFile $dest
}
Write-Host "   $Td"

# ---------------------------------------------------------------- 4. Environnement Python
Titre "4/7 Bibliothèques Python (dans $App\venv)"
foreach ($f in "pseudonymiser.py", "lanceur.py", "installation.py", "requirements.txt") {
    Copy-Item (Join-Path $Ici $f) (Join-Path $App $f) -Force
}
$VPy = Join-Path $App "venv\Scripts\python.exe"
if (-not (Test-Path $VPy)) { & $Python -m venv (Join-Path $App "venv") }
& $VPy -m pip install -q --upgrade pip
& $VPy -m pip install -q -r (Join-Path $App "requirements.txt")
if ($LASTEXITCODE -ne 0) { Stop-Erreur "L'installation des bibliothèques Python a échoué." }

# ---------------------------------------------------------------- 5. Réglages et mot de passe
Titre "5/7 Réglages"
& $VPy (Join-Path $App "installation.py") config
Titre "6/7 Mot de passe de la table (rangé dans le Gestionnaire d'identification Windows)"
& $VPy (Join-Path $App "installation.py") mot-de-passe
if ($LASTEXITCODE -ne 0) { Stop-Erreur "Le mot de passe n'a pas pu être enregistré." }

# ---------------------------------------------------------------- 7. Raccourcis
Titre "7/7 Clic droit « Envoyer vers », commande « pseudo » et raccourci presse-papiers"
$VPyw = Join-Path $App "venv\Scripts\pythonw.exe"
$Lanceur = Join-Path $App "lanceur.py"
$Ws = New-Object -ComObject WScript.Shell
function Raccourci($chemin, $arguments, $icone) {
    $l = $Ws.CreateShortcut($chemin)
    $l.TargetPath = $VPyw
    $l.Arguments = "`"$Lanceur`" $arguments"
    $l.WorkingDirectory = $App
    $l.IconLocation = $icone
    $l.Save()
}
$SendTo = [Environment]::GetFolderPath("SendTo")
Raccourci (Join-Path $SendTo "Pseudonymiser.lnk") "" "shell32.dll,47"
Raccourci (Join-Path $SendTo "Dépseudonymiser.lnk") "--inverse" "shell32.dll,44"
Raccourci (Join-Path ([Environment]::GetFolderPath("Desktop")) "Dépseudonymiser le presse-papiers.lnk") "--cli presse-papiers" "shell32.dll,260"

# commande « pseudo » dans un terminal
Set-Content -Path (Join-Path $App "pseudo.cmd") -Encoding ASCII -Value "@echo off`r`n`"%USERPROFILE%\Pseudonymisation\venv\Scripts\python.exe`" `"%USERPROFILE%\Pseudonymisation\lanceur.py`" --cli %*"
$PathUser = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not $PathUser) { $PathUser = "" }
if (($PathUser -split ";") -notcontains $App) {
    [Environment]::SetEnvironmentVariable("Path", ($PathUser.TrimEnd(";") + ";" + $App).TrimStart(";"), "User")
}

# ---------------------------------------------------------------- Test
Titre "Test final"
& $VPy (Join-Path $App "installation.py") test

Write-Host "`nTerminé." -ForegroundColor Green
Write-Host "  Clic droit sur un fichier ou un dossier → (Afficher plus d'options) → Envoyer vers →"
Write-Host "    « Pseudonymiser »   : crée la version sans données personnelles"
Write-Host "    « Dépseudonymiser » : remet les vraies données (PDF, Word ou texte), côté documents d'origine"
Write-Host "  Sur le Bureau : « Dépseudonymiser le presse-papiers » (copiez une réponse d'IA, double-cliquez, collez)."
Write-Host "  Dans un nouveau terminal : pseudo lister | pseudo depseudonymiser <fichier> | pseudo --help"
Read-Host "`nAppuyez sur Entrée pour fermer"
