# Lancer A5 Companion (WSL / Windows)

Ce guide décrit le lancement local de l’interface web A5 Companion, en mode **mock** (sans appareil) ou avec le **backend réel** `pymobiledevice3`, depuis WSL ou Windows.

> Les scripts de lancement **n’installent aucune dépendance automatiquement**. Le backend réel nécessite une installation manuelle de `pymobiledevice3` dans WSL.

## Prérequis

- Python **3.10+** dans WSL (`python3 --version`).
- Bash dans WSL.
- Pour le lancement depuis Windows : `wsl.exe` et une distribution WSL (par défaut ou via `-Distro`).
- Pour le backend réel uniquement : `pymobiledevice3` installé manuellement dans WSL et l’appareil visible via usbmuxd/usbipd.
- Aucun paquet Python n’est requis pour le mode mock (serveur web en bibliothèque standard).

## Lancement rapide depuis WSL

```bash
cd /mnt/c/dev/apple-research/a5-companion
chmod +x scripts/run_wsl.sh        # optionnel si déjà exécutable
./scripts/run_wsl.sh
```

Par défaut :

- backend **mock** ;
- scénario **`locked_ipod`** ;
- mode **lecture seule** (aucune écriture appareil) ;
- écoute sur **`http://127.0.0.1:8765`** (ouvrir cette adresse dans le navigateur, y compris depuis Windows).

Si l’exécution directe est refusée : `bash scripts/run_wsl.sh`.

### Options et variables d’environnement

Les options de ligne de commande remplacent les variables d’environnement.

| Option | Variable | Défaut | Description |
| --- | --- | --- | --- |
| `--backend <nom>` | `A5_BACKEND` | `mock` | `mock`, `pymobiledevice3`, `auto` ou `real` (alias de `pymobiledevice3`). |
| `--scenario <nom>` | `A5_SCENARIO` | `locked_ipod` | Scénario du backend mock (voir liste ci-dessous). |
| `--allow-write` | `A5_ALLOW_WRITE=1` | désactivé | Autorise les écritures appareil (hacktivation locale). |
| `--host <adresse>` | `A5_HOST` | `127.0.0.1` | Adresse d’écoute du serveur local. |
| `--port <port>` | `A5_PORT` | `8765` | Port d’écoute. |
| `--help` | — | — | Affiche l’aide. |
| — | `A5_PYTHON` | `python3` | Interpréteur Python à utiliser. |

Exemples :

```bash
# Mock en lecture seule (défaut)
./scripts/run_wsl.sh

# Mock avec choix du scénario
./scripts/run_wsl.sh --scenario jailbroken_ipad
./scripts/run_wsl.sh --scenario none

# Écriture autorisée (hacktivation locale) en mock
./scripts/run_wsl.sh --allow-write
A5_ALLOW_WRITE=1 ./scripts/run_wsl.sh
A5_SCENARIO=pwned_dfu_ipod ./scripts/run_wsl.sh --allow-write

# Backend réel (après installation manuelle de pymobiledevice3)
./scripts/run_wsl.sh --backend pymobiledevice3 --allow-write
./scripts/run_wsl.sh --backend real --allow-write

# Changer de port
./scripts/run_wsl.sh --port 8766
```

> Remarque : dans `run_wsl.sh`, l’alias `real` est accepté pour `--backend` et correspond à `pymobiledevice3`.

Commande équivalente sans script :

```bash
PYTHONPATH=. python3 -m a5companion --backend mock --scenario locked_ipod --allow-write
```

## Lancement depuis Windows (PowerShell → WSL)

Le script `scripts/run_windows.ps1` appelle `wsl.exe`, convertit le chemin du projet en chemin WSL avec `wslpath`, puis exécute `scripts/run_wsl.sh`.

```powershell
cd C:\dev\apple-research\a5-companion

# Mock, lecture seule (défaut)
powershell -ExecutionPolicy Bypass -File .\scripts\run_windows.ps1

# Ou si l'exécution des scripts locaux est déjà autorisée
.\scripts\run_windows.ps1

# Écriture autorisée + scénario
.\scripts\run_windows.ps1 -AllowWrite -Scenario locked_ipod

# Backend réel dans une distribution précise
.\scripts\run_windows.ps1 -Backend pymobiledevice3 -AllowWrite -Distro Ubuntu

# Autre port
.\scripts\run_windows.ps1 -Port 8766
```

Paramètres :

| Paramètre | Défaut | Description |
| --- | --- | --- |
| `-Backend` | `mock` | `mock`, `pymobiledevice3`, `auto` ou `real` (alias de `pymobiledevice3`). |
| `-Scenario` | `locked_ipod` | Scénario mock. |
| `-AllowWrite` | désactivé | Active les écritures appareil (hacktivation locale). |
| `-BindHost` | `127.0.0.1` | Adresse d’écoute (transmise via `--host`). |
| `-Port` | `8765` | Port d’écoute. |
| `-Distro` | variable `A5_WSL_DISTRO`, sinon distribution WSL par défaut | Distribution WSL ciblée. |

Comportement :

- aucune installation de dépendance n’est effectuée ;
- si `-Distro` est omis, la distribution WSL par défaut est utilisée ;
- `Ctrl+C` arrête le serveur (et le processus WSL associé) ;
- ouvrir ensuite `http://127.0.0.1:8765` dans le navigateur Windows (le port localhost WSL2 est partagé avec Windows).

En cas de blocage par la politique PowerShell, `powershell -ExecutionPolicy Bypass -File ...` s’applique à cette seule commande, sans modifier la configuration globale.

## Scénarios mock

| Scénario | Appareil simulé | Comportement attendu dans l’UI |
| --- | --- | --- |
| `locked_ipod` | iPod touch 5 (`iPod5,1`), iOS 9.3.5, non activé | Détection OK ; hacktivation disponible si `--allow-write`, sinon bloquée en lecture seule. |
| `locked_ipad` | iPad mini 1 Wi-Fi (`iPad2,5`), non activé | Même workflow que `locked_ipod` sur cible iPad. |
| `activated_ipod` | iPod touch 5 déjà activé | Hacktivation « déjà activée » ; étape jailbreak manuelle. |
| `jailbroken_ipad` | iPad mini 1 activé + jailbreak | Étapes jailbreak et avancée disponibles. |
| `pwned_dfu_ipod` | iPod en DFU avec marqueur PWND | Handoff Pico/checkm8 externe signalé ; hacktivation bloquée car l’appareil n’est pas en mode normal. |
| `unsupported_a12` | Appareil A12 (`iPhone11,8`, CPID `0x8020`) | Non pris en charge par ce workflow A5. |
| `none` | Aucun appareil | Aucun appareil détecté ; hacktivation bloquée. |

Le scénario peut être changé à chaud depuis la carte **Mode démo (mock)** de l’interface (liste déroulante + **Appliquer**).

## Backend réel (WSL)

1. Installer `pymobiledevice3` **manuellement** dans le Python WSL utilisé :

   ```bash
   cd /mnt/c/dev/apple-research/a5-companion
   python3 -m pip install -r requirements.txt
   ```

2. Rendre l’appareil visible dans WSL via `usbmuxd` (par exemple avec `usbipd` côté Windows et `usbmuxd` côté WSL). L’appareil doit être démarré en **mode normal** (iOS lancé) pour exposer `lockdownd`/AFC.
3. Lancer :

   ```bash
   ./scripts/run_wsl.sh --backend pymobiledevice3            # lecture seule (scan uniquement)
   ./scripts/run_wsl.sh --backend pymobiledevice3 --allow-write
   ```

Si `pymobiledevice3` manque, `run_wsl.sh` s’arrête avec un message explicite pour le backend `pymobiledevice3` (et prévient puis bascule sur mock pour `auto`). Le script ne lance jamais `pip install`.

## Limites et précautions

- **Lecture seule par défaut.** Sans `--allow-write` (ou `-AllowWrite` / `A5_ALLOW_WRITE=1`), le serveur refuse `/api/hacktivate` (HTTP 403) et le bouton d’hacktivation reste désactivé avec un message de garde-fou.
- **Pas de suppression serveur iCloud.** L’hacktivation locale retire l’écran de verrouillage local côté appareil, mais **ne retire pas le verrou d’activation iCloud/Apple côté serveur** et **ne détache pas le compte Apple**. Le compte Apple/« Localiser » reste associé côté serveur Apple.
- **Pas de checkm8 hôte.** Le checkm8 A5 n’est pas exécuté depuis WSL/Windows ; l’application détecte uniquement `PWND:[checkm8]` pour un handoff matériel externe (Pico/RP2040). Un DFU pwned nécessite ce matériel externe.
- **Écriture destructive.** L’hacktivation locale modifie l’appareil (payload `itunesstored`/MobileGestalt), nécessite du Wi-Fi et redémarre l’appareil. À réserver à un appareil de recherche possédé et autorisé.
- **Cible.** Workflow prévu pour les appareils A5 `S5L8942` (iPod touch 5, iPad mini 1) sur iOS 9.3.5/9.3.6 testés. Le module d’hacktivation local accepte la plage iOS 7.0–10.3.4, mais l’UI bloque l’action hors de la plage testée 9.3.5/9.3.6.
- **Pas de collecte d’identifiants.** Aucun appel serveur Apple, aucune donnée de compte ; l’UI n’affiche pas l’UDID/ECID complet.
- **Serveur local.** Écoute par défaut sur `127.0.0.1` sans authentification ni TLS : ne pas l’exposer sur `0.0.0.0` sans isolation réseau adaptée.
- **Un seul processus par port.** En cas de port occupé, utiliser `--port 8766` (ou `-Port 8766` côté Windows).

## Vérifier l’installation

```bash
cd /mnt/c/dev/apple-research/a5-companion
PYTHONPATH=. python3 -m unittest discover -s tests -q
```

## Dépannage

| Symptôme | Piste |
| --- | --- |
| `wsl.exe est introuvable` | Installer/activer WSL, vérifier `wsl --install` et `wsl -l -v`. |
| `wslpath a échoué` | Vérifier `-Distro` / `wsl -l -v` et que le projet est sur un disque visible depuis WSL. |
| `Permission denied` sur `run_wsl.sh` | `chmod +x scripts/run_wsl.sh` ou lancer avec `bash scripts/run_wsl.sh`. |
| Erreur `\r` / mauvais interpréteur | Le fichier a été converti en CRLF : `sed -i 's/\r$//' scripts/run_wsl.sh`. |
| `pymobiledevice3 is not installed` | Installer manuellement dans WSL : `python3 -m pip install -r requirements.txt`, ou rester en `--backend mock`. |
| `No normal-mode device visible via usbmux` | Vérifier le câble, passer l’appareil en mode normal, vérifier `usbmuxd`/`usbipd` dans WSL. |
| Le bouton hacktivation est grisé | Lecture seule, appareil non détecté/non cible, mode DFU/Récupération, iOS hors plage, ou opération en cours : lire le message sous le bouton et l’étape correspondante. |
| Bannière « Serveur local injoignable » | Le processus `a5companion` n’est plus lancé ou le port a changé ; relancer le script. |
| Port déjà utilisé | `--port 8766` / `-Port 8766`. |
| Script PowerShell bloqué par la politique d’exécution | `powershell -ExecutionPolicy Bypass -File .\scripts\run_windows.ps1 ...`. |
