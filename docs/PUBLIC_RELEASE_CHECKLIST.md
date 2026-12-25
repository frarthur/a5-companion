# Checklist de publication publique — A5 Companion

Date de l'audit : 2026-12-25
Périmètre : fichiers **suivis par Git** dans `a5-companion/` (29 fichiers), historique Git du répertoire, et fichiers ignorés présents sur disque. `repos/` et les autres répertoires du dépôt parent sont hors périmètre.
Méthode : revue de `git ls-files`, `git log --stat`, recherche de motifs sensibles, inspection des données SQL embarquées, contrôle des licences et des fichiers ignorés. Aucun code n'a été modifié.

## 1. Verdict

- **PII / secrets personnels directs : OK.** Aucun nom de compte Apple, adresse e-mail, UDID/ECID/serial réel, token, clé privée ni chemin `C:\Users\...` n'a été trouvé dans les fichiers suivis.
- **Points d'attention PII indirecte :** le template `payload.sql` contient des identifiants numériques de compte/transaction iTunes Store et un UUID de conteneur iOS (lignes 297 et 299–304) qui pourraient provenir d'une base d'appareil réelle. À confirmer comme synthétiques/issus de hacktiv8 ou à neutraliser.
- **Licences / crédits : partiellement prêt.** Le crédit et la licence MIT de `hacktiv8` sont présents et complets ; `pymobiledevice3` est crédité et non vendu ; aucune référence binaire tierce n'est suivie. Il **manque une licence pour le projet A5 Companion lui-même** et les champs de licence/métadonnées dans `pyproject.toml`.
- **Artefacts : OK dans Git.** `.venv/` et `__pycache__/` sont ignorés et non suivis ; aucun fichier de log suivi. Mais il n'y a pas de `.gitignore` local à `a5-companion/` (seul celui du dépôt parent s'applique).

**Conclusion :** le contenu est propre côté secrets personnels, mais **pas encore prêt pour une publication définitive** tant que les points bloquants de la section 6 (licence projet, neutralisation/vérification du template SQL, export propre sans `.venv`/caches) ne sont pas traités.

## 2. État PII / secrets

| Recherche | État | Détail / localisation |
| --- | --- | --- |
| Noms de compte Apple, adresses e-mail personnelles | OK | Aucune valeur trouvée. Les colonnes `store_account_name` et `store_account_id` existent dans le schéma de `payload.sql`, mais `store_account_name` est `NULL` dans les lignes insérées ; aucun e-mail. |
| UDID, ECID, numéros de série, IMEI/MEID | OK dans les fichiers suivis | Seules des valeurs de test manifestement factices (`123456`, `654321`, `0xBEEF`) figurent dans `tests/test_pymobiledevice_backend.py`. Pas de vrai identifiant d'appareil. `DeviceSnapshot.to_public_dict()` masque l'ECID dans l'API. |
| Tokens, mots de passe, clés API/privées, identifiants de session | OK | Aucun secret. Les noms `download_token` et `audit_token_data` sont des noms de colonnes SQL ; les BLOB `audit_token_data` de `payload.sql` lignes 299–300 sont des données binaires de fixture à neutraliser par prudence avec le reste du template. |
| Chemins personnels Windows (`C:\Users\...`) / home Linux | OK | Aucun `C:\Users\...`, `/home/<utilisateur>/...` ni `/Users/...` dans les fichiers suivis. |
| Chemins locaux de développement | À nettoyer (non personnel) | `README.md:27` (`C:/dev/apple-research/a5-companion`), `docs/RUNNING.md:18,82,139,167` (`/mnt/c/dev/...`, `C:\dev\...`). Ce sont des chemins de poste génériques, sans nom d'utilisateur, mais non portables pour un dépôt public. |
| Logs, sorties de diagnostic, fichiers temporaires | OK dans Git | Aucun `*.log` suivi. `scripts/probe_once.py` est un script de diagnostic **suivi** (pas temporaire caché) : il est en lecture seule mais imprime le snapshot complet, **ECID inclus**, sur stdout. Les sorties ne doivent pas être jointes à un rapport public. |
| Binaires / artefacts compilés | OK | Les 29 fichiers suivis sont des fichiers texte (aucun octet NUL, aucun binaire, aucun `.pyc`, aucun exécutable). |
| Données de transaction Apple dans le template SQL | **À vérifier / neutraliser** | `a5companion/data/itunesstored/payload.sql:301-304` : colonnes `store_account_id`, `store_transaction_id`, `purchase_id`, `store_item_id`, `store_xid` renseignées ; lignes 299–300 : `audit_token_data` binaire. `payload.sql:297` : UUID de conteneur iOS et URL d'asset Apple dans `local_path`/`url`. `payload.sql:305` et `payload_ios7.sql:25` : BLOB de politique/téléchargement. Ce sont des identifiants numériques et un historique d'achat, pas un nom/e-mail, mais à considérer comme potentiellement issus d'un appareil réel s'ils ne sont pas synthétiques. |
| Métadonnées Git | OK | Les 3 commits touchant `a5-companion` ont un auteur générique de type bot de recherche, sans e-mail personnel. Aucun fichier supprimé dans l'historique de `a5-companion` ; l'historique ne contient que les 29 chemins actuels. |

## 3. Licences et crédits

| Élément | État | Détail |
| --- | --- | --- |
| hacktiv8 (MIT) | **OK** | `THIRD_PARTY_hacktiv8_LICENSE.txt` présent, texte MIT complet, `Copyright (c) 2026 overcast302`. Crédit dans `README.md:52`, `legacy_hacktivation.py:1-4` et `state_machine.py:81`. |
| pymobiledevice3 | **OK (dépendance externe)** | Crédité dans `README.md:53`, épinglé à `11.55.0` dans `requirements.txt:2` et `pyproject.toml:13`. Non vendu dans les fichiers suivis ; aucune archive/binaire tiers suivi. Ne pas publier le `.venv/` local (il contient le paquet installé et ses métadonnées). |
| Binaires tiers | **OK** | Aucun binaire tiers suivi. Le seul fichier non-ASCII notable est `scripts/run_windows.ps1` (UTF-8 avec BOM, attendu pour PowerShell). |
| Références Legacy-iOS-Kit / checkm8-a5 / picom8 | **Présentes, à compléter** | `README.md:54` cite les trois projets ; `state_machine.py:138` cite `Legacy-iOS-Kit/a5-bridge` ; `state_machine.py:122,136,155` et `README.md:20` citent checkm8/Pico. Ce sont des références textuelles, sans lien URL ni commit. Ajouter les URLs/commits et préciser qu'aucun code de ces projets n'est inclus. |
| Licence du projet A5 Companion | **MANQUANT** | Aucun `LICENSE` à la racine de `a5-companion/` ; seul un fichier de licence tierce existe. Sans licence explicite, le projet reste « tous droits réservés » par défaut. Ajouter un `LICENSE` (MIT, Apache-2.0, etc.) et le champ `license` dans `pyproject.toml`. |
| Provenance des templates `data/itunesstored/*` | **À préciser** | `README.md:52` crédite hacktiv8 pour les « MobileGestalt payload templates » ; ajouter une mention explicite que `payload.sql`, `payload_ios7.sql` et `templates.json` en sont dérivés (même licence MIT) ou joindre un `NOTICE`. |
| Métadonnées projet (`pyproject.toml`) | **À compléter** | Pas de champ `license`, `readme`, `authors` ni `project.urls`. À ajouter avant publication. |

## 4. Fichiers à ne pas publier

Présents localement mais **non suivis** (donc à exclure de toute archive/zip ou copie de dossier) :

- `a5-companion/.venv/` — environnement virtuel complet (~14 900 fichiers, dépendances et métadonnées tierces, chemins locaux, binaires). **Ne jamais l'inclure dans une archive.**
- `a5-companion/a5companion/__pycache__/`, `a5companion/backends/__pycache__/`, `tests/__pycache__/` et tout `*.pyc`.
- Tout futur `*.log`, `.pytest_cache/`, `build/`, `dist/`, `*.egg-info/`.
- Les sorties de `scripts/probe_once.py` (contiennent le snapshot complet, dont l'ECID) et tout dump de device.
- Hors `a5-companion/` : `repos/`, `a5-bridge/`, `experiments/`, `findings/`, `research/` du dépôt parent. Si seule l'application A5 Companion est publiée, extraire uniquement `a5-companion/` (par exemple via `git subtree`/`git archive`) et non le dépôt parent entier sans audit séparé.

Aucun de ces artefacts n'est actuellement suivi par Git ; le risque porte sur une publication par copie de dossier plutôt que par Git.

## 5. Cohérence `.gitignore`, caches et scripts

- **`.gitignore` :** il n'existe qu'à la racine du dépôt parent (`C:/dev/apple-research/.gitignore`), pas dans `a5-companion/`. Il couvre correctement `repos/`, `build/`, `*.log`, `*.bin`, `*.ipa`, `*.ipsw`, `__pycache__/`, `*.pyc`, `.venv/`, `.pytest_cache/`. Si `a5-companion/` est publié comme dépôt autonome, ces règles ne suivront pas : ajouter un `.gitignore` local.
- **Motifs manquants recommandés :** `.env`, `.env.*`, `dist/`, `*.egg-info/`, `.coverage`, `htmlcov/`, `.idea/`, `.vscode/`, `Thumbs.db`, `*.pyo`, et éventuellement `*.sqlitedb`/`*.sqlite` pour les bases générées localement.
- **Caches présents sur disque :** `.venv/`, `a5companion/__pycache__/`, `a5companion/backends/__pycache__/`, `tests/__pycache__/` — tous ignorés et non suivis. Les supprimer avant tout archivage manuel.
- **Scripts de diagnostic :** `scripts/probe_once.py` (11 lignes) est suivi depuis le dernier commit. Il ne crée aucun fichier, mais affiche `snapshot.to_dict()` avec l'ECID complet. Le conserver est acceptable, mais le documenter comme outil de debug local ou le déplacer dans un dossier `tools/` hors distribution principale.
- **Encodage / fins de ligne :** tous les fichiers suivis sont en UTF-8, fins de ligne LF ; `run_windows.ps1` a un BOM UTF-8 (normal pour PowerShell 5.1). Aucun fichier n'a le bit exécutable dans Git (`100644` partout) : `scripts/run_wsl.sh` nécessite donc `chmod +x` ou `bash scripts/run_wsl.sh`, ce que la documentation mentionne déjà.

## 6. Checklist avant publication

### Bloquant

- [ ] **Statuer sur `payload.sql`** : confirmer que les lignes 297–305 sont synthétiques ou issues du template MIT `hacktiv8` ; sinon remplacer les identifiants de compte/transaction (`store_account_id`, `store_transaction_id`, `purchase_id`, `store_item_id`, `store_xid`), l'UUID de conteneur et les BLOB `audit_token_data` par des valeurs factices. Relancer les tests après modification.
- [ ] **Ajouter un `LICENSE`** pour A5 Companion et renseigner `license`, `readme`, `authors` dans `pyproject.toml`.
- [ ] **Publier uniquement via Git ou `git archive`**, après avoir vérifié que `.venv/`, `__pycache__/`, `*.pyc` et logs sont absents de l'archive.
- [ ] **Vérifier le périmètre** : ne pas publier le dépôt parent complet sans auditer `a5-bridge/`, `experiments/`, `findings/`, `research/` et `repos/`.

### Recommandé

- [ ] Ajouter un crédit explicite pour `a5companion/data/itunesstored/*` (dérivé de hacktiv8, MIT) dans `README.md` ou un `NOTICE`.
- [ ] Remplacer les chemins locaux (`C:/dev/apple-research/...`, `/mnt/c/dev/...`) par des chemins génériques ou des instructions relatives dans `README.md` et `docs/RUNNING.md`.
- [ ] Ajouter un `.gitignore` local à `a5-companion/` avec les motifs manquants.
- [ ] Ajouter les URLs/commits de référence pour `Legacy-iOS-Kit`, `checkm8-a5` et `picom8`, et préciser qu'aucun code n'en est repris.
- [ ] Documenter `scripts/probe_once.py` (ou le déplacer dans `tools/`) et préciser que sa sortie contient l'ECID.
- [ ] Rendre `scripts/run_wsl.sh` exécutable (`git update-index --chmod=+x`) ou maintenir l'instruction `bash scripts/run_wsl.sh`.
- [ ] Vérifier la licence de `pymobiledevice3` avant toute redistribution d'un environnement packagé (ce n'est pas un problème pour un simple `requirements.txt`).
- [ ] Relancer un scan final de secrets avant publication (par exemple `gitleaks`/`trufflehog` ou `git grep` sur les motifs de la section 2) et vérifier qu'aucun fichier ignoré n'est inclus dans l'archive.

## 7. Recommandations finales

1. **Priorité 1 — licence du projet :** sans `LICENSE`, les utilisateurs tiers n'ont pas le droit de réutiliser le code. C'est le point le plus visible pour une publication publique.
2. **Priorité 1 — template SQL :** même sans nom/e-mail, `payload.sql` contient des identifiants de compte/transaction Apple. Par principe de minimisation, les neutraliser ou documenter leur provenance synthétique/amont.
3. **Priorité 2 — documentation :** crédit explicite des fichiers de données, chemins génériques, `.gitignore` local et références cliquables.
4. **Priorité 2 — export :** toujours passer par Git/`git archive` pour éviter `.venv/` et `__pycache__/` ; ne jamais publier le dossier parent par simple copie.

**Synthèse :** les fichiers suivis ne contiennent aucun secret personnel direct et les crédits `hacktiv8`/`pymobiledevice3` sont présents. Après ajout d'une licence projet, clarification/neutralisation du template `payload.sql` et export propre sans fichiers ignorés, la publication publique de `a5-companion` peut être envisagée sereinement.
