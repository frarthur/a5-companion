# Tests — A5 Companion

Ce document décrit comment lancer la suite de tests unitaires du projet, ce qu’elle couvre et ce qui n’est **pas** vérifié sur matériel réel.

## Commande de vérification

Depuis WSL, à la racine du projet :

```bash
cd /mnt/c/dev/apple-research/a5-companion
PYTHONPATH=. python3 -m unittest discover -s tests -q
```

Résultat attendu (référence `e1b8e64`, Python 3.14.4 dans WSL) :

```text
----------------------------------------------------------------------
Ran 48 tests in ...s

OK
```

Version verbeuse (nom de chaque test) :

```bash
cd /mnt/c/dev/apple-research/a5-companion
PYTHONPATH=. python3 -m unittest discover -s tests -v
```

Lancer un seul fichier de tests (exemple) :

```bash
cd /mnt/c/dev/apple-research/a5-companion
PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_legacy.py' -v
```

Notes :

- `PYTHONPATH=.` est nécessaire pour importer le paquet `a5companion` sans installation préalable ; depuis la racine du projet, remplacez-le par `PYTHONPATH="$PWD"` si votre shell ne résout pas `.` comme prévu.
- Python **3.10+** est requis (`pyproject.toml`), notamment pour `unittest.IsolatedAsyncioTestCase`.
- Aucun paquet tiers n’est nécessaire pour les tests : le backend `pymobiledevice3` n’a pas besoin d’être installé. Les tests construisent un faux module `pymobiledevice3` et des objets `lockdown` factices ; les scénarios UI/contrôleur/serveur utilisent le backend `mock`.
- Les tests sont **hors ligne**, sans accès réseau ni appareil, et n’écrivent rien sur un appareil.

## Tests présents (48)

| Fichier | Nombre | Rôle principal |
| --- | --- | --- |
| `tests/test_legacy.py` | 4 | Templates `13G36`/`13G37`, payload SQLite, plages de versions supportées. |
| `tests/test_state_machine.py` | 7 | Statuts du workflow pour chaque scénario mock (lecture seule, écriture, activé, jailbreaké, DFU pwned, A12 non supporté, aucun appareil). |
| `tests/test_controller.py` | 4 | Orchestration contrôleur : scan + hacktivation mock, refus en lecture seule, refus appareil non supporté, détection PWND DFU. |
| `tests/test_server.py` | 3 | Serveur HTTP local : `/`, `/api/state`, scan, HTTP 403 en lecture seule, hacktivation en écriture jusqu’à `Activated`. |
| `tests/test_pymobiledevice_backend.py` | 30 | Backend réel simulé : helpers, sonde, hacktivation, reprise/reconnexion, templates, cache, SQL, attente d’activation. |
| **Total** | **48** | |

### Ce qui est couvert en détail

- **Données et logique `legacy_hacktivation`**
  - Présence des builds `13G36` et `13G37` dans `a5companion/data/itunesstored/templates.json`.
  - `build_template()` produit un plist binaire avec `CacheExtra["a6vjPkzcRjrsXmniFsm0dg"] = true`, `CacheVersion`, `CacheUUID` et `CacheData` de la taille attendue (`9 * taille`), y compris pour `13G36` et `13G37` qui partagent l’UUID.
  - `patch_gestalt()` préserve les entrées existantes, crée `CacheExtra` s’il manque et rejette un plist non-dictionnaire.
  - `build_db_from_sql()` construit une base SQLite valide à partir de `payload.sql` (iOS ≥ 8) et `payload_ios7.sql` (iOS 7) et remplace correctement `SOURCE_PATH`/`DEST_PATH`. Le cas `payload.sql` vérifie la ligne d’asset `pid = 1234567893` (URL `file:///.../patched.plist`, chemin local, destination).
  - `parse_version()` (y compris `9.3.5 (13G36)`, tuple, `None`, chaîne invalide), `as_bool()`, `payload_resource_name()`, `gestalt_cache_path()` (ancien chemin `/private/var/mobile/Library/Caches/com.apple.MobileGestalt.plist` pour iOS 9.3.5, conteneur `systemgroup.com.apple.mobilegestaltcache` pour ≥ 10.3).
  - `ItunesstoredHacktivation.supports()` : `9.3.5` et `9.3.6` acceptés, `10.3.5` et `6.1.3` refusés.
- **Backend `pymobiledevice3` (avec faux module)**
  - `_as_int()` (décimal, hexadécimal, booléen, flottant, octets, invalides), `resolve_cpid()` (priorité `ChipID`, fallback par `ProductType` pour `iPod5,1`, `iPad2,4`/`5`/`6`/`7`, valeurs vides/invalides), `normalize_activation_state()` (`Activated`/`Unactivated`, espaces, octets, enum, inconnu).
  - `PymobiledeviceBackend.is_available()`.
  - `probe()` : lecture des valeurs, fallback CPID/ECID, fermeture de `lockdown`, absence d’appareil, timeout, erreur de lecture.
  - `hacktivate()` : appareil déjà activé (ferme la session, ne lance pas le service), version non supportée (erreur et fermeture), lancement du service + `wait_for_activation` + sonde finale, timeout de lecture.
  - `wait_for_device()` : nouvel essai après échec, fermeture des clients en échec, timeout avec message `did not reconnect`.
  - `should_hactivate()` : coercition des valeurs `1`, `"false"`, `None` et clé demandée `ShouldHactivate`.
  - `wait_for_activation()` : retour quand `ActivationState` devient `Activated` et fermeture ; reconnexion après erreur de lecture ; timeout `did not activate`.
- **Workflow, contrôleur et serveur**
  - Les 7 scénarios mock : `locked_ipod`, `locked_ipad`, `activated_ipod`, `jailbroken_ipad`, `pwned_dfu_ipod`, `unsupported_a12`, `none`.
  - Garde-fous : lecture seule bloque l’hacktivation (`PermissionError` côté contrôleur, HTTP 403 côté serveur), appareil non cible refusé, DFU non hacktivable, handoff Pico signalé si `PWND`.
  - Serveur HTTP : page d’accueil, `/api/state`, enchaînement `/api/scan` → `/api/hacktivate` (202) → état final `Activated` en mode écriture.

## Ce qui n’est PAS testé sur matériel réel

La suite est **entièrement simulée** ; aucun test n’ouvre de connexion USB, `usbipd`, `usbmuxd` ou `lockdownd` réels. En particulier, ne sont pas couverts par les tests automatiques :

- **Transport USB réel** : WSL 2 + `usbipd-win` (`bind`, `attach --wsl --auto-attach`), socket `/var/run/usbmuxd`, export `USBMUXD_SOCKET_ADDRESS`, énumération réelle via `create_using_usbmux()`, comportement de `lockdownd` sur iOS 9.3.5.
- **Écriture AFC réelle** : `afc_write_chunked()` (ouverture `fopen`, `fwrite` par blocs de 32 Kio, fermeture `fclose`), suppression/listage de `Downloads`, écriture effective de `downloads.28.sqlitedb` et `patched.plist`, absence de blocage over usbipd/WSL. Le correctif `e1b8e64` est validé par le flux réel, pas par un test unitaire dédié.
- **Diagnostics et redémarrages réels** : `DiagnosticsService.restart()`, gestion réelle de `ConnectionTerminatedError`, `mobilegestalt(keys=["ShouldHactivate"])` et `ActivationState` sur l’appareil, respect des timeouts de reconnexion (360 s / 180 s) et du délai de 15 s + 12 × 5 s.
- **Déroulé `ItunesstoredHacktivation.run()` complet** : dans les tests, `ItunesstoredHacktivation.run` est remplacé par un mock lors du test de `hacktivate()` ; `push_payload()`, `pull_cache()`, `restart()` et `run()` ne sont pas exécutés contre un appareil. Les chemins de fallback cache (pull `Downloads/pulled.plist`, re-push, attente 30 s, 5 tentatives) ne sont donc pas testés de bout en bout.
- **Rôle de l’appareil et itunesstored** : téléchargement/traitement effectif de l’asset via l’appareil, nécessité du Wi-Fi, persistance du cache `MobileGestalt` après reboot, obtention réelle de `ShouldHactivate=true` puis `ActivationState=Activated`.
- **Détection jailbreak réelle** : bannière SSH sur le port 22 (`select_device` + socket) et détection AFC2 (`com.apple.afc2`, applications Cydia/Sileo/Installer/Zebra) ne sont pas testées sur matériel ; dans les tests, `_detect_jailbroken` est mocké.
- **Handoff Pico/checkm8** : aucune exécution checkm8, aucun `PWND` réel, aucun transfert Pico/RP2040. Le scénario `pwned_dfu_ipod` est uniquement un état mock.
- **Scripts et intégration** : `scripts/run_wsl.sh`, `scripts/run_windows.ps1`, `scripts/probe_once.py` et l’interface navigateur (DOM/JS/CSS, confirmations, rafraîchissement) ne sont pas exercés par la suite `unittest` ; seuls les endpoints HTTP du serveur sont testés. Aucun test d’intégration matérielle ou CI avec appareil n’est fourni.

## Vérification matérielle associée (hors suite de tests)

Pour vérifier le backend réel en lecture seule sur un appareil connecté, voir `docs/HACKTIVATION_WALKTHROUGH.md` :

```bash
cd /mnt/c/dev/apple-research/a5-companion
PYTHONPATH=. USBMUXD_SOCKET_ADDRESS=/var/run/usbmuxd \
  .venv/bin/python scripts/probe_once.py
```

Cette commande n’est **pas** un test unitaire : elle nécessite un appareil A5 en mode normal visible via `usbmuxd`. Le parcours d’écriture (hacktivation locale) et sa vérification finale (`ShouldHactivate`, `ActivationState=Activated`) sont décrits dans le même guide.
