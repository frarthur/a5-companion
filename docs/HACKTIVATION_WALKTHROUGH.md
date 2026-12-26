# Parcours reproductible — hacktivation locale A5 (WSL + usbipd)

Guide pas à pas pour reproduire le flux réel d’hacktivation locale A5 depuis **WSL 2 + `usbipd-win` + `usbmuxd`**, avec le backend `pymobiledevice3` d’A5 Companion.

Référence validée :

| Élément | Valeur |
| --- | --- |
| Appareil de référence | iPod touch 5 (`iPod5,1`), A5 `S5L8942` |
| CPID | `0x8942` (`35138` en décimal) |
| iOS / build | `9.3.5` / `13G36` |
| Backend | `pymobiledevice3` `11.55.0` |
| Commit de référence | `e1b8e64` (flux validé ; extrait dans la version autonome `v1.0.0`) |
| Chemin WSL du projet | `/mnt/c/dev/a5-companion` |
| Interface locale | `http://127.0.0.1:8765` |

> Ce parcours décrit le flux technique validé sur appareil (commit `e1b8e64`). La version `v1.0.0` (dépôt autonome `a5-companion`) guide ces mêmes étapes dans une interface en 6 étapes (`A5-Companion.bat`) avec pré-vol automatique, confirmations explicites, assistant jailbreak et installateur IPA ; les boutons et messages cités restent valables.

> **Note de sécurité et d’éthique**
>
> - Ce flux **modifie l’appareil** (écriture de payloads dans `Downloads`, cache `MobileGestalt`, redémarrages). À utiliser uniquement sur un appareil de recherche **vous appartenant** ou pour lequel vous avez une **autorisation explicite**. Respectez les lois et règlements applicables.
> - L’hacktivation locale **ne retire pas le verrou d’activation iCloud/Apple côté serveur** et **ne détache pas le compte Apple**. Elle ne permet pas de s’approprier un appareil perdu ou volé, ni de contourner l’association « Localiser » côté Apple.
> - Le flux n’effectue **aucun appel aux serveurs Apple** et ne collecte **aucun identifiant de compte**. Il ne génère pas de ticket d’activation serveur.
> - Le serveur web local écoute par défaut sur `127.0.0.1`, **sans authentification ni TLS** : ne l’exposez pas sur le réseau.
> - Les sorties brutes d’outils tiers ou d’anciennes versions peuvent contenir l’**ECID** (voire d’autres identifiants). Dans la version `v1.0.0`, `DeviceSnapshot.to_public_dict()`, l’interface et `/api/diagnostics` retirent l’ECID, et `scripts/probe_once.py` n’imprime que ce snapshot public. Ne publiez jamais de logs, captures ou sorties brutes contenant un ECID, un UDID, un numéro de série ou un identifiant Apple. Les exemples ci-dessous utilisent des valeurs génériques ou masquées.

---

## 1. Limites explicites du parcours

- **Hacktivation locale uniquement** : le flux adapte `itunesstored` / `MobileGestalt` (logique MIT `hacktiv8`) pour amener un appareil A5 en mode normal à `ShouldHactivate=true` puis `ActivationState=Activated` localement.
- **Pas de suppression iCloud côté serveur** : le compte Apple et « Localiser » restent associés côté Apple. L’appareil peut rester lié à un compte Apple ; seul le propriétaire légitime peut retirer cette association via Apple.
- **Pas de checkm8 A5 depuis WSL/Windows** : le checkm8 A5 (`0x8942`) nécessite un hôte USB dédié externe (Pico/RP2040 + firmware `8942.uf2`, ou Arduino + MAX3421E). A5 Companion ne fait que **détecter** un marqueur `PWND:[checkm8]` (handoff externe) ; il n’exécute aucun exploit checkm8 sur l’hôte.
- **Cible et versions** : module prévu pour les A5 `S5L8942` (`iPod5,1`, `iPad2,4`/`5`/`6`/`7`) ; l’UI autorise l’action sur la plage testée **iOS 9.3.5 / 9.3.6** (le module accepte 7.0–10.3.4, mais ce parcours est validé sur `iPod5,1` / `9.3.5` / `13G36`).
- **Mode normal obligatoire** : iOS doit être démarré et exposer `lockdownd`/AFC via `usbmuxd`. Un appareil en DFU ou en récupération ne peut pas suivre ce flux.
- **Wi-Fi requis** : le flux `itunesstored` a besoin que l’appareil ait du Wi-Fi actif (message d’erreur explicite du module en cas d’échec).
- **Écriture désactivée par défaut** : sans `--allow-write`, le serveur reste en lecture seule et refuse `/api/hacktivate` (HTTP 403).
- **Reboots** : le flux redémarre l’appareil **deux fois** (après dépôt des payloads, puis après `ShouldHactivate=true`). Chaque reboot coupe brièvement l’USB ; `usbipd --auto-attach` et `usbmuxd` doivent rester opérationnels.

---

## 2. Architecture du lien USB

```
Appareil A5 (mode normal, 05ac:12aa)
  -> câble USB
  -> Windows : usbipd-win (bind + attach --wsl --auto-attach)
  -> WSL 2 : vhci_hcd
  -> WSL : usbmuxd (/var/run/usbmuxd)
  -> pymobiledevice3 (USBMUXD_SOCKET_ADDRESS=/var/run/usbmuxd)
  -> A5 Companion (--backend pymobiledevice3)
```

Points clés :

- En mode normal, l’appareil apparaît côté Windows sous `05ac:12aa` (`Apple Mobile Device USB Composite Device`). En DFU, il apparaît généralement sous `05ac:1227` ; ce n’est **pas** le mode attendu ici.
- `scripts/run_wsl.sh` exporte automatiquement `USBMUXD_SOCKET_ADDRESS` vers `/var/run/usbmuxd` s’il n’est pas déjà défini :
  ```bash
  export USBMUXD_SOCKET_ADDRESS="${USBMUXD_SOCKET_ADDRESS:-/var/run/usbmuxd}"
  ```
  Sans cela, `pymobiledevice3` peut tenter une détection automatique sur un helper distant (`127.0.0.1:27015`) au lieu du socket local WSL.
- Pour toute commande Python lancée **hors** `scripts/run_wsl.sh` (par exemple `scripts/probe_once.py` ou un contrôle ponctuel), exportez explicitement `USBMUXD_SOCKET_ADDRESS=/var/run/usbmuxd`.

---

## 3. Préparation de l’environnement

### 3.1 Côté WSL : Python, dépendances, usbmuxd

1. Vérifier Python (3.10+ requis par le projet) :

   ```bash
   cd /mnt/c/dev/a5-companion
   python3 --version
   ```

2. Installer les dépendances du backend réel. Le projet `requirements.txt` épingle `pymobiledevice3==11.55.0`. L’environnement `.venv` du projet (ignoré par Git) est utilisable :

   ```bash
   cd /mnt/c/dev/a5-companion
   python3 -m venv .venv
   .venv/bin/python -m pip install -r requirements.txt
   .venv/bin/python -c 'import importlib.metadata as m; print(m.version("pymobiledevice3"))'
   ```

   Sortie attendue : `11.55.0`.

   Variante : installer dans le Python utilisateur WSL à la place :

   ```bash
   cd /mnt/c/dev/a5-companion
   python3 -m pip install -r requirements.txt
   ```

   `scripts/run_wsl.sh` **n’installe jamais** de dépendance automatiquement.

3. Vérifier que `usbmuxd` tourne dans WSL et que son socket existe :

   ```bash
   ls -l /var/run/usbmuxd
   pgrep -a usbmuxd
   ```

   Attendu : un socket de type `srw-rw-rw- ... /var/run/usbmuxd` et un processus `usbmuxd`.

   Si `usbmuxd` manque, installez-le via les paquets de votre distribution (par exemple `sudo apt-get update && sudo apt-get install -y usbmuxd`), puis démarrez le service (`sudo service usbmuxd start`, ou selon votre configuration WSL/systemd). Vérifiez à nouveau le socket avant de continuer.

### 3.2 Côté Windows : usbipd-win et visibilité de l’appareil

Dans un **PowerShell administrateur** (nécessaire pour `bind`/`attach` selon la version d’usbipd-win) :

1. Brancher l’appareil, le démarrer en **mode normal** (iOS lancé, pas DFU/récupération), puis lister les appareils :

   ```powershell
   usbipd list
   ```

   Repérer la ligne `05ac:12aa` (`Apple Mobile Device USB Composite Device`) et noter son `BUSID` (format `<BUSID>`, par exemple `X-Y`). Si la commande `usbipd` n’est pas reconnue, utilisez le chemin d’installation :

   ```powershell
   & "C:\Program Files\usbipd-win\usbipd.exe" list
   ```

2. Partager l’appareil une fois (état `Shared`) :

   ```powershell
   usbipd bind --busid <BUSID>
   ```

3. L’attacher à WSL avec ré-attachement automatique (état `Attached`) :

   ```powershell
   usbipd attach --wsl --busid <BUSID> --auto-attach
   ```

   `--auto-attach` est essentiel : il rattache l’appareil à WSL après chaque reset/reboot de l’appareil. Sans lui, le flux échouera après le premier redémarrage.

4. Vérifier que `usbipd list` indique bien `Attached` pour `05ac:12aa`. En cas de besoin, détacher puis rattacher :

   ```powershell
   usbipd detach --busid <BUSID>
   usbipd attach --wsl --busid <BUSID> --auto-attach
   ```

   Après un redémarrage de Windows ou un `wsl --shutdown`, l’attachement n’est pas garanti : refaites `usbipd attach --wsl --busid <BUSID> --auto-attach` et vérifiez `/var/run/usbmuxd` dans WSL.

> Ne partagez/attachez que le périphérique Apple cible. Ne touchez pas aux lignes clavier/souris/Bluetooth d’`usbipd list`.

---

## 4. Étape 1 — Lecture seule (aucune écriture)

Objectif : confirmer que l’appareil est visible en mode normal via `usbmuxd` et que le backend lit correctement `iPod5,1`, iOS `9.3.5`, build `13G36`, CPID `0x8942`, `ActivationState=Unactivated`.

### 4.1 Sonde CLI en lecture seule (`scripts/probe_once.py`)

```bash
cd /mnt/c/dev/a5-companion
PYTHONPATH=. USBMUXD_SOCKET_ADDRESS=/var/run/usbmuxd \
  .venv/bin/python scripts/probe_once.py
```

Si `pymobiledevice3` est installé dans le Python système WSL, remplacez `.venv/bin/python` par `python3`.

Attendu (extrait ; l’ECID est volontairement masqué ici) :

```python
{'connected': True, 'mode': 'normal', 'product_type': 'iPod5,1', 'product_version': '9.3.5', 'build_version': '13G36', 'cpid': 35138, 'ecid': '<ECID>', 'activation_state': 'Unactivated', 'jailbroken': False, 'pwned': False, 'backend': 'pymobiledevice3', 'note': 'Normal mode via lockdownd/usbmux'}
```

- Code de sortie `0` si `connected=True`, `1` sinon.
- `scripts/probe_once.py` est strictement en lecture seule : il appelle `PymobiledeviceBackend().probe()` et n’envoie aucune écriture.
- Ne copiez pas la valeur d’`ecid` dans un ticket, un commit ou un document public.
- En cas d’échec, la note contient par exemple `Timed out waiting for a normal-mode device via usbmux` ou `No normal-mode device visible via usbmux: ...` ; voir §7.

### 4.2 Interface web en lecture seule

```bash
cd /mnt/c/dev/a5-companion
A5_PYTHON=.venv/bin/python ./scripts/run_wsl.sh --backend pymobiledevice3
```

Sans `--allow-write`, le mode lecture seule est actif. Sortie shell attendue :

```text
[info] Mode lecture seule : aucune écriture sur l'appareil (ajoutez --allow-write pour activer l'hacktivation locale).
[info] Interface : http://127.0.0.1:8765  (Ctrl+C pour arrêter)
A5 Companion UI: http://127.0.0.1:8765
Press Ctrl+C to stop.
```

Ouvrir `http://127.0.0.1:8765` dans le navigateur (y compris Windows). L’UI scanne automatiquement au chargement et interroge `/api/state` toutes les 1,5 s.

Contrôles attendus en lecture seule :

- Pastille de mode : **`lecture seule`** ; bannière : **`Mode lecture seule`**.
- Carte **Appareil** : `connecté`, `Normal (iOS démarré)`, `iPod5,1`, `0x8942`, `9.3.5 (13G36)`, `Non activé (écran Hello / verrou)`, `Jailbreak non`, `PWND non`.
- Étape **Local hacktivation (Hello screen)** : `Bloqué` avec le détail `Read-only mode. Restart the application with --allow-write to enable local hacktivation.`
- Bouton **`Lancer l’hacktivation locale`** désactivé, libellé **`Hacktivation désactivée (lecture seule)`**.
- Journal : `Backend=pymobiledevice3 allow_write=False`, puis `Scanning device state...` et une ligne du type `Device: iPod5,1 iOS 9.3.5 (CPID 0x8942, state=Unactivated)`.

Arrêter le serveur avec `Ctrl+C` avant de passer à l’écriture.

---

## 5. Étape 2 — Écriture (hacktivation locale)

Prérequis avant de lancer :

- l’appareil est en mode normal, connecté en Wi-Fi, sur la batterie ou alimenté de façon stable ;
- `usbipd list` montre toujours `05ac:12aa` en `Attached` avec `--auto-attach` actif ;
- aucun autre processus n’utilise l’appareil (pas d’autre `a5companion`, pas d’autre outil `pymobiledevice3`/iTunes-like en parallèle).

Lancer le serveur en écriture :

```bash
cd /mnt/c/dev/a5-companion
A5_PYTHON=.venv/bin/python ./scripts/run_wsl.sh --backend pymobiledevice3 --allow-write
```

Sortie shell attendue :

```text
[attention] Mode ÉCRITURE activé : l'hacktivation locale peut modifier l'appareil et le redémarrer.
[attention] Elle ne retire pas le verrou iCloud côté serveur Apple et n'exécute pas checkm8 sur l'hôte.
[info] Interface : http://127.0.0.1:8765  (Ctrl+C pour arrêter)
A5 Companion UI: http://127.0.0.1:8765
Press Ctrl+C to stop.
```

Dans l’UI :

1. Vérifier la bannière **`Mode écriture autorisée`** et la pastille **`écriture autorisée`**.
2. Vérifier que l’étape d’hacktivation est **`Disponible`** et que le bouton **`Lancer l’hacktivation locale`** est actif.
3. Cliquer sur le bouton, puis confirmer la boîte de dialogue de garde-fou (`⚠️ Garde-fou hacktivation ... Continuer ?`).
4. **Ne débranchez pas l’appareil** et ne lancez pas d’autre action pendant toute la durée du flux (plusieurs minutes possibles). Le serveur répond `202 Accepted` puis exécute le flux en arrière-plan ; l’UI suit `busy`.

### 5.1 Journal attendu (cas nominal `13G36` avec template intégré)

Le journal de l’UI doit montrer, dans l’ordre :

```text
Local hacktivation requested.
Device: iPod5,1 iOS 9.3.5 (13G36)
Starting local hacktivation (itunesstored/MobileGestalt cache)...
Using built-in MobileGestalt template for build 13G36
Writing payload files to Downloads and rebooting device...
Writing Downloads/downloads.28.sqlitedb via chunked AFC...
Wrote Downloads/downloads.28.sqlitedb
Writing Downloads/patched.plist via AFC...
Wrote Downloads/patched.plist
Device reconnected; checking ShouldHactivate...
ShouldHactivate=true; rebooting device...
Waiting for activation...
Local hacktivation command finished.
```

Déroulé réel :

1. Ouverture d’une session `lockdownd` via `usbmux`, lecture des valeurs, détection `Unactivated`.
2. Construction du payload SQLite `downloads.28.sqlitedb` (122 880 octets pour `13G36`) et du template `patched.plist` (`CacheExtra` avec `a6vjPkzcRjrsXmniFsm0dg=true`).
3. Nettoyage de `Downloads`, écriture **AFC chunkée par 32 Kio** (`afc_write_chunked` : `fopen`/`fwrite(..., chunk_size=32768)`/`fclose`), puis redémarrage de l’appareil.
4. **Premier reboot** : l’appareil disparaît puis revient via `usbipd --auto-attach` / `usbmuxd`. `wait_for_device()` réessaie l’ouverture de session et une lecture `mobilegestalt(ProductType)` jusqu’à reconnexion (timeout 360 s). Les erreurs transitoires de type `ConnectionTerminatedError` ou timeout sont normales à ce stade.
5. Attente de 15 s, puis vérification `ShouldHactivate` jusqu’à 12 fois toutes les 5 s. Si vrai : `ShouldHactivate=true; rebooting device...` et **second reboot**.
6. `wait_for_activation()` attend la reconnexion, journalise `Waiting for activation...`, puis interroge `ActivationState` toutes les 5 s (timeout 180 s côté backend) jusqu’à `Activated`.
7. Retour au contrôleur : `Local hacktivation command finished.` ; l’UI se met à jour.

### 5.2 Journal attendu en cas de fallback cache (template non accepté)

Si le template intégré n’est pas accepté (ou si le build n’a pas de template), le module bascule sur le cache `MobileGestalt` de l’appareil :

```text
Template was not accepted; falling back to device cache.
Pulling device MobileGestalt cache...
Cache pulled; letting device rebuild the cache...
Writing payload files to Downloads and rebooting device...
Writing Downloads/downloads.28.sqlitedb via chunked AFC...
Wrote Downloads/downloads.28.sqlitedb
Writing Downloads/patched.plist via AFC...
Wrote Downloads/patched.plist
Device reconnected; checking ShouldHactivate...
```

Pour un build inconnu de `templates.json`, la ligne est :

```text
No built-in MobileGestalt template for build <build>; will pull the device cache
```

Ce chemin effectue un cycle supplémentaire (pull du cache, dépôt du payload de pull, reconnexion, attente de 30 s, puis dépôt du payload final et reboot). Il peut donc être plus long. Le nombre d’essais est de **5** (`DEFAULT_ATTEMPTS = 5`).

---

## 6. Gestion des redémarrages et de `usbipd --auto-attach`

- **Deux reboots sont normaux** : le premier après l’écriture des payloads, le second après `ShouldHactivate=true`. Un troisième passage peut survenir dans le chemin fallback cache.
- Pendant chaque reboot, `lockdownd`/`usbmux` se coupe : `ConnectionTerminatedError` peut apparaître dans les couches `pymobiledevice3`. Il est **attendu** pendant `restart()` (le code l’ignore explicitement) et pendant la reconnexion (`wait_for_device()` ferme le client en échec et réessaie toutes les 2 s).
- Vérifier côté Windows que l’appareil reste `Attached` :

  ```powershell
  & "C:\Program Files\usbipd-win\usbipd.exe" list
  ```

  Si l’état passe à `Not shared`/`Shared` ou si l’appareil n’est plus attaché après un reboot/replug :

  ```powershell
  & "C:\Program Files\usbipd-win\usbipd.exe" attach --wsl --busid <BUSID> --auto-attach
  ```

- Côté WSL, vérifier que le socket et le démon sont toujours présents :

  ```bash
  ls -l /var/run/usbmuxd
  pgrep -a usbmuxd
  ```

- Ne redémarrez pas `usbmuxd` ni WSL pendant une écriture si ce n’est pas nécessaire ; si le socket est resté bloqué après une reconnexion USB, un redémarrage de `usbmuxd` (`sudo service usbmuxd restart`) peut rétablir la visibilité, puis vérifiez en **lecture seule** avec `scripts/probe_once.py`.
- Si l’appareil redémarre en récupération/DFU au lieu du mode normal, le flux local ne peut pas continuer : revenir en mode normal (iOS démarré) et rescanner.

---

## 7. Dépannage des erreurs rencontrées

| Symptôme / message | Cause probable | Piste de résolution |
| --- | --- | --- |
| `Timed out waiting for a normal-mode device via usbmux` / `Timed out opening a lockdownd session via usbmux` / `Timed out reading lockdown values` | `usbmuxd` absent ou socket non utilisé ; appareil non attaché ; appareil en DFU/récupération ; autre processus bloquant l’accès | Vérifier `ls -l /var/run/usbmuxd` et `pgrep -a usbmuxd` dans WSL ; `usbipd list` puis `usbipd attach --wsl --busid <BUSID> --auto-attach` ; vérifier que l’appareil affiche l’iOS en mode normal ; s’assurer que `USBMUXD_SOCKET_ADDRESS=/var/run/usbmuxd` est bien défini (ou passer par `scripts/run_wsl.sh`, qui l’exporte par défaut). Si votre shell contient une valeur erronée, faites `unset USBMUXD_SOCKET_ADDRESS` avant de relancer. |
| `No normal-mode device visible via usbmux: ...` | Appareil absent, en DFU (`05ac:1227`) ou en récupération, câble/port instable, `usbmuxd` non démarré | Redémarrer l’appareil en mode normal ; utiliser un câble/port direct ; revérifier `usbipd list` (`05ac:12aa`) puis `usbmuxd`. |
| `ConnectionTerminatedError` pendant un reboot | L’appareil coupe la session `lockdownd` en redémarrant ; comportement attendu | Laisser `wait_for_device()` se reconnecter. Si l’erreur persiste ou si l’appareil ne revient jamais : vérifier `usbipd` (`Attached`) et `usbmuxd`, puis rattacher avec `--auto-attach`. |
| Écriture AFC bloquée / pas de ligne `Wrote Downloads/downloads.28.sqlitedb` | Ancienne version utilisant `set_file_contents()` : `pymobiledevice3` 11.55 peut envoyer tout le fichier (jusqu’à 1 Gio) en un seul paquet AFC WRITE, ce qui fige sur iOS 9 via usbipd/WSL pour les gros fichiers (dont `downloads.28.sqlitedb`, 122 880 octets) | Vérifier d’abord le commit : `git log --oneline -1` doit être `e1b8e64` ou plus récent (la version `v1.0.0` inclut `afc_write_chunked` avec `chunk_size=32768`). Vérifier la version de `pymobiledevice3` (`11.55.0`). Si un processus est resté bloqué, arrêter proprement (`Ctrl+C`), vérifier l’état de l’appareil en lecture seule, s’assurer qu’aucun autre processus n’utilise l’AFC, puis relancer. |
| `No built-in MobileGestalt template for build ...; will pull the device cache` | Build absent de `a5companion/data/itunesstored/templates.json` (ou build inconnu) | Comportement de fallback normal. Vérifier que l’appareil est bien en `9.3.5` build `13G36` (template présent) et que le Wi-Fi est actif. Ne pas modifier `templates.json` à la main. |
| `Template was not accepted; falling back to device cache.` | Le template intégré n’a pas conduit à `ShouldHactivate=true` après le premier cycle | Le module tente automatiquement le cache de l’appareil. Prévoir le temps supplémentaire (pull + 30 s + nouveau cycle) et vérifier le Wi-Fi. |
| `Failed to parse pulled MobileGestalt cache: ...` | Cache `MobileGestalt` récupéré illisible/incomplet (AFC ou reconnexion instable) | Vérifier la stabilité USB (`usbipd --auto-attach`, `usbmuxd`), le Wi-Fi et l’absence d’autre processus ; relancer le flux. |
| `Activation failed after multiple attempts. Make sure the target device is connected to Wi-Fi.` | 5 tentatives épuisées sans `ShouldHactivate=true` | Vérifier le Wi-Fi de l’appareil, la stabilité USB, l’état normal et rescanner ; relancer l’hacktivation. |
| `Device did not activate after reboot, please try again` | `ActivationState` n’est jamais passé à `Activated` dans le délai (180 s) après le second reboot | Vérifier le Wi-Fi et la reconnexion USB ; rescanner pour confirmer l’état ; relancer si l’appareil est toujours `Unactivated`. |
| `Device did not reconnect in time (...s)` / `Device did not reconnect while waiting for activation` | L’appareil n’est pas revenu via `usbmux` après reboot (usbipd détaché, `usbmuxd` arrêté, câble) | Vérifier `usbipd list` et rattacher avec `--auto-attach`, vérifier `/var/run/usbmuxd` et `usbmuxd`, puis rescanner. |
| `Unsupported iOS version for local hacktivation: ...` ou `Unsupported iOS version for itunesstored flow: (0,)` | Version hors plage ou illisible | L’UI n’autorise que `9.3.5`/`9.3.6`. Vérifier le couple modèle/iOS via la sonde lecture seule ; ne pas forcer sur une autre version dans ce parcours. |
| Bouton d’hacktivation grisé / `Read-only mode...` | Serveur lancé sans `--allow-write` | Relancer avec `--allow-write`, `A5_ALLOW_WRITE=1 ./scripts/run_wsl.sh`, ou le lanceur Windows `A5-Companion.bat` (confirmation explicite dans l’interface). |
| `Device already reports Activated; nothing to do.` / `Device already activated locally; nothing to do.` | L’appareil est déjà `Activated` localement | Aucune action nécessaire ; passer à la vérification finale. |
| `Erreur : le module pymobiledevice3 n'est pas installé pour ce Python.` | Le Python utilisé par `run_wsl.sh` (`A5_PYTHON`, sinon `.venv/bin/python` s’il existe, sinon `python3`) n’a pas `pymobiledevice3` | Installer avec `.venv/bin/python -m pip install -r requirements.txt` puis lancer avec `A5_PYTHON=.venv/bin/python` (ou le lanceur Windows), ou installer dans `python3`. Le script n’installe rien automatiquement. |
| `Serveur local injoignable` dans le navigateur | Processus `a5companion` arrêté ou port différent | Relancer le serveur et vérifier `http://127.0.0.1:8765`, ou choisir un autre port (`--port 8766`). |
| Port `8765` déjà utilisé | Un autre processus écoute déjà | Arrêter l’ancien processus ou utiliser `--port 8766`. |

---

## 8. Vérification finale

Le succès est établi par la combinaison suivante :

1. **Journal** : présence de `ShouldHactivate=true; rebooting device...`, puis `Waiting for activation...`, puis `Local hacktivation command finished.` (sans ligne `Hacktivation failed:` ni erreur affichée dans la bannière).
2. **UI** :
   - carte Appareil : Activation **`Activé (local)`** ;
   - étape **Local hacktivation (Hello screen)** : **`Terminé`**, détail `Device reports ActivationState=Activated locally.` ;
   - étape **Jailbreak assistant** : **`Manuel`** (l’étape avancée reste indisponible tant que l’appareil n’est pas jailbreaké) ;
   - bouton d’hacktivation désactivé avec `Déjà activé localement`.
3. **API locale** (sans identifiant personnel, l’UI/`/api/state` n’expose pas l’ECID) :

   ```bash
   curl -s http://127.0.0.1:8765/api/state | python3 -m json.tool
   ```

   Vérifier `"activation_state": "Activated"` dans `snapshot` et `"status": "done"` pour l’étape `hacktivation`.
4. **Sonde lecture seule** après le flux :

   ```bash
   cd /mnt/c/dev/a5-companion
   PYTHONPATH=. USBMUXD_SOCKET_ADDRESS=/var/run/usbmuxd \
     .venv/bin/python scripts/probe_once.py
   ```

   Attendu : `'activation_state': 'Activated'` et `'product_type': 'iPod5,1'`, `'product_version': '9.3.5'`, `'build_version': '13G36'`, `'cpid': 35138`. Masquez l’ECID avant tout partage.

5. **Contrôle ponctuel `ShouldHactivate` + `ActivationState`** (lecture seule). Pendant le flux, `ShouldHactivate=true` est journalisé avant le second reboot. Pour relire les deux valeurs après coup, sans écriture :

   ```bash
   cd /mnt/c/dev/a5-companion
   PYTHONPATH=. USBMUXD_SOCKET_ADDRESS=/var/run/usbmuxd \
     .venv/bin/python - <<'PY'
   import asyncio
   from pymobiledevice3.lockdown import create_using_usbmux
   from a5companion.legacy_hacktivation import (
       ItunesstoredHacktivation,
       _close_lockdown,
   )

   async def main():
       lockdown = await create_using_usbmux()
       try:
           state = await lockdown.get_value(key="ActivationState")
           should = await ItunesstoredHacktivation(
               log=lambda _: None
           ).should_hactivate(lockdown)
           print(f"ActivationState={state}")
           print(f"ShouldHactivate={should}")
       finally:
           await _close_lockdown(lockdown)

   asyncio.run(main())
   PY
   ```

   Le critère final est **`ActivationState=Activated`**. `ShouldHactivate=True` est l’indicateur intermédiaire observé dans le journal avant le second reboot (sa valeur après activation dépend de la persistance du cache patché).

6. **Limite de vérification** : `ActivationState=Activated` est un état **local** de l’appareil. Il ne signifie pas que le verrou iCloud/Apple est retiré côté serveur ni que le compte Apple est détaché. Pour cela, seul le propriétaire légitime peut agir via Apple.

---

## 9. Références internes

- `README.md` — vue d’ensemble, limites, crédits.
- `docs/RUNNING.md` — lancement bureau Windows (`A5-Companion.bat`, `launch_windows.ps1`), mock/réel, options `run_wsl.sh` / `run_windows.ps1`, scénarios.
- `docs/TESTING.md` — suite de tests (184 tests dans `v1.0.0` ; 48 lors de la validation initiale), couverture et limites.
- `scripts/run_wsl.sh` — lanceur WSL, export `USBMUXD_SOCKET_ADDRESS=/var/run/usbmuxd`.
- `scripts/probe_once.py` — sonde lecture seule.
- `a5companion/legacy_hacktivation.py` — `afc_write_chunked`, template/cache, `ShouldHactivate`, `wait_for_activation`.
- `a5companion/backends/pymobiledevice.py` — détection, lecture `lockdownd`, orchestration.
- `a5companion/data/itunesstored/` — `templates.json`, `payload.sql`, `payload_ios7.sql`.
- `THIRD_PARTY_hacktiv8_LICENSE.txt` — licence MIT du flux `hacktiv8` adapté.
