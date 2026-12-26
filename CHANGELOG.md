# Changelog

Toutes les dates sont en UTC. Format inspiré de [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/).

## [1.0.0] — 2026-12-26

Première version autonome publiable d’A5 Companion : assistant local pour iPod touch 5 (`iPod5,1`) et iPad mini 1 Wi-Fi (`iPad2,5`) sous iOS 9.3.5/9.3.6 (A5 `S5L8942`, CPID `0x8942`).

### Ajouté

- **Interface guidée en 6 étapes** (français) : Brancher l’appareil → Pré-vol Windows/WSL → Scan & validation → Hacktivation locale → Assistant jailbreak → Installateur IPA, avec stepper, progression, journal, bannière lecture seule/écriture, modale de confirmation et export de diagnostics assaini.
- **Pré-vol automatique** (`a5companion/preflight.py`) : parse `usbipd list` (iPod `05ac:12aa`, iPad `05ac:12ab`, DFU `1227`, Recovery `1281`, états `Not shared`/`Shared`/`Shared (forced)`/`Attached`), `lsusb`/sysfs, services Windows (`usbipd`, « Apple Mobile Device »), socket `usbmuxd`, présence de `pymobiledevice3`. Commandes copiables et actions correctives sur liste blanche avec invite UAC.
- **Assistant jailbreak** (`a5companion/jailbreak.py`) : phases, composants (Cydia/Sileo, SSH, AFC2, iocaste untether, AppSync Unified, OpenSSH, Filza, ipainstaller), guide Carbon via Safari (`http://carbon.sep.lol`), dépôt iocaste (`https://lukezgd.github.io/repo`), alternatives IPA, commandes SSH USB (`usbmux forward`) et `ipainstaller`.
- **Détection de composants** dans le backend réel : bannière SSH port 22, AFC2 (`/Applications`, `/var/lib/dpkg/status`, `/usr/bin`, `/usr/sbin`), inventaire SSH optionnel via paramiko ; résultat en booléens uniquement.
- **Installateur IPA** (`a5companion/ipa.py`) : validation locale ZIP/`Info.plist`/Mach-O (tranches 32-bit ARM vs arm64, universel, `MinimumOSVersion ≤ 9.3.6`, plateforme iPhoneOS), assainissement du nom, transfert AFC2 vers `/var/mobile/Documents` par blocs de 32 Kio avec repli AFC média `/Downloads`, installation optionnelle `ipainstaller` en SSH, nettoyage distant et local.
- **Lanceur bureau Windows** : `A5-Companion.bat`, `A5-Companion-Stop.bat`, `scripts/launch_windows.ps1`, `scripts/launch_from_windows.sh`, module `a5companion/launch.py` — instance unique, serveur détaché dans WSL, attente de santé, fenêtre application Edge/Chrome (`--app=`), repli navigateur par défaut, arrêt propre via `/api/shutdown`, journaux et fichiers PID, `--status`, `--stop`, `--read-only`, `--no-window`, `--backend`, `--port`.
- **Endpoints HTTP** : `/api/preflight` (+ refresh/fix), `/api/jailbreak/refresh`, `/api/ipa/upload` (flux brut), `/api/ipa/inspect`, `/api/ipa/install`, `/api/ipa/cleanup`, `/api/diagnostics`, `/api/version`, `/api/shutdown`.
- **Backend mock enrichi** : nouveau scénario `partial_jailbreak_ipad` (Cydia présente, SSH/AFC2 inactifs), composants détaillés, journal d’hacktivation complet, simulation d’installation IPA.
- **Séquenceur de progression d’hacktivation** (5 jalons dérivés des logs) et garde-fous (`wizard.py`).
- **Documentation** : `README.md` réécrit, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md` (12 ADR), `docs/HISTORY-A5.md`, `docs/RUNNING.md`, `docs/TESTING.md`, `docs/PUBLIC_RELEASE_CHECKLIST.md`, `CHANGELOG.md`.
- **Tests** : 136 nouveaux tests (184 au total) pour le pré-vol, le wizard, le jailbreak, l’IPA, le lanceur, les endpoints/UI, la détection de composants et l’installation IPA du backend ; configuration pytest dans `pyproject.toml` ; `requirements-dev.txt`.
- **Dépôt autonome** : `.gitignore` complet (`.venv`, caches, logs, IPA/IPSW, dumps, diagnostics, secrets), `pyproject.toml` complété (licence, README, URLs, extras `device`/`ssh`/`dev`), `requirements.txt` avec paramiko.

### Modifié

- `AppController.public_state()` expose `version`, `wizard`, `preflight`, `last_fix`, `ipa`, `last_install`, `jailbreak`, `progress` en plus des champs existants.
- `AppController` : cache pré-vol, session IPA, diagnostics assainis, journal en français, opérations sérialisées par verrou `busy`.
- `PymobiledeviceBackend.probe()` collecte les composants lorsque `jailbroken` est vrai ; `install_ipa()` ajouté ; `DeviceSnapshot.components` ajouté (sans identifiants).
- `scripts/run_wsl.sh` utilise `.venv/bin/python` s’il existe (surcharge `A5_PYTHON` conservée) et exporte toujours `USBMUXD_SOCKET_ADDRESS=/var/run/usbmuxd` par défaut.
- CLI : alias `--backend real` accepté, messages français, bannière de mode, version `1.0.0`.
- `MockBackend.hacktivate()` émet les logs de toutes les étapes (payload, redémarrages, `ShouldHactivate`, activation).
- `A5 Companion` extrait dans son propre dépôt (`git subtree split`) avec historique conservé ; le dépôt de recherche d’origine reste intact.

### Corrigé

- (Repris de l’historique) écritures AFC volumineuses découpées en blocs de 32 Kio pour éviter le gel de `downloads.28.sqlitedb` (122 880 octets) via usbipd/WSL sur iOS 9.
- (Repris de l’historique) sélection du socket `usbmuxd` local dans WSL via `USBMUXD_SOCKET_ADDRESS`.
- (Repris de l’historique) `ConnectionTerminatedError` pendant les redémarrages traitée comme attendue.
- Les erreurs d’IPA invalide lors de l’installation sont enregistrées dans `last_install` et le journal au lieu de remonter sans trace.
- Les chemins de documentation pointent vers le dépôt autonome ; plus aucune référence au chemin de recherche `apple-research/a5-companion`.

### Sécurité

- Écritures appareil désactivées par défaut en CLI (`--allow-write` requis), confirmations explicites dans l’interface pour l’hacktivation et le transfert IPA.
- Actions pré-vol limitées à une liste blanche, `busid` validé, élévation uniquement via UAC.
- Noms d’IPA assainis (pas de traversée), taille d’upload limitée à 1 Gio, routes statiques sur liste blanche.
- Aucun identifiant sensible (UDID, ECID, numéro de série) dans l’état public, les logs, les diagnostics ou l’interface.

### Limites connues

- L’hacktivation reste **locale** : pas de retrait du verrou iCloud/Apple côté serveur, pas de détachement du compte Apple, pas de garantie App Store/iCloud, pas de traitement de la baseband.
- Le jailbreak (Carbon/Safari ou IPA) reste manuel sur l’appareil ; l’outil détecte et guide sans automatiser Cydia.
- Le transfert IPA AFC2/AFC média et l’installation `ipainstaller`/SSH, ainsi que la collecte SSH de composants, sont couverts par des tests avec faux modules mais **pas revalidés sur matériel** dans cette version 1.0.0.
- Pas de checkm8 hôte A5 ; handoff Pico/RP2040 externe hors périmètre.

## Historique antérieur (dépôt de recherche, avant extraction)

- `e1b8e64` — Correctif AFC chunké (32 Kio) + socket WSL `usbmuxd` ; première hacktivation locale A5 réussie (iPod touch 5, iOS 9.3.5 `13G36`).
- `9182aa9` — Durcissement backend/UI, lanceurs WSL/Windows, 48 tests.
- `0437cc3` — MVP A5 Companion (backend mock, UI web, hacktivation gardée).
- Validation croisée iPad mini 1 Wi-Fi (`iPad2,5`, iOS 9.3.5) le 2026-12-26 avec le même code.
