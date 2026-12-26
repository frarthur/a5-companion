# Tests — A5 Companion 1.0.0

Ce document décrit la suite de tests unitaires et d’intégration locale, ce qu’elle couvre, et ce qui n’est **pas** vérifié sur matériel réel.

## Commandes

Depuis WSL, à la racine du dépôt :

```bash
cd /mnt/c/dev/a5-companion
.venv/bin/python -m pytest            # 184 tests, ~18 s
.venv/bin/python -m pytest -q
.venv/bin/python -m pytest tests/test_wizard.py -v
# alternative stdlib :
PYTHONPATH=. .venv/bin/python -m unittest discover -s tests -q
```

`pyproject.toml` configure `pytest` (`pythonpath = ["."]`, `testpaths = ["tests"]`), donc `PYTHONPATH` n’est pas nécessaire avec pytest. `pytest` est une dépendance de développement (`requirements-dev.txt` ; déjà présente dans le `.venv` local).

Résultat de référence (Python 3.14.4, WSL Ubuntu, `pymobiledevice3==11.55.0`, `pytest 9.2.0`) :

```text
184 passed in ~18s
```

La suite est **entièrement hors ligne** : aucun accès réseau, aucun appareil requis, aucune écriture USB. Le seul sous-processus lancé est un serveur A5 Companion en mode `mock` sur un port libre (test de cycle de vie du lanceur). L’ajout de tests se fait en déposant `tests/test_*.py`.

## Répartition (184 tests)

| Fichier | Tests | Rôle principal |
| --- | --- | --- |
| `tests/test_legacy.py` | 4 | Templates `13G36`/`13G37`, payload SQLite, plages de versions. |
| `tests/test_state_machine.py` | 7 | Statuts du workflow historique (les 7 scénarios mock d’origine). |
| `tests/test_controller.py` | 4 | Contrôleur : scan + hacktivation mock, lecture seule, appareil non supporté, DFU pwned. |
| `tests/test_server.py` | 3 | Serveur HTTP local : `/`, `/api/state`, scan, `403` lecture seule, hacktivation jusqu’à `Activated`. |
| `tests/test_pymobiledevice_backend.py` | 30 | Backend réel simulé : helpers CPID/ECID/état, sonde, hacktivation, reconnexion, templates, SQL, attente d’activation. |
| `tests/test_preflight.py` | 23 | Parseurs `usbipd list`/`lsusb`/services PowerShell, rapport pré-vol (sain, `Shared`, `Shared (forced)`, `Not shared`, DFU, socket manquant, backend absent), liste blanche d’actions, exécution UAC/attach. |
| `tests/test_jailbreak.py` | 10 | Parse dpkg, présence de paquets, phases (verrouillé, prêt, partiel, jailbroken, DFU, non supporté), composants, étapes, URL Carbon/iocaste, commandes. |
| `tests/test_ipa.py` | 24 | En-têtes Mach-O thin/fat/64-bit, validation IPA (32-bit, universel, MinimumOSVersion, plateforme, exécutable/Info.plist manquants), assainissement de noms, écriture AFC chunkée (122 880 octets → 4 blocs), helpers. |
| `tests/test_wizard.py` | 21 | Progression d’hacktivation (5 jalons, échec, dernière tentative), garde-fou et raisons, contrôles de validation, parcours 6 étapes par scénario, pré-vol bloquant en mode réel, mode mock informatif. |
| `tests/test_launcher.py` | 20 | Choix Edge/Chrome/Brave, `--app=`, repli navigateur, attente santé, `probe_server`, port occupé, construction de commande/environnement, PID, cycle de vie réel `start/status/stop` d’un serveur mock. |
| `tests/test_ui.py` | 18 | Assets statiques et marqueurs UI, absence de scripts distants, chemins statiques rejetés, `/api/version`, état enrichi, pré-vol + action `attach` + validation, scan → hacktivation → progression 100 %, rafraîchissement jailbreak, diagnostics assainis (pas d’ECID/UDID/serial), upload/inspection/installation/nettoyage IPA, lecture seule, `/api/shutdown`. |
| `tests/test_backend_extended.py` | 12 | Collecte de composants via AFC2 + SSH (faux modules), repli sans AFC2/SSH, intégration dans `probe()`, `install_ipa` (AFC2 + `ipainstaller`, repli AFC média, activation requise, `ipainstaller` absent/en échec), parsing d’inventaire SSH. |
| `tests/test_controller_extended.py` | 8 | Contrôleur IPA : refus lecture seule, IPA absent/invalide/non activé, scénario partiel sans SSH, flux incomplet, chemins `.ipa` invalides, reset mock, taille maximale. |
| **Total** | **184** | |

## Ce qui est couvert en détail

- **Hacktivation adaptée `hacktiv8`** : templates `13G36`/`13G37`, `patch_gestalt`, `build_db_from_sql` (lignes d’asset `pid=1234567893`), `parse_version`, `as_bool`, chemins de cache, `wait_for_device`, `wait_for_activation`, `should_hactivate` (valeurs booléennes variées), `afc_write_chunked`/`afc_write_file_chunked` (taille des blocs, `fopen`/`fwrite`/`fclose`).
- **Backend `pymobiledevice3`** (faux module injecté dans `sys.modules`) : lecture `lockdownd`, repli CPID par modèle, ECID, fermeture des sessions, erreurs/timeouts, hacktivation déjà activée / version refusée / service + attente, collecte de composants et installation IPA.
- **Pré-vol** : sorties réelles typiques de `usbipd list` (sections `Connected`/`Persisted`), `lsusb`, JSON `Get-Service` (`Status` numérique 1/4), états de partage et actions associées. Les commandes ne sont jamais exécutées : tout passe par `FakeRunner`.
- **Workflow/UI** : la vue `wizard` est testée pour chaque scénario mock et pour les combinaisons pré-vol réel ; l’UI est vérifiée par ses assets (mots-clés, routes) et par les endpoints HTTP (upload binaire réel vers un fichier IPA synthétique, installation mock, polling jusqu’à `last_install`).
- **Lanceur** : fonctions pures (sélection navigateur, arguments `--app=`, environnement `PYTHONPATH`/`USBMUXD_SOCKET_ADDRESS`/`A5_PID_FILE`, parsing d’arguments) et **intégration réelle** : `start_server()` lance `python -m a5companion --backend mock --allow-write` sur un port libre, `probe_server()` lit `/api/state`, `main()` détecte l’instance déjà lancée, `stop_server()` arrête via `/api/shutdown` et nettoie le fichier PID.
- **IPA** : archives ZIP synthétiques construites en mémoire (Info.plist binaire + en-tête Mach-O), dont un binaire 32-bit armv7 valide, un 64-bit arm64 refusé, un universel 32+64, un `MinimumOSVersion=10.0` refusé, etc. Aucun IPA réel n’est embarqué.
- **Sécurité** : `403` en lecture seule, validation d’action/busid du pré-vol, rejet des traversées de chemin statique, assainissement des noms d’IPA, absence d’ECID/UDID/serial dans `/api/diagnostics`.

## Ce qui n’est PAS testé sur matériel réel (et limites)

La suite est **entièrement simulée** ; aucun test n’ouvre de connexion USB, `usbipd`, `usbmuxd`, `lockdownd` ou SSH réels. Ne sont pas couverts automatiquement :

- **Transport USB réel** : WSL 2 + `usbipd-win`, attachement/détachement au reboot, socket `/var/run/usbmuxd`, `Shared (forced)`, dialogue de confiance iPad, service Apple Mobile Device. Le pré-vol a été vérifié manuellement en lecture seule sur une sortie réelle ; les actions correctives (UAC) ne sont pas exécutées dans les tests.
- **Hacktivation réelle** : le flux `ItunesstoredHacktivation.run()` complet n’est pas exécuté contre un appareil dans les tests (les tests unitaires couvrent ses briques). La validation réelle reste celle des journaux : iPod touch 5 (`iPod5,1`) et iPad mini 1 Wi-Fi (`iPad2,5`), iOS 9.3.5 `13G36`, CPID `0x8942`, `ShouldHactivate=true` puis `ActivationState=Activated` (voir `docs/HACKTIVATION_WALKTHROUGH.md` et `docs/HISTORY-A5.md`).
- **Détection jailbreak réelle / SSH** : la bannière SSH, AFC2, la lecture de `/var/lib/dpkg/status` et `_ssh_exec()` via paramiko sont simulées avec de faux modules/sockets ; aucun appareil jailbreaké n’a été interrogé par cette suite dans la version 1.0.0. La collecte réelle de composants et l’exécution `ipainstaller` restent à revalider matériellement.
- **Transfert IPA réel** : AFC2, repli AFC média, écriture de gros fichiers et `ipainstaller` sont testés avec un faux `AfcService` et un faux `_ssh_exec`. Aucun appareil n’a été modifié par les tests.
- **UI navigateur** : pas de test DOM automatisé (pas de Playwright/Selenium dans les dépendances). La syntaxe JS est vérifiable avec `node --check a5companion/static/app.js` ; un rendu headless Edge a été utilisé manuellement pendant le développement. Les tests serveur valident les endpoints et les marqueurs d’assets.
- **Checkm8 / Pico** : hors périmètre ; le scénario `pwned_dfu_ipod` est un état mock.

## Vérification matérielle associée (hors suite)

Sur un appareil connecté en lecture seule :

```bash
cd /mnt/c/dev/a5-companion
PYTHONPATH=. USBMUXD_SOCKET_ADDRESS=/var/run/usbmuxd .venv/bin/python scripts/probe_once.py
```

Cette commande n’est pas un test unitaire : elle nécessite un appareil A5 en mode normal visible via `usbmuxd`. Le snapshot public n’inclut pas l’ECID, mais ne publiez jamais une sortie de diagnostic sans vérification.
