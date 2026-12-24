# Pseudonymisation de documents

Outil local (rien ne part sur Internet) pour retirer les données personnelles de documents
**avant de les envoyer à une IA**, puis remettre les vraies données dans les réponses.

- Entrée : PDF scannés ou natifs, images (PNG, JPG, TIFF), documents Word (.docx ; .doc/.rtf/.odt sur Mac).
- Détecte : noms, n° de sécurité sociale, IBAN, BIC, e-mails, téléphones, adresses, dates et lieux de
  naissance, matricules, SIRET/SIREN, entreprises, lieux (« Fait à … »), + vos propres termes.
- Remplace par des étiquettes stables : `PERSONNE_001`, `NIR_001`, `ADRESSE_002`, `ORGANISATION_001`…
  La même personne garde la même étiquette dans tous les documents.
- Table de correspondance **chiffrée** (mot de passe rangé dans le trousseau Mac / Gestionnaire
  d'identification Windows) : elle permet le chemin inverse, ne la partagez jamais.

## Installer

Téléchargez ce dossier (bouton « Code → Download ZIP » sur GitHub, ou `git clone`), puis :

| | |
|---|---|
| **Windows 10/11** | double-cliquez sur `Installer-Windows.bat` |
| **Mac** | ouvrez le Terminal dans le dossier et tapez `bash installer_mac.sh` |

L'installeur installe ce qu'il faut (Python, Tesseract + français, bibliothèques), pose 3 questions
(dossier des documents, dossier des versions pseudonymisées, mot de passe), crée le clic droit
et termine par un test. On peut le relancer à tout moment (mise à jour) : il garde réglages, mot de passe et table.

## Utiliser

**Clic droit sur un fichier ou un dossier :**
- Mac : *Actions rapides* → **Pseudonymiser** / **Dépseudonymiser**
- Windows : *Afficher plus d'options* → *Envoyer vers* → **Pseudonymiser** / **Dépseudonymiser**

```
Documents/Clients/Durand/fiche.pdf
  → Pseudonymiser   → Documents/Pseudonymisés/Clients/Durand/2026-12-24/fiche_anonymise.pdf (+ .txt)
  → Dépseudonymiser → Documents/Clients/Durand/fiche_depseudonymise.pdf
```

Le dossier « Pseudonymisés » ne contient jamais de données personnelles ; le résultat d'une
dépseudonymisation repart toujours côté documents d'origine.

**Remettre les vrais noms dans une réponse d'IA :** copiez la réponse, puis
- Windows : double-cliquez sur « Dépseudonymiser le presse-papiers » (Bureau) ;
- Mac (ou Windows, dans un terminal) : `pseudo presse-papiers`.
Collez : les étiquettes sont remplacées par les vraies valeurs.

**Commande `pseudo`** (nouveau terminal) : `pseudo lister`, `pseudo depseudonymiser <fichier>`,
`pseudo anonymiser <fichier> --sortie <dossier>`, `pseudo --help`.

**Réglages :** `~/Pseudonymisation/config.json` (Windows : `%USERPROFILE%\Pseudonymisation\config.json`).
`"termes"` : liste séparée par `;` de mots à toujours masquer (nom de l'employeur, ville…).

## Toujours relire

La détection automatique n'est jamais parfaite. Une vérification relit chaque résultat et alerte
si une valeur réelle reste lisible, mais **relisez toujours avant d'envoyer**. Les images collées
dans un Word (scan, signature) ne sont pas lues : l'outil le signale.

## Développement

```
python tests/test_regression.py     # génère des exemples fictifs et vérifie tout l'aller-retour
```
Voir `CLAUDE.md` pour l'architecture, les choix faits et la suite prévue.
