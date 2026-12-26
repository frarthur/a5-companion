# Lancer A5 Companion (Windows / WSL / CLI)

Ce guide couvre le lancement bureau Windows (recommandé), le lancement WSL, la ligne de commande headless, le backend réel et le dépannage. Les scripts **n’installent aucune dépendance automatiquement**.

## 1. Prérequis

- Python **3.10+** dans WSL (`python3 --version`).
- `wsl.exe` et une distribution WSL 2 (Ubuntu par défaut ou `A5_WSL_DISTRO` / `-Distro`).
- Pour le backend réel : `pymobiledevice3==11.55.0` (+ `paramiko`) dans le `.venv` WSL, `usbipd-win` côté Windows, `usbmuxd` dans WSL, câble USB de données.
- Aucun paquet n’est requis pour le mode **mock** (serveur et UI en bibliothèque standard).

Installation initiale dans WSL :

```bash
cd /mnt/c/dev/a5-companion        # adaptez au chemin de votre clone
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
chmod +x scripts/run_wsl.sh scripts/launch_from_windows.sh
```

## 2. Lancement bureau Windows (recommandé)

### Double-clic

Lancez **`A5-Companion.bat`** à la racine du dépôt. Le fichier :

1. convertit le chemin du projet en chemin WSL (`wslpath -a -u`) ;
2. appelle `scripts/launch_from_windows.sh`, qui exécute `python -m a5companion.launch` avec `.venv/bin/python` (ou `python3` à défaut) ;
3. le lanceur démarre le serveur local dans WSL s’il ne tourne pas déjà (instance unique), attend `/api/state` (30 s max), puis ouvre une fenêtre application Edge/Chrome (`--app=http://127.0.0.1:8765`) ou, à défaut, le navigateur par défaut.

```bat
A5-Companion.bat
A5-Companion.bat --backend mock --port 8766
A5-Companion.bat --read-only
A5-Companion-Stop.bat
```

- Par défaut, le lanceur démarre avec **écriture autorisée** (`--allow-write`) : la bannière « Mode écriture autorisée » s’affiche et chaque écriture demande une confirmation explicite. Ajoutez `--read-only` pour un démarrage en lecture seule.
- `--backend auto` (défaut) : `pymobiledevice3` s’il est disponible dans le `.venv`, sinon repli `mock` (journalisé). `--backend mock` force la démo ; `--backend pymobiledevice3` (ou `real`) force le réel.
- Le serveur tourne en arrière-plan ; fermer la fenêtre ne l’arrête pas. Utilisez **`A5-Companion-Stop.bat`** (ou `python -m a5companion.launch --stop --port <port>`).
- Journaux et PID : `~/.cache/a5companion/server-<port>.log` et `server-<port>.pid` dans WSL. Profil navigateur dédié : `~/.cache/a5companion/browser-profile`.
- Variable `A5_WSL_DISTRO=Ubuntu` pour cibler une distribution précise ; `A5_BROWSER=/chemin/vers/navigateur` pour forcer le navigateur ; `A5_STATE_DIR` pour changer le répertoire d’état.

### PowerShell

```powershell
cd C:\dev\a5-companion

# Lanceur bureau (équivalent du .bat)
powershell -ExecutionPolicy Bypass -File .\scripts\launch_windows.ps1
.\scripts\launch_windows.ps1 -Backend mock -ReadOnly
.\scripts\launch_windows.ps1 -Backend pymobiledevice3 -Port 8766
.\scripts\launch_windows.ps1 -NoWindow          # serveur seulement
.\scripts\launch_windows.ps1 -Status            # état JSON
.\scripts\launch_windows.ps1 -Stop              # arrêt propre
.\scripts\launch_windows.ps1 -Distro Ubuntu

# Ancien lanceur serveur (premier plan, Ctrl+C pour arrêter)
powershell -ExecutionPolicy Bypass -File .\scripts\run_windows.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\run_windows.ps1 -Backend pymobiledevice3 -AllowWrite -Distro Ubuntu
```

| Paramètre `launch_windows.ps1` | Défaut | Description |
| --- | --- | --- |
| `-Backend` | `auto` | `auto`, `mock`, `pymobiledevice3`, `real`. |
| `-Port` | `8765` | Port local. |
| `-ReadOnly` | désactivé | Démarre en lecture seule. |
| `-NoWindow` | désactivé | N’ouvre pas de fenêtre navigateur. |
| `-Stop` / `-Status` | — | Arrête / interroge le serveur. |
| `-Distro` | `A5_WSL_DISTRO` sinon défaut | Distribution WSL. |

`scripts/run_windows.ps1` reste disponible : il exécute `scripts/run_wsl.sh` au premier plan (défaut : mock, lecture seule). Ses paramètres sont `-Backend`, `-Scenario`, `-AllowWrite`, `-BindHost`, `-Port`, `-Distro`.

## 3. WSL : lanceur et scripts

```bash
cd /mnt/c/dev/a5-companion

# Lanceur bureau/serveur (WSL)
.venv/bin/python -m a5companion.launch                       # serveur + fenêtre app, écriture autorisée
.venv/bin/python -m a5companion.launch --read-only --no-window
.venv/bin/python -m a5companion.launch --backend mock --no-window
.venv/bin/python -m a5companion.launch --status
.venv/bin/python -m a5companion.launch --stop

# Script WSL existant (défaut : mock, locked_ipod, lecture seule)
./scripts/run_wsl.sh
./scripts/run_wsl.sh --scenario jailbroken_ipad
./scripts/run_wsl.sh --allow-write
A5_BACKEND=pymobiledevice3 A5_ALLOW_WRITE=1 ./scripts/run_wsl.sh --port 8766
```

`run_wsl.sh` utilise `.venv/bin/python` s’il existe (sinon `python3` ou `A5_PYTHON`) et exporte `USBMUXD_SOCKET_ADDRESS=/var/run/usbmuxd` s’il n’est pas déjà défini. Options : `--backend`, `--scenario`, `--allow-write`, `--host`, `--port`, `--help`.

## 4. Ligne de commande directe (headless)

```bash
cd /mnt/c/dev/a5-companion
PYTHONPATH=. .venv/bin/python -m a5companion --backend mock --scenario locked_ipod --allow-write
# ouvrir http://127.0.0.1:8765

# Lecture seule (défaut sans --allow-write)
PYTHONPATH=. .venv/bin/python -m a5companion --backend pymobiledevice3
PYTHONPATH=. .venv/bin/python -m a5companion --backend real --port 8766

# Écriture autorisée
PYTHONPATH=. .venv/bin/python -m a5companion --backend pymobiledevice3 --allow-write
```

| Option | Défaut | Description |
| --- | --- | --- |
| `--backend` | `auto` | `auto`, `mock`, `pymobiledevice3`, `real` (alias). |
| `--scenario` | `locked_ipod` | Scénario mock. |
| `--host` | `127.0.0.1` | Adresse d’écoute (ne pas exposer). |
| `--port` | `8765` | Port d’écoute. |
| `--allow-write` | désactivé | Autorise hacktivation et transfert IPA (`403` sinon). |
| `--version` | — | Affiche `1.0.0`. |

## 5. Backend réel : préparation de l’appareil

1. **Appareil** : allumé sous iOS (écran Hello ou accueil), Wi-Fi actif sur l’appareil **et** sur le PC, câble USB de données direct. Pour l’iPad, accepter « Faire confiance à cet ordinateur ? ».
2. **Windows** :

   ```powershell
   usbipd list
   usbipd bind --busid <BUSID>                                  # une fois, administrateur
   usbipd attach --wsl --busid <BUSID> --auto-attach            # auto-attach obligatoire pour les reboots
   ```

   En cas d’état `Shared (forced)` : `Restart-Service usbipd` (administrateur) puis `usbipd attach --wsl --busid <BUSID> --auto-attach`. Si le service « Apple Mobile Device » tourne, l’arrêter pendant l’opération. Ces actions sont proposées (avec UAC) à l’étape 2 de l’interface ; les commandes restent copiables.
3. **WSL** : `usbmuxd` doit tourner et exposer `/var/run/usbmuxd`. Vérifier `lsusb` (attendu : `05ac:12aa` pour l’iPod, `05ac:12ab` pour l’iPad) et le socket.
4. **Lancer** `A5-Companion.bat` ou `./scripts/run_wsl.sh --backend pymobiledevice3 --allow-write`. Le pré-vol et le scan se lancent automatiquement. Vérifier : `iPod5,1` ou `iPad2,5`, iOS `9.3.5`/`9.3.6`, CPID `0x8942`, `Unactivated`.
5. **Hacktivation** : étape 4, bouton « Lancer l’hacktivation locale… », confirmer. Suivre les 5 jalons (payload → écriture AFC + reboot → ShouldHactivate → second reboot → Activated). Durée typique : quelques minutes, avec deux redémarrages.
6. **Jailbreak** : étape 5, suivre Carbon via Safari puis iocaste/outils ; « Revérifier la détection ».
7. **IPA** : étape 6, déposer un `.ipa` 32-bit, vérifier la validation, confirmer le transfert.

Vérification en lecture seule hors interface (le snapshot public n’affiche pas l’ECID ; ne publiez pas les sorties d’outils de diagnostic) :

```bash
PYTHONPATH=. USBMUXD_SOCKET_ADDRESS=/var/run/usbmuxd .venv/bin/python scripts/probe_once.py
```

## 6. Scénarios mock

| Scénario | Appareil simulé | Comportement attendu |
| --- | --- | --- |
| `locked_ipod` | iPod touch 5, iOS 9.3.5, non activé | Scan OK ; hacktivation disponible en écriture, bloquée en lecture seule. |
| `locked_ipad` | iPad mini 1 Wi-Fi, non activé | Idem. |
| `activated_ipod` | iPod touch 5 activé | Hacktivation « déjà activée » ; étape jailbreak manuelle. |
| `jailbroken_ipad` | iPad mini 1 activé + jailbreak complet (Cydia, SSH, AFC2, iocaste, AppSync, OpenSSH, Filza, ipainstaller) | Jailbreak détecté ; IPA simulé transféré + installé + nettoyé. |
| `partial_jailbreak_ipad` | iPad activé, Cydia présente mais SSH/AFC2 inactifs | Jailbreak non actif ; invite à relancer Carbon ; IPA transféré sans installation automatique. |
| `pwned_dfu_ipod` | iPod en DFU avec marqueur PWND | Handoff Pico/checkm8 externe signalé ; hacktivation bloquée (pas en mode normal). |
| `unsupported_a12` | Appareil A12 (`iPhone11,8`, `0x8020`) | Non pris en charge. |
| `none` | Aucun appareil | Aucun appareil détecté. |

Le scénario se change à chaud via la carte **Mode démo (mock)** de l’interface.

## 7. Dépannage

| Symptôme | Piste |
| --- | --- |
| `WSL est introuvable` / `wslpath a échoué` | Vérifier `wsl -l -v`, `-Distro` / `A5_WSL_DISTRO`. |
| `Le port 8765 est déjà utilisé par un autre programme` | `A5-Companion.bat --port 8766` (ou `-Port 8766`). |
| Le serveur ne démarre pas | Lire `~/.cache/a5companion/server-<port>.log` ; relancer `A5-Companion.bat` (le message d’erreur affiche les dernières lignes). |
| `wsl.exe` refuse le répertoire UNC | Lancer depuis `C:\dev\a5-companion` (ou un lecteur local), pas depuis `\\wsl.localhost\...` en ligne de commande. Le `.bat` gère le chemin via `wslpath`. |
| Étape 2 : `usbipd_device` en échec | Suivre la commande affichée : `usbipd bind`/`attach --auto-attach` ; état `Shared (forced)` → redémarrer `usbipd`. |
| Étape 2 : `wsl_usb_visible` en échec | L’appareil est partagé mais pas attaché, ou en DFU/Récupération. Attacher, puis vérifier `lsusb`. |
| Étape 2 : `amds_conflict` en avertissement | Arrêter « Apple Mobile Device » (bouton UAC ou `Stop-Service`). |
| Étape 2 : socket `usbmuxd` absent | `sudo service usbmuxd restart` (ou `sudo usbmuxd -f`) dans WSL. |
| Hacktivation bloquée en attente de reconnexion | `usbipd attach --auto-attach` manquant ou lien perdu ; vérifier `usbipd list` et `lsusb` après le reboot. Le Wi-Fi doit être actif sur l’appareil. |
| Timeout `No normal-mode device visible via usbmux` | Appareil non attaché à WSL, mode DFU/Récupération, dialogue de confiance en attente, ou service Apple Mobile Device en conflit. |
| `pymobiledevice3 is not installed` | `.venv/bin/python -m pip install -r requirements.txt`, ou rester en mock. |
| Le bouton hacktivation est grisé | Lire le message sous le bouton (lecture seule, appareil absent/non cible, DFU, iOS hors plage, opération en cours). |
| « Serveur local injoignable » dans l’UI | Le serveur s’est arrêté ou le port diffère ; relancer le lanceur. |
| Navigateur par défaut au lieu d’une fenêtre app | Edge/Chrome introuvable à l’emplacement standard : définir `A5_BROWSER=/chemin/msedge.exe`. |
| Script PowerShell bloqué | `powershell -ExecutionPolicy Bypass -File .\scripts\launch_windows.ps1 ...`. |

## 8. Limites et précautions

- **Lecture seule par défaut en CLI** ; le lanceur Windows active l’écriture avec bannière et confirmations. Le serveur écoute sur `127.0.0.1` sans auth ni TLS.
- **Pas de suppression iCloud côté serveur**, pas d’Apple ID détaché, pas de checkm8 hôte, jailbreak manuel, IPA 32-bit uniquement, baseband non traitée. Voir `README.md` et `docs/HISTORY-A5.md`.
- **Identifiants** : l’UI et `/api/diagnostics` n’exposent ni UDID, ni ECID, ni numéro de série. `scripts/probe_once.py` n’affiche que le snapshot public, mais ne publiez jamais de sortie de diagnostic brute sans vérification.
