# Passation — outil de pseudonymisation (pour un assistant qui reprend le projet)

Lis ce fichier en entier avant de toucher au code. Il résume une longue conversation avec l'utilisateur.

## L'utilisateur et son besoin

- Francophone (France / Mayotte). Réponds en français, phrases courtes, une étape à la fois quand il
  installe quelque chose : il exécute, il colle le résultat, tu passes à l'étape suivante.
- À l'aise avec le Terminal mais pas développeur : donne des commandes prêtes à coller, jamais du
  code à modifier à la main.
- Besoin : envoyer des documents RH/administratifs (fiches de paie scannées, promesses d'embauche,
  contrats Word…) à une IA **sans données personnelles**, puis remettre les vraies données dans les
  réponses. Il veut installer l'outil facilement sur plusieurs machines (Mac et Windows) et le
  distribuer à d'autres personnes.
- Il juge sur des cas réels : la v1 a raté un nom seul sur une ligne et pris « Veuillez » pour un nom
  (« ça ne va pas du tout »). Teste toujours sur un document qui ressemble au sien avant de livrer.

## Fichiers

| Fichier | Rôle |
|---|---|
| `pseudonymiser.py` | Cœur. CLI : `anonymiser`, `depseudonymiser` (alias `restaurer`), `reidentifier`, `lister`. |
| `lanceur.py` | Point d'entrée du clic droit (Mac et Windows) et de la commande `pseudo` (`--cli`). Journal filtré (`sans_valeurs`) dans `~/Pseudonymisation/journal.log`. Lit `~/Pseudonymisation/config.json`, le mot de passe dans le trousseau (`keyring`, service `pseudonymisation`, compte `table` ; repli Mac `security -s pseudonymisation`). |
| `installation.py` | Étapes communes aux installeurs : `config`, `mot-de-passe`, `test`. |
| `installer_mac.sh` | Homebrew, Tesseract + `tesseract-lang`, venv, 2 Actions rapides Finder (fichiers `.workflow` générés en plist), fonction `pseudo` dans `~/.zprofile`. |
| `installer_windows.ps1` + `Installer-Windows.bat` | winget (Python 3.12, UB-Mannheim.TesseractOCR), `fra.traineddata` (tessdata_fast) dans `%USERPROFILE%\Pseudonymisation\tessdata`, venv, raccourcis « Envoyer vers », raccourci Bureau presse-papiers, `pseudo.cmd` dans le PATH utilisateur. Le `.ps1` **doit rester en UTF-8 avec BOM** (sinon PowerShell 5 casse les accents). |
| `tests/generer_exemples.py`, `tests/test_regression.py` | Exemples 100 % fictifs + tests d'aller-retour. **À lancer après chaque modification.** |

Installation sur une machine : tout est copié dans `~/Pseudonymisation/` (venv, scripts, config,
table chiffrée `table_correspondance.json`, `tessdata` sous Windows, journaux `journal.log` et `erreurs.log`).
Rien d'autre que les fichiers `_anonymise.*` ne doit être écrit dans `racine_sortie`.

## Fonctionnement

- **PDF / images** : rendu des pages à 300 dpi ; mots + positions via la couche texte du PDF si elle
  existe, sinon OCR Tesseract (`fra`). Les zones détectées sont effacées et l'étiquette est écrite à
  la place. Le PDF produit est **une image pure** (aucune couche texte cachée, métadonnées vidées).
  Les morceaux d'image d'origine sont stockés (PNG base64) dans la table pour restaurer à l'identique.
  Après coup, une relecture OCR signale toute valeur réelle encore lisible (`⚠`).
- **Word** : modification directe du XML (corps, tableaux, en-têtes/pieds, notes, commentaires,
  zones de texte, texte barré des révisions, codes de champ), même quand un nom est coupé entre
  plusieurs « runs » de mise en forme. Auteurs, propriétés du document, liens `mailto:` et miniature
  d'aperçu effacés. `.doc/.rtf/.odt` convertis via `textutil` (Mac seulement ; sous Windows : message
  demandant d'enregistrer en .docx). Images internes non lues → avertissement.
- **Deux passes** : la 1re repère personnes / organisations / lieux pour enrichir la table, la 2e
  remplace partout (un nom repéré une fois est masqué même seul ailleurs : « Bon pour accord, Dupont »).
- **Table** : JSON `{format, entites: {PSEUDO: {categorie, valeur}}, documents: {nom_sortie: {source,
  sha256, zones|type}}}`, chiffrée Fernet + PBKDF2 (600 000 itérations) quand `--chiffrer`. Une seule
  table par machine → étiquettes stables entre documents. Sans chiffrement, un `.csv` lisible est
  écrit à côté (supprimé dès que la table est chiffrée).
- **Rangement** (`lanceur.py`) : aller → `racine_sortie/<chemin relatif>/<AAAA-MM-JJ>/x_anonymise.*` ;
  retour → `racine_source/<chemin relatif>/x_depseudonymise.*`. Le dossier pseudonymisé ne reçoit
  jamais de données réelles.

## Règles de détection (dans `pseudonymiser.py`)

`MOTIFS` (NIR, IBAN, BIC, e-mail, téléphone, SIRET/SIREN, matricule, adresses dont abréviations
« r », « av », « bd »… et voies sans numéro, code postal + ville), `RE_NOM` (après civilité ou
libellé « Nom : », « Salarié : »…, **jamais à travers un retour à la ligne**), `RE_PRENOM_NOM`
(« Abdallah OUSSENI SOIDIKI », « DUPONT Jean »), `RE_LIEU` (« Fait à », « né à »…), `RE_ORGA`
(« Employeur : », « la société … »), ligne seule en majuscules = organisation, `MOTS_VIDES` (mots
courants, sigles, mois : jamais des noms). spaCy (`fr_core_news_*`) utilisé s'il est installé (optionnel).

Comportements connus et assumés :
- « Monsieur Abdallah » est rattaché à la personne « Abdallah OUSSENI SOIDIKI » déjà connue ; au
  retour il redevient le nom complet.
- Un mot isolé en majuscules qui n'est pas un nom (ex. « SMIC ») doit être ajouté à `MOTS_VIDES` s'il
  pose problème. Un faux négatif se règle via `"termes"` dans `config.json`.

## Choix validés par l'utilisateur (ne pas revenir dessus sans lui demander)

- Le chemin inverse s'appelle **« Dépseudonymiser »** (il a refusé « restaurer »).
- Clic droit (Finder / Envoyer vers) + dossier miroir avec sous-dossier daté.
- Table chiffrée, mot de passe dans le trousseau du système.
- Word reste en Word (modifiable), PDF devient PDF image.

## État au 24/12/2026

- Mac de l'utilisateur : une version antérieure est installée et utilisée (lanceur nommé
  `pseudonymiser_finder.py`). Relancer `installer_mac.sh` de ce dossier la met à jour (migration
  prévue : ancien lanceur supprimé, mot de passe `security` repris dans `keyring`, Actions rapides
  régénérées). La génération des `.workflow` n'a pas pu être testée sur un vrai Mac par l'assistant ;
  l'utilisateur a confirmé que le clic droit « Pseudonymiser » fonctionnait.
- Windows : installeur écrit, syntaxe vérifiée (parseur PowerShell 7), **jamais exécuté sur un vrai
  Windows**. Première installation en cours sur un PC de l'utilisateur. Points à surveiller : winget
  absent, Tesseract installé ailleurs que `C:\Program Files\Tesseract-OCR`, antivirus sur `pythonw`,
  Windows 11 qui cache « Envoyer vers » derrière « Afficher plus d'options ».
- **Correctif de sécurité (24/12/2026)** : `lanceur.py` écrivait `journal.log` dans `racine_sortie`
  (le dossier destiné à l'IA) avec la sortie complète de `pseudonymiser.py`, donc avec les vraies
  valeurs (noms, NIR, adresses…). Le journal est maintenant dans `~/Pseudonymisation/journal.log`
  et passe par `sans_valeurs()` : étiquettes seulement, noms de fichiers et chemins remplacés par
  une empreinte ou l'extension, stderr non journalisé (les erreurs restent dans l'alerte à l'écran
  et `erreurs.log`). Test ajouté
  (`test_lanceur_journal`). **Sur chaque machine déjà installée, dont le Mac de l'utilisateur** :
  relancer l'installeur, puis supprimer l'ancien `journal.log` du dossier pseudonymisé
  (`~/Documents/Pseudonymisés/journal.log` par défaut, ou `racine_sortie` de `config.json`), et
  vérifier qu'aucune copie n'a déjà été envoyée à une IA avec les documents.
- `tests/test_regression.py` passe intégralement (Linux, Tesseract 5.3, Python 3.12). Le code reste
  compatible **Python 3.9** (Python système du Mac de l'utilisateur) : vérifier avec
  `ast.parse(src, feature_version=(3, 9))`.

## Suite prévue (en attente de l'utilisateur)

1. **Circuit à 4 dossiers surveillés** — proposé, l'utilisateur doit choisir :
   `1 Originaux` (privé) → `2 À envoyer` (auto) → `3 Retours` (il dépose la réponse de l'IA) →
   `4 Résultats` (auto, vraies données). Variantes : A = circuit central unique ; B = les 4 dossiers
   dans chaque dossier client ; C = ses dossiers restent en place, on ajoute 2/3/4. Mise en œuvre
   envisagée : Mac = launchd `WatchPaths` (ou Actions de dossier), Windows = tâche planifiée ou
   `FileSystemWatcher` ; traiter chaque fichier une seule fois (empreinte dans la table).
   Option demandée à confirmer : copier automatiquement le texte pseudonymisé dans le presse-papiers.
2. Windows : `.doc/.rtf/.odt` via Word COM (`pywin32`) quand Word est installé.
3. OCR des images contenues dans les fichiers Word.

## Règles de travail

- Ne jamais mettre de vraies données dans le dépôt (le `.gitignore` exclut tables, sorties, documents).
  Les exemples de tests sont inventés ; garde-les ainsi.
- Après toute modification : `python tests/test_regression.py`, et ajoute un cas de test quand
  l'utilisateur signale une erreur de détection (avec des données inventées qui reproduisent la forme).
- Messages visibles par l'utilisateur : en français.
