# Checklist de publication publique — A5 Companion v1.0.0

Date de l’audit : 2026-12-26
Périmètre : dépôt autonome `C:/dev/a5-companion` (`frarthur/a5-companion`), fichiers suivis par Git + historique importé par `git subtree split --prefix=a5-companion` depuis le dépôt de recherche (4 commits d’origine), et artefacts ignorés présents sur disque.

## 1. Verdict

**Prêt pour publication** sous réserve des points de transparence ci-dessous (aucun bloquant de sécurité ou de identifiant personnel).

- **Identifiants d’appareil (UDID, ECID, numéros de série, IMEI) : OK.** Aucun identifiant réel dans les fichiers suivis ni dans les nouveaux commits. Les seules valeurs numériques d’appareil sont des fixtures de test manifestement factices (`123456`, `654321`, `0xBEEF`). L’API publique et les diagnostics retirent l’ECID (`DeviceSnapshot.to_public_dict()`).
- **Identifiants personnels / secrets : OK.** Aucun compte Apple, adresse e-mail personnelle, jeton, mot de passe, clé privée ni chemin `C:\Users\<nom>` dans les fichiers suivis. Les commits utilisent l’identité Git publique configurée (`frarthur <fr.arthur@protonmail.com>`), cohérente avec le dépôt GitHub public.
- **Ressources héritées de `hacktiv8` (MIT) : transparence.** `a5companion/data/itunesstored/payload.sql` contient des métadonnées d’exemple issues du dépôt public `hacktiv8` (identifiants numériques de transaction/achat iTunes, URL d’assets Apple, UUID de conteneur iOS, blobs `audit_token_data`). Ce ne sont pas des identifiants d’appareil du projet et elles sont déjà publiques en amont (MIT). Elles sont conservées à l’identique pour ne pas altérer le payload validé sur appareil ; si vous préférez un dépôt 100 % synthétique, remplacez ces lignes par des valeurs neutres **et revalidez le flux sur un appareil de test**.
- **Licences et crédits : OK.** `LICENSE` (MIT, « A5 Companion contributors »), `THIRD_PARTY_hacktiv8_LICENSE.txt` (MIT, Copyright (c) 2026 overcast302), attribution dans `legacy_hacktivation.py`, `README.md`, `HISTORY-A5.md` ; `pyproject.toml` déclare `license`, `readme`, `authors`, `urls`. Aucun code GPL (Legacy-iOS-Kit, a5mate, etc.) n’est inclus ; `pymobiledevice3`/`paramiko` sont des dépendances non vendues.
- **Artefacts : OK.** `.gitignore` local couvre `.venv/`, `__pycache__/`, `*.pyc`, `.pytest_cache/`, `*.log`, `*.ipa`, `*.ipsw`, `*.sqlitedb`, dumps, `diagnostics/`, `.env*`, secrets et fichiers IDE/OS. Aucun binaire, log, IPA ou cache n’est suivi.

## 2. Vérifications effectuées

| Contrôle | Résultat | Détail |
| --- | --- | --- |
| Identifiants d’appareil dans les fichiers suivis | OK | Recherche de motifs UDID (40 hex), ECID, numéros de série, IMEI : aucun identifiant réel ; fixtures de test uniquement. |
| Identifiants dans l’historique importé | OK | Les 4 commits d’origine portent sur le code/la documentation ; aucun identifiant d’appareil. Les chemins de développement du dépôt de recherche (non personnels) apparaissent dans d’anciennes versions de docs, remplacées dans `dev`. |
| Comptes Apple / e-mails personnels / chemins utilisateur | OK | Aucun `C:\Users\...`, `/home/<utilisateur>/...`, `/Users/...`, e-mail personnel ou nom de compte dans les fichiers suivis. |
| Secrets (tokens, clés, mots de passe) | OK | Aucun secret ; le mot de passe SSH `alpine` documenté est le mot de passe par défaut public d’OpenSSH sur iOS jailbreaké (surchargeable par `A5_SSH_PASSWORD`). |
| Journalisation / diagnostics | OK | Aucun UDID/ECID/numéro de série dans les logs applicatifs ; `/api/diagnostics` construit depuis le snapshot public (sans ECID) ; test dédié dans `tests/test_ui.py`. |
| `scripts/probe_once.py` | OK | N’imprime que `snapshot.to_public_dict()` (ECID retiré) ; rappel dans les docs de ne pas publier de sortie brute sans vérification. |
| Dépendances tierces | OK | `pymobiledevice3==11.55.0` épinglé, `paramiko>=3.0` optionnel/déclaré ; aucune archive ni binaire tiers suivi. |
| Binaires / gros fichiers | OK | Fichiers texte uniquement ; `payload.sql` (~18 Ko) et `templates.json` (~365 o) sont les seules ressources de données. |
| Encodage / fins de ligne | OK | Sources et docs en UTF-8 ; `launch_windows.ps1` et `run_windows.ps1` en UTF-8 avec BOM (PowerShell 5.1) ; `.bat` en CRLF ; scripts `.sh` en LF. |
| Droits exécutables | OK | `scripts/run_wsl.sh`, `scripts/launch_from_windows.sh`, `scripts/probe_once.py` suivis avec bit exécutable. |
| Tests | OK | 184 tests passent hors ligne (`pytest`, ~18 s) ; aucun test n’exige d’appareil ni de réseau. |

## 3. Fichiers à ne jamais publier / archiver

Présents localement mais ignorés par Git :

- `.venv/` (lien symbolique vers l’environnement WSL de développement : paquets, chemins locaux, binaires). Ne jamais l’inclure dans une archive manuelle.
- `__pycache__/`, `*.pyc`, `.pytest_cache/`.
- `~/.cache/a5companion/` : journaux serveur, fichiers PID, IPA téléversés, profil navigateur.
- `docs/` : aucun artefact ignoré. Les journaux de validation réels et identifiants d’appareil ne sont pas dans ce dépôt (voir vault de recherche séparé).
- Sorties de diagnostic (`/api/diagnostics`, `probe_once.py`), captures d’écran d’appareil, dumps.

## 4. Publication Git

- Branche stable : `main` (fusion `--no-ff` de `dev`).
- Branche d’intégration : `dev` poussée pour la traçabilité.
- Tag annoté : `v1.0.0`.
- Dépôt distant : `origin` → `https://github.com/frarthur/a5-companion` (public, créé via `gh repo create`).
- Le dépôt de recherche d’origine reste intact ; il n’est plus nécessaire pour utiliser A5 Companion.
- Le `.venv` n’est pas versionné : sur une nouvelle machine, recréer l’environnement avec `python3 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt`.

## 5. Checklist finale

- [x] `LICENSE` MIT + `THIRD_PARTY_hacktiv8_LICENSE.txt` présents.
- [x] `pyproject.toml` complété (version 1.0.0, licence, readme, URLs, extras, config pytest).
- [x] `.gitignore` autonome couvrant `.venv`, caches, logs, IPA/IPSW, dumps, diagnostics, secrets.
- [x] Aucun identifiant d’appareil ou personnel dans les fichiers suivis.
- [x] Documentation alignée sur le dépôt autonome (`README.md`, `docs/RUNNING.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, `docs/HISTORY-A5.md`, `docs/TESTING.md`).
- [x] Suite de tests complète passée (184 tests, hors ligne).
- [x] `main` + `dev` + tag `v1.0.0` prêts à être poussés.
