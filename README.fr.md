<p align="right"><a href="README.md"><kbd>&nbsp;🇬🇧&nbsp;English</kbd></a></p>

# A5 Companion

Assistant local de bureau pour les appareils Apple A5 (S5L8942) sous iOS 9.3.5/9.3.6 : iPod touch 5 et iPad mini 1. Il guide le branchement de l'appareil, l'hacktivation locale, la vérification du jailbreak et l'installation d'IPA, sans appel réseau ni compte. L'interface est en français.

## Fonctionnalités

- Assistant en six étapes : branchement, pré-vol, scan, hacktivation, jailbreak, IPA
- Hacktivation locale via `itunesstored` et `MobileGestalt`
- Assistant jailbreak : détecte Cydia, SSH, AFC2, Filza, `ipainstaller`
- Validation locale des IPA (ARM 32 bits, `MinimumOSVersion` ≤ 9.3.6)
- Transfert d'IPA par AFC2 ou AFC média, installation `ipainstaller` optionnelle en SSH
- Backend simulé avec scénarios pour les démos hors ligne et les tests

## Prérequis

- Windows avec WSL 2 (Ubuntu) et Python 3.10+
- [`usbipd-win`](https://github.com/dorssel/usbipd-win) pour partager l'appareil USB avec WSL
- Appareil Apple A5 sous iOS 9.3.5/9.3.6, Wi-Fi activé, branché en USB
- `pymobiledevice3==11.55.0` et `paramiko` dans l'environnement virtuel WSL

## Installation

Dans WSL, depuis le dépôt cloné :

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

## Utilisation

Sous Windows, double-cliquez sur `A5-Companion.bat` (ou lancez `powershell -ExecutionPolicy Bypass -File .\scripts\launch_windows.ps1`). Le lanceur démarre le serveur local dans WSL sur `http://127.0.0.1:8765`, l'ouvre dans une fenêtre applicative et active le mode écriture, avec une confirmation explicite avant chaque écriture sur l'appareil. `A5-Companion-Stop.bat` arrête le serveur.

```powershell
.\A5-Companion.bat --backend mock    # démo hors ligne, sans appareil
.\A5-Companion.bat --read-only       # scan, pré-vol et validation uniquement
```

Serveur sans fenêtre, en lecture seule par défaut ; ajoutez `--allow-write` pour les actions qui modifient l'appareil :

```bash
.venv/bin/python -m a5companion --backend pymobiledevice3 --allow-write
# puis ouvrir http://127.0.0.1:8765
```

## Configuration

| Variable | Rôle |
| --- | --- |
| `A5_BACKEND` | Backend pour `scripts/run_wsl.sh` : `mock`, `pymobiledevice3` ou `auto` |
| `A5_ALLOW_WRITE` | Mettre `1` pour autoriser les écritures sur l'appareil avec `scripts/run_wsl.sh` |
| `A5_SSH_PASSWORD` | Mot de passe root SSH de l'appareil (défaut `alpine`) |
| `A5_SCENARIO` / `A5_PORT` | Scénario simulé et port du serveur pour `scripts/run_wsl.sh` |

Le serveur écoute sur `127.0.0.1` sans authentification ni TLS. L'hacktivation locale ne retire pas le verrou d'activation Apple/iCloud, et le jailbreak se fait sur l'appareil, par exemple avec Carbon dans Safari.

## Licence

MIT
