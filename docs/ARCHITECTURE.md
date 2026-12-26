# Architecture — A5 Companion 1.0.0

Ce document décrit l’organisation du code, les flux de données et le modèle de sécurité de l’application. Tout le runtime est en Python standard + `pymobiledevice3` (backend réel) + `paramiko` (SSH optionnel) ; aucune ressource externe n’est chargée par l’interface.

## 1. Vue d’ensemble

```text
┌──────────────────────────── Windows ────────────────────────────┐
│  A5-Companion.bat / scripts\launch_windows.ps1                  │
│        │ wsl.exe                                                │
│        ▼                                                        │
│  Fenêtre application Edge/Chrome (--app=http://127.0.0.1:8765)  │
│  ou navigateur par défaut                                       │
│        │ HTTP local (127.0.0.1)                                 │
│  usbipd.exe list / powershell.exe Get-Service  ◄── interop WSL  │
└────────┼────────────────────────────────────────────────────────┘
         │
┌────────┼────────────────────── WSL 2 (Ubuntu) ──────────────────┐
│  python -m a5companion.launch   (launcher.py → launch.py)       │
│        │ démarre en détaché, fichier PID, attend /api/state     │
│        ▼                                                        │
│  python -m a5companion [--backend auto|mock|pymobiledevice3]    │
│        │                                                        │
│  server.py  (ThreadingHTTPServer, statique + API JSON)          │
│        │                                                        │
│  controller.py  (état, journal, verrou busy, orchestration)     │
│     ├── wizard.py       parcours 6 étapes + progression         │
│     ├── preflight.py    diagnostics usbipd/usbmuxd + fix ciblés │
│     ├── jailbreak.py    détection composants + guide français   │
│     ├── ipa.py          validation Mach-O/ZIP + upload AFC      │
│     ├── state_machine.py état du workflow (5 étapes historiques)│
│     └── backends/
│           ├── mock.py           8 scénarios déterministes       │
│           └── pymobiledevice.py lockdownd/AFC/AFC2/SSH          │
│                 └── legacy_hacktivation.py  flux itunesstored   │
│        │ usbmuxd (/var/run/usbmuxd)                             │
└────────┼────────────────────────────────────────────────────────┘
         ▼
   Appareil A5 0x8942 (iPod5,1 / iPad2,5) — iOS 9.3.5/9.3.6
```

## 2. Modules

| Fichier | Rôle | Dépendances |
| --- | --- | --- |
| `a5companion/__main__.py` | CLI : `--backend`, `--scenario`, `--host`, `--port`, `--allow-write`, `--version`. | stdlib |
| `a5companion/models.py` | `DeviceSnapshot` (dont `components`), `WorkflowStep`, `LogEntry` ; constantes cibles (`TARGET_CPID=0x8942`, `TARGET_MODELS`, `TARGET_IOS`). `to_public_dict()` retire l’ECID. | stdlib |
| `a5companion/state_machine.py` | Ancien workflow à 5 étapes (`detect`, `hacktivation`, `jailbreak`, `advanced`, `pico`) conservé pour compatibilité API/tests. | models |
| `a5companion/wizard.py` | Parcours guidé à 6 étapes, garde-fou d’hacktivation, contrôles de validation, progression 5 étapes dérivée des logs. | models |
| `a5companion/preflight.py` | Pré-vol en lecture seule : parse `usbipd list`, `lsusb`, JSON PowerShell des services ; rapport structuré ; actions correctives sur liste blanche. | stdlib |
| `a5companion/jailbreak.py` | Parse dpkg, catalogue de composants, phases, guide français (Carbon, iocaste, AppSync, OpenSSH, Filza), commandes SSH/`ipainstaller`. | models |
| `a5companion/ipa.py` | Lecture ZIP + `Info.plist` + en-têtes Mach-O (thin/fat/fat64) ; validation 32-bit/iOS 9 ; nettoyage de noms ; écriture AFC par blocs. | stdlib |
| `a5companion/legacy_hacktivation.py` | Flux `hacktiv8` adapté : construction SQLite, template MobileGestalt, `afc_write_chunked`, redémarrages, `ShouldHactivate`, attente d’activation. | `pymobiledevice3` (imports paresseux) |
| `a5companion/backends/mock.py` | Scénarios déterministes (`locked_ipod`, `locked_ipad`, `activated_ipod`, `jailbroken_ipad`, `partial_jailbreak_ipad`, `pwned_dfu_ipod`, `unsupported_a12`, `none`) ; simule hacktivation et installation IPA. | models |
| `a5companion/backends/pymobiledevice.py` | Backend réel : `probe`, `hacktivate`, `install_ipa`, détection SSH/AFC2/dpkg, `_ssh_exec` (paramiko). | `pymobiledevice3==11.55.0`, `paramiko` |
| `a5companion/controller.py` | État applicatif, journal (200 entrées, 80 exposées), verrou `busy`, cache pré-vol, session IPA, `public_state()`, `diagnostics()`. | tous les modules métier |
| `a5companion/server.py` | Serveur HTTP local ; routes statiques et API ; upload IPA en flux ; arrêt propre. | stdlib |
| `a5companion/launch.py` | Lanceur : instance unique, démarrage détaché, attente santé, fenêtre `--app=`, arrêt, statut. | stdlib + interop WSL |
| `a5companion/static/*` | UI française : `index.html`, `style.css`, `app.js`, `favicon.svg`. | Aucune ressource externe |
| `a5companion/data/itunesstored/*` | `payload.sql`, `payload_ios7.sql`, `templates.json` (dérivés de hacktiv8, MIT). | — |
| `scripts/` | `run_wsl.sh`, `run_windows.ps1`, `launch_windows.ps1`, `launch_from_windows.sh`, `probe_once.py`. | Bash / PowerShell |

## 3. Flux principaux

### 3.1 Démarrage et état

1. Le lanceur (ou l’utilisateur) démarre `python -m a5companion`. `AppController` est créé avec le backend choisi et `allow_write`.
2. L’UI charge `/api/state`, puis lance automatiquement `POST /api/scan` et `POST /api/preflight/refresh` (lecture seule) pour afficher l’état réel.
3. `public_state()` construit à la volée : snapshot public (sans ECID), pas du workflow, journal, pré-vol en cache, dernier résultat IPA, état jailbreak, progression d’hacktivation et vue `wizard`.
4. Le polling `/api/state` (1,5 s, 0,7 s pendant une opération) met à jour l’interface.

### 3.2 Pré-vol

- `preflight.run_preflight(runner, env, socket_path, …)` exécute uniquement des lectures : `usbipd.exe list`, `lsusb` (ou `/sys/bus/usb/devices`), `Get-Service` via PowerShell, `stat` du socket `usbmuxd`, `importlib.util.find_spec("pymobiledevice3")`.
- Le lanceur de commandes (`SubprocessRunner`) transforme une commande absente ou un timeout en résultat `available=False` sans lever d’exception.
- Chaque contrôle produit `{id, title, status (ok|warn|fail|info|unknown), detail, fix[], action, busid, elevated}`.
- `POST /api/preflight/fix` accepte uniquement `restart_usbipd`, `stop_amds`, `bind`, `attach`. Le `busid` est validé par `^\d+-\d+(?:\.\d+)*$` ; les actions élevées passent par `Start-Process powershell -Verb RunAs -Wait` (invite UAC). Le serveur n’exécute jamais de commande arbitraire.

### 3.3 Hacktivation

```text
UI: clic « Lancer l'hacktivation » → modale de confirmation explicite
  → POST /api/hacktivate (403 si !allow_write, 409 si busy)
  → thread worker → controller.hacktivate()
      vérifie connected / cible 0x8942 / mode normal / iOS 9.3.5|9.3.6 / non activé
      → backend.hacktivate(log)
          → ItunesstoredHacktivation.run(lockdown)
              build_db_from_sql(payload.sql) → 122 880 octets
              build_template(build) → patched.plist (ShouldHactivate=true)
              push_payload: AFC Downloads/*, afc_write_chunked 32 Kio
              restart() → wait_for_device() → should_hactivate() (12 × 5 s)
              ShouldHactivate=true → restart()
          → wait_for_activation() (poll ActivationState toutes les 5 s, 180 s max)
          → probe() → snapshot Activated (composants si jailbroken)
      → log, snapshot mis à jour, busy=False
UI: progression dérivée des logs (5 jalons), rafraîchie toutes les 0,7 s
```

Le verrou `controller._lock` protège l’état ; `_busy` empêche deux opérations simultanées (hacktivation et IPA). Le serveur HTTP reste réactif car chaque requête `POST` longue (hacktivation, installation IPA, fix pré-vol) s’exécute dans un thread dédié ; chaque thread possède sa propre boucle asyncio (`asyncio.run`).

### 3.4 Assistant jailbreak

- `build_jailbreak_state(snapshot)` est une fonction pure : phase (`disconnected`, `unsupported`, `wrong_mode`, `locked`, `ready`, `jailbroken`), composants (Cydia, Sileo/Zebra, SSH, AFC2, iocaste, AppSync, OpenSSH, Filza, ipainstaller), étapes guidées, alternatives, commandes et notes.
- Côté backend réel, `probe()` détermine `jailbroken` (bannière SSH port 22 ou AFC2 + application de jailbreak). Si vrai, `_collect_components()` tente AFC2 (listage `/Applications`, `/var/lib/dpkg/status`, `/usr/bin`, `/usr/sbin`) puis, si AFC2 manque, une commande d’inventaire SSH via paramiko. Les résultats sont uniquement des booléens.
- 「Revérifier」 appelle `POST /api/jailbreak/refresh` → `scan()` → nouvelle détection.

### 3.5 Installateur IPA

```text
Fichier local → POST /api/ipa/upload?filename=… (corps brut, ≤ 1 Gio)
  → controller.upload_ipa_stream() → ~/.cache/a5companion/ipa/<nom_simplifié>.ipa
  → ipa.validate_ipa_file()
      ZIP → Payload/*.app/Info.plist → bundle id, version, MinimumOSVersion,
      UIDeviceFamily, plateforme iPhoneOS ;
      en-tête Mach-O de l'exécutable → tranches thin/fat/fat64, 32-bit ARM vs arm64.
  → état ipa exposé (erreurs/avertissements, cible /var/mobile/Documents/…)
UI: bouton activé seulement si validation valide + appareil activé + allow_write + non busy
  → confirmation → POST /api/ipa/install {install, cleanup}
  → controller.install_ipa() → backend.install_ipa()
      AFC2: /var/mobile/Documents/<safe>.ipa ; sinon AFC média: /Downloads/<safe>.ipa
      afc_write_file_chunked (32 Kio)
      si install: SSH présent ? command -v ipainstaller → ipainstaller <chemin>
      si cleanup et installation réussie: rm du fichier distant
  → last_install exposé (ok, installed, ssh_used, cleaned, message, command)
```

### 3.6 Lanceur (instance unique)

1. `launch.main()` valide l’hôte local et le port.
2. Sonde `GET /api/state` : si un serveur A5 répond, il est réutilisé (pas de second démarrage).
3. Sinon, si le port est occupé par un autre programme → erreur explicite et code 2.
4. `start_server()` lance `python -m a5companion ...` détaché (`start_new_session`), journal dans `~/.cache/a5companion/server-<port>.log`, `A5_PID_FILE` pour que le serveur écrive son PID, puis attend `/api/state` (30 s). En cas d’échec : fin du processus, dernières lignes du journal remontées.
5. `open_app_window()` choisit Edge/Chrome/Brave sous `/mnt/c/...`, lance `--app=<url> --window-size=1200,860 --user-data-dir=~/.cache/a5companion/browser-profile --no-first-run`; sinon `powershell.exe Start-Process <url>` ou `xdg-open`.
6. `--stop` : `POST /api/shutdown` (arrêt propre de `serve_forever`), attente, puis repli SIGTERM/SIGKILL via le PID ; suppression du fichier PID. `--status` affiche un JSON.

## 4. API HTTP locale

Écoute par défaut `127.0.0.1:8765`. Toutes les réponses sont JSON (sauf statique) ; `Cache-Control: no-store`.

| Méthode | Route | Rôle | Garde |
| --- | --- | --- | --- |
| GET | `/` | Interface (`index.html`) | — |
| GET | `/static/<fichier>` | `app.js`, `style.css`, `favicon.svg` uniquement | liste blanche |
| GET | `/api/state` | État public complet (`wizard`, `preflight`, `jailbreak`, `progress`, `ipa`, `logs`…) | — |
| GET | `/api/preflight` | Relance le pré-vol et renvoie l’état | lecture seule |
| GET | `/api/diagnostics` | Export JSON assaini (sans ECID/UDID) | — |
| GET | `/api/version` | `{version}` | — |
| POST | `/api/scan` | Sonde l’appareil et met à jour l’état | lecture seule |
| POST | `/api/jailbreak/refresh` | Alias de scan pour la détection jailbreak | lecture seule |
| POST | `/api/preflight/refresh` (ou `/api/preflight`) | Relance le pré-vol | lecture seule |
| POST | `/api/preflight/fix` | Exécute une action corrective `{action, busid}` | liste blanche + validation busid + confirmation UI |
| POST | `/api/hacktivate` | Démarre l’hacktivation en tâche de fond (`202`), `403`/`409` sinon | `allow_write` + confirmation UI |
| POST | `/api/ipa/upload?filename=…` | Téléverse un IPA brut (flux) et le valide | taille ≤ 1 Gio |
| POST | `/api/ipa/inspect` | Valide un `.ipa` déjà présent sur le disque WSL `{path}` | extension `.ipa`, fichier existant |
| POST | `/api/ipa/install` | Transfère/installe l’IPA (`install`, `cleanup`) | `allow_write` + validation + confirmation UI |
| POST | `/api/ipa/cleanup` | Retire l’IPA de la session et du cache local | — |
| POST | `/api/mock/scenario` | Change de scénario mock et rescanne | backend mock uniquement |
| POST | `/api/shutdown` | Arrête proprement le serveur | callback présent (lanceur) |

## 5. Interface

- `index.html` : coquille statique en français (6 panneaux, modale de confirmation, journal, carte mock, limites).
- `app.js` : état client minimal (`lastState`, `selectedStep`, `pendingAction`), rendu idempotent, polling, sondage rapide pendant les opérations, modale `askConfirm` (promesse), presse-papiers, export diagnostics, glisser-déposer IPA.
- `style.css` : thème sombre, grille responsive (3 colonnes → 1), stepper 6 étapes, timeline, badges ; respect de `prefers-reduced-motion`.
- Aucune police, image ou script distant : tout est servi par le serveur local.

## 6. Sécurité et vie privée

- **Écoute locale uniquement** : valeur par défaut `127.0.0.1` ; le lanceur refuse tout autre hôte. Pas d’authentification ni de TLS : ne pas exposer.
- **Garde d’écriture** : `allow_write` est requis pour `/api/hacktivate` et `/api/ipa/install` ; la CLI est en lecture seule par défaut ; le lanceur l’active avec bannière et modale de confirmation.
- **Pas d’identifiants sensibles** : `DeviceSnapshot.to_public_dict()` retire l’ECID ; l’UDID et le numéro de série ne sont jamais lus pour l’UI. Les logs n’incluent que modèle, version, build, CPID, état d’activation. `/api/diagnostics` ne contient pas l’ECID.
- **Commandes** : le serveur n’exécute que des actions prévues (`restart_usbipd`, `stop_amds`, `bind`, `attach`) ou le lancement du backend. Les entrées utilisateur (busid, noms de fichiers, scénarios, chemins IPA) sont validées.
- **Upload** : taille limitée à 1 Gio, nom réduit à un basename `[A-Za-z0-9._-]` sans traversée, stockage dans `~/.cache/a5companion/ipa/`, nettoyage sur demande.
- **Backend réel** : `pymobiledevice3` est épinglé à `11.55.0` (le correctif AFC chunké dépend de ce comportement). Le mot de passe SSH par défaut `alpine` peut être changé via `A5_SSH_PASSWORD` ; l’outil ne modifie pas les mots de passe.
- **Aucun réseau au runtime** : pas de télémétrie, pas d’API IA, pas d’appel Apple introduit par le projet. Le PC et l’appareil doivent simplement être sur le même réseau Wi-Fi (exigence du flux `itunesstored`).

## 7. Fichiers locaux

| Chemin | Contenu |
| --- | --- |
| `~/.cache/a5companion/server-<port>.log` | journal du serveur |
| `~/.cache/a5companion/server-<port>.pid` | PID/hôte/port du serveur |
| `~/.cache/a5companion/ipa/` | IPA téléversés (nettoyables depuis l’UI) |
| `~/.cache/a5companion/browser-profile/` | profil Edge/Chrome dédié à la fenêtre application |
| variable `A5_STATE_DIR` | surcharge du répertoire d’état (tests, lanceur) |
| variable `A5_IPA_DIR` | surcharge du cache IPA |
| variable `A5_PID_FILE` | fichier PID écrit par le serveur |
| variable `A5_SSH_PASSWORD` | mot de passe root SSH (défaut `alpine`) |
