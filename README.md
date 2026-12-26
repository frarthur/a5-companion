# A5 Companion

Assistant local et autonome pour appareils Apple **A5 `S5L8942`** sous **iOS 9.3.5 / 9.3.6** :

- iPod touch 5 (`iPod5,1`)
- iPad mini 1 Wi-Fi (`iPad2,5` — format `iPad2,4` / `iPad2,6` / `iPad2,7` également reconnu par le garde-fou CPID)

Interface graphique de bureau en français (fenêtre application + serveur local), mode pas-à-pas pour un utilisateur non technique : **brancher → pré-vol → scan → hacktivation locale → assistant jailbreak → installateur IPA**. Aucune IA, aucun appel réseau au runtime, aucun compte ni identifiant collecté.

> **Usage responsable.** Utilisez uniquement un appareil que vous possédez ou pour lequel vous avez une autorisation explicite. L’hacktivation locale ne retire **pas** le verrou iCloud/Apple côté serveur et ne détache pas le compte Apple : elle ne permet pas de s’approprier un appareil perdu ou volé. Vous restez responsable du respect des lois applicables.

## Démarrage rapide — Windows (recommandé)

### Prérequis (une seule fois)

1. **WSL 2 + Ubuntu** avec Python 3.10+.
2. **`usbipd-win`** côté Windows (partage USB vers WSL).
3. L’environnement Python du projet dans WSL :

   ```bash
   cd /mnt/c/dev/a5-companion        # adaptez au chemin où vous avez cloné le dépôt
   python3 -m venv .venv             # si le dépôt n'en fournit pas déjà un
   .venv/bin/python -m pip install -r requirements.txt   # pymobiledevice3==11.55.0 + paramiko
   ```

   `.venv/` est ignoré par Git. Le lanceur et `scripts/run_wsl.sh` l’utilisent automatiquement s’il existe.

### Lancer l’application

Double-cliquez sur **`A5-Companion.bat`** (ou, en PowerShell : `powershell -ExecutionPolicy Bypass -File .\scripts\launch_windows.ps1`).

Ce que fait le lanceur :

- démarre le serveur local dans WSL (une seule instance ; si le serveur tourne déjà, il réutilise l’existant) ;
- attend que `http://127.0.0.1:8765/api/state` réponde ;
- ouvre une **fenêtre application dédiée** avec Edge ou Chrome (`--app=http://127.0.0.1:8765`, profil isolé dans `~/.cache/a5companion/browser-profile`), sinon le navigateur par défaut ;
- par défaut, active l’écriture côté serveur (`--allow-write`) : l’interface affiche la bannière « Mode écriture autorisée » et **demande une confirmation explicite avant chaque écriture** ;
- pour arrêter le serveur : **`A5-Companion-Stop.bat`** (ou `.\scripts\launch_windows.ps1 -Stop`).

Options utiles du lanceur (`.bat` ou `launch_windows.ps1`) :

```powershell
.\A5-Companion.bat --backend mock                 # démo hors ligne, sans appareil
.\A5-Companion.bat --read-only                    # lecture seule (scan/pré-vol/validation)
.\A5-Companion.bat --port 8766                    # si 8765 est occupé
.\scripts\launch_windows.ps1 -Backend auto -Port 8765
.\scripts\launch_windows.ps1 -Stop
```

- `--backend auto` (défaut) : `pymobiledevice3` s’il est installé dans le `.venv`, sinon `mock`.
- `--backend mock` : backend simulé pour découvrir le parcours sans appareil.
- Journal du serveur : `~/.cache/a5companion/server-8765.log` ; fichier PID : `~/.cache/a5companion/server-8765.pid`.

### Flux autonome en 6 étapes

| Étape | Écran | Ce qui est fait |
| --- | --- | --- |
| 1 | **Brancher l’appareil** | Rappels câble données / Wi-Fi / confiance. « Vérifier la connexion » lance le scan et le pré-vol. |
| 2 | **Pré-vol automatique** | Détecte le service `usbipd`, l’appareil Apple `05ac` (`12aa` iPod / `12ab` iPad), un conflit Apple Mobile Device Service, le socket `usbmuxd` et la visibilité USB dans WSL. Fournit commandes copiables et actions corrigées (UAC) : redémarrer `usbipd`, arrêter Apple Mobile Device, `bind`, `attach --auto-attach`. |
| 3 | **Scan & validation** | Lit l’état via `lockdownd`/usbmux : cible A5 `0x8942`, iOS 9.3.5/9.3.6, mode normal, `ActivationState`. Aucun UDID/ECID/numéro de série affiché. |
| 4 | **Hacktivation locale** | Confirmation explicite unique, puis payload `itunesstored` + cache `MobileGestalt` (`ShouldHactivate=true`), deux redémarrages, vérification `ActivationState=Activated`. Progression en 5 étapes et journal en direct. |
| 5 | **Assistant jailbreak** | Rappelle que le jailbreak se fait sur l’appareil : **Carbon via Safari** (`http://carbon.sep.lol`), puis Cydia. Détecte automatiquement Cydia/Sileo, SSH, AFC2, `iocaste untether`, AppSync Unified, OpenSSH, Filza, `ipainstaller` et fournit les commandes SSH/`ipainstaller` à copier. |
| 6 | **Installer un IPA** | Dépôt d’un `.ipa`, validation locale (tranche **32-bit ARM** armv7/armv7s/armv6, `MinimumOSVersion` ≤ 9.3.6), transfert vers `/var/mobile/Documents` via AFC2 par blocs de 32 Kio (repli AFC média `/Downloads`), installation optionnelle via `ipainstaller` en SSH si présent, nettoyage. |

Le pré-vol et le scan se lancent automatiquement au démarrage de l’application (lecture seule). Le journal, l’export de diagnostics (JSON sans UDID/ECID) et le sélecteur de scénarios mock restent accessibles en bas de page.

## Hacktivation locale : ce qui se passe réellement

1. Session `lockdownd` via usbmux ; vérification `ActivationState=Unactivated`, cible `0x8942`, iOS 7.0–10.3.4 (l’interface restreint à 9.3.5/9.3.6).
2. Construction de `downloads.28.sqlitedb` (122 880 octets) à partir de `payload.sql` et d’un `patched.plist` issu du template `13G36`/`13G37` : `CacheExtra["a6vjPkzcRjrsXmniFsm0dg"] = true` (`ShouldHactivate`).
3. Écriture AFC dans `Downloads/` **par blocs de 32 Kio** (`afc_write_chunked`) — un unique paquet AFC WRITE de 122 880 octets gèle sur iOS 9 via usbipd/WSL.
4. Premier redémarrage, attente de reconnexion, contrôle `ShouldHactivate` via `DiagnosticsService.mobilegestalt`. Si le template n’est pas accepté : repli sur le cache réel de l’appareil.
5. Second redémarrage, attente de `ActivationState=Activated`.

Le flux suppose un appareil qui **démarre sous iOS** (écran Hello ou accueil), avec **Wi-Fi actif sur l’appareil et sur le PC**, `lockdownd`/AFC joignables et `usbipd attach --auto-attach` pour survivre aux redémarrages. Voir [`docs/HISTORY-A5.md`](docs/HISTORY-A5.md) pour l’historique complet (lignée `hacktiv8`, correctifs, iPad/iPod, pairing, limites).

## Assistant jailbreak : manuel sur l’appareil, détecté côté PC

- **Carbon** s’ouvre dans Safari sur l’appareil (`http://carbon.sep.lol`) : c’est l’option sans certificat Apple. Les échecs/rechargements sont normaux ; réessayez. Carbon est un outil tiers non audité ici.
- Alternatives par IPA sideloadée (certificat Apple ID requis) : Phoenix v6, EverPwnage, p0laris, openpwnage, Blizzard, kok3shi9. Aucun jailbreak 9.3.5 n’est déclenchable depuis l’écran d’Activation Lock.
- **`iocaste untether`** (paquet `com.staturnz.iocaste`, dépôt `https://lukezgd.github.io/repo`, iOS 9.3.5/9.3.6 32-bit) maintient le jailbreak après redémarrage. Outils utiles : **AppSync Unified**, **OpenSSH**, **Filza**, `ipainstaller`.
- Après un redémarrage ou une hacktivation, le jailbreak semi-untethered peut être inactif : Cydia est visible mais SSH/AFC2 absents. **Relancez Carbon**, puis réinstallez `iocaste untether` et les outils si nécessaire.
- L’outil **n’installe pas** Cydia/SSH automatiquement : il détecte les composants (AFC2, test de bannière SSH port 22, paquets dpkg) et fournit les commandes copiables. L’unique action SSH automatisée est `ipainstaller` lors de l’étape IPA, si OpenSSH + `ipainstaller` sont déjà présents (mot de passe root par défaut `alpine`, surchargeable via `A5_SSH_PASSWORD`).

## Installateur IPA

- Validation **locale et hors ligne** de l’archive ZIP : `Info.plist`, `CFBundleIdentifier`, version, `MinimumOSVersion`, en-têtes Mach-O (thin/fat) — refuse les binaires 64-bit seuls et `MinimumOSVersion > 9.3.6`, avertit pour les binaires universels ou armv6.
- Transfert par blocs de 32 Kio vers `/var/mobile/Documents/<fichier_simplifié>.ipa` via AFC2 (jailbreak actif) ; si AFC2 est absent, repli sur l’AFC média (`/Downloads/<fichier>.ipa`, soit `/var/mobile/Media/Downloads/...`).
- Installation optionnelle via `ipainstaller` en SSH (paramiko, socket usbmux) uniquement si OpenSSH et `ipainstaller` sont détectés ; sinon le fichier est conservé et la commande manuelle est affichée. Nettoyage de l’IPA sur l’appareil après installation réussie si l’option est cochée.
- **Honnêteté** : le transfert AFC2 + `ipainstaller` et la collecte SSH/AFC2 de composants sont couverts par des tests unitaires avec faux modules, mais n’ont pas été rejoués sur matériel réel dans cette version 1.0.0 (seule l’hacktivation locale l’a été sur iPod touch 5 et iPad mini 1).

## Ligne de commande, WSL et headless

```bash
# WSL — lanceur de bureau ou serveur seul
.venv/bin/python -m a5companion.launch                 # serveur (écriture autorisée) + fenêtre app
.venv/bin/python -m a5companion.launch --read-only --no-window
.venv/bin/python -m a5companion.launch --stop
.venv/bin/python -m a5companion.launch --status

# Script WSL existant (défaut : mock, lecture seule)
./scripts/run_wsl.sh
A5_BACKEND=pymobiledevice3 A5_ALLOW_WRITE=1 ./scripts/run_wsl.sh

# CLI directe — lecture seule par défaut
PYTHONPATH=. .venv/bin/python -m a5companion --backend pymobiledevice3
PYTHONPATH=. .venv/bin/python -m a5companion --backend pymobiledevice3 --allow-write
PYTHONPATH=. .venv/bin/python -m a5companion --backend mock --scenario locked_ipod --allow-write
# ouvrir http://127.0.0.1:8765
```

- `--allow-write` est **obligatoire** pour l’hacktivation et le transfert IPA en CLI/headless ; sans lui, `/api/hacktivate` et `/api/ipa/install` répondent `403` et l’interface reste en lecture seule. Le lanceur Windows l’active par défaut (avec confirmation UI) ; `--read-only` le désactive.
- Le backend réel accepte `pymobiledevice3` ou l’alias `real` ; `--scenario` choisit le scénario mock (`locked_ipod`, `locked_ipad`, `activated_ipod`, `jailbroken_ipad`, `partial_jailbreak_ipad`, `pwned_dfu_ipod`, `unsupported_a12`, `none`).
- Avec le backend réel, `scripts/run_wsl.sh` et le lanceur exportent `USBMUXD_SOCKET_ADDRESS=/var/run/usbmuxd` (sinon `pymobiledevice3` peut chercher un helper distant).

## Mode lecture seule vs écriture

| | Lecture seule | Écriture autorisée |
| --- | --- | --- |
| Activation | défaut CLI, `--read-only`, `A5_ALLOW_WRITE` absent | `--allow-write`, lanceur Windows par défaut |
| Scan, pré-vol, validation IPA, détection jailbreak | oui | oui |
| `/api/hacktivate`, `/api/ipa/install` | `403` | acceptés après confirmation explicite dans l’UI |
| Bannière | « Mode lecture seule » | « Mode écriture autorisée — confirmation explicite requise » |

## Limites importantes

- **Pas de suppression serveur iCloud.** L’hacktivation est locale (cache `MobileGestalt`) : le verrou d’activation Apple/Find My et l’association au compte Apple restent côté serveur. Ne pas promettre App Store, iCloud, FaceTime/iMessage ni déblocage « propre ». Un reset/effacement ou une restauration peut effacer le cache et faire réapparaître l’écran Hello. Les iPad cellulaires et la baseband ne sont pas traités.
- **Pas de checkm8 hôte.** Le checkm8 A5 `0x8942` n’est pas exécuté depuis WSL/Windows ; seul l’état `PWND` d’un handoff matériel externe (Pico/RP2040) est signalé.
- **Jailbreak manuel.** Carbon/Safari ou IPA : l’outil guide et détecte, sans automatiser Cydia/SSH.
- **IPA** : uniquement des archives 32-bit compatibles iOS 9.3.5/9.3.6 ; aucune garantie sur les IPA signés/DRM ; le sideload automatique dépend de la présence d’OpenSSH + `ipainstaller`.
- **Wi-Fi et transport fragiles.** Wi-Fi requis sur l’appareil et le PC ; `usbipd --auto-attach` et le socket `usbmuxd` doivent rester opérationnels pendant les deux redémarrages. Le pré-vol signale les problèmes les plus courants.
- **Recherche / appareil possédé uniquement.** Aucun appel serveur Apple, aucune collecte d’identifiant. Le serveur écoute sur `127.0.0.1` sans authentification ni TLS : ne pas l’exposer sur le réseau.
- **Données / licences.** Les ressources `a5companion/data/itunesstored/*` sont dérivées de `hacktiv8` (MIT, Copyright (c) 2026 overcast302) — voir `THIRD_PARTY_hacktiv8_LICENSE.txt`. Le template SQL contient des métadonnées d’exemple héritées d’hacktiv8 (identifiants numériques de transaction, UUID de conteneur) sans identifiant d’appareil personnel ; ne pas les considérer comme des données de votre appareil.

## Tests

```bash
cd /mnt/c/dev/a5-companion
.venv/bin/python -m pytest          # 184 tests, hors ligne, aucune écriture appareil
# ou :
PYTHONPATH=. .venv/bin/python -m unittest discover -s tests -q
```

La suite est entièrement simulée (mock backend, faux modules `pymobiledevice3`, faux `AFC`, fichiers IPA synthétiques). Voir [`docs/TESTING.md`](docs/TESTING.md) pour la couverture exacte et ce qui n’a pas été testé sur matériel réel.

## Documentation

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — composants, flux de données, API, lanceur, sécurité.
- [`docs/DECISIONS.md`](docs/DECISIONS.md) — décisions techniques (ADR) et compromis.
- [`docs/HISTORY-A5.md`](docs/HISTORY-A5.md) — lignée `hacktiv8` → A5 iOS 9.3.5, correctifs, ce que la hacktivation est et n’est pas.
- [`docs/RUNNING.md`](docs/RUNNING.md) — lancement détaillé, dépannage.
- [`docs/TESTING.md`](docs/TESTING.md) — tests et limites de validation.
- [`docs/HACKTIVATION_WALKTHROUGH.md`](docs/HACKTIVATION_WALKTHROUGH.md) — parcours technique reproductible validé sur appareils réels.
- [`docs/PUBLIC_RELEASE_CHECKLIST.md`](docs/PUBLIC_RELEASE_CHECKLIST.md) — audit de publication v1.0.0.
- [`CHANGELOG.md`](CHANGELOG.md) — historique des versions.

## Licence et crédits

- **A5 Companion** : licence MIT (`LICENSE`).
- **hacktiv8** (ex-`A5_Bypass_OSS`, Copyright (c) 2026 overcast302) : logique d’hacktivation locale et templates MobileGestalt adaptés sous licence MIT (`THIRD_PARTY_hacktiv8_LICENSE.txt`).
- **pymobiledevice3** `11.55.0` (épinglé) : communication appareil ; **paramiko** : SSH optionnel (dépendance transitive de `pymobiledevice3`).
- Références de recherche citées sans code embarqué : Legacy-iOS-Kit, checkm8-a5, ipwndfu, iocaste (LukeZGD/staturnz), Carbon, Phoenix, EverPwnage. Aucun code GPL n’est inclus.
