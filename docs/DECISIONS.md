# Décisions d’architecture — A5 Companion 1.0.0

Format inspiré des ADR : **Contexte → Décision → Conséquences**. Ces décisions expliquent pourquoi l’outil est construit ainsi et ce qui a été volontairement exclu.

---

## ADR-01 — Interface web locale + fenêtre application plutôt qu’une UI native Qt

**Contexte.** Le projet a démarré avec un serveur stdlib et une interface web minimale (aucune dépendance graphique). Il fallait une expérience de bureau autonome pour un utilisateur non technique, sans imposer PySide/PyQt (~100 Mo), une compilation ou une chaîne d’empaquetage Windows.

**Décision.** Conserver un serveur HTTP local (`http.server.ThreadingHTTPServer`, stdlib) et une UI HTML/CSS/JS sans dépendance externe. Le lanceur Windows ouvre une **fenêtre application** Edge/Chrome (`--app=http://127.0.0.1:8765 --user-data-dir=…`), avec repli navigateur par défaut. Le serveur et le lanceur restent utilisables en CLI/WSL.

**Conséquences.**
- Zéro dépendance UI, testable hors ligne (endpoints HTTP, assets statiques).
- Rendu moderne et itératif rapide ; pas de couplage au cycle de vie d’un toolkit natif.
- Une fenêtre `--app=` n’est pas tout à fait une fenêtre native (barre d’outils masquée, mais processus navigateur). Le lanceur gère l’instance unique et l’arrêt via fichiers PID + `/api/shutdown`.
- `pywebview` a été écarté (dépendance native non vérifiée ici) ; il pourrait devenir un repli optionnel.

---

## ADR-02 — Backend dans WSL 2, lanceur et interop côté Windows

**Contexte.** `pymobiledevice3`/usbmuxd et le flux `hacktiv8` ont été validés dans WSL 2 Ubuntu, avec `usbipd-win` pour rattacher l’USB de l’appareil à WSL. Les utilisateurs Windows lancent l’outil depuis l’explorateur.

**Décision.** Toute la logique Python tourne dans WSL. Le lanceur (`launch.py`) est exécuté par le Python du `.venv` WSL et pilote Windows par interop : `usbipd.exe`, `powershell.exe`, exécutables Edge/Chrome sous `/mnt/c/...`. `A5-Companion.bat` et `scripts/launch_windows.ps1` convertissent le chemin du dépôt avec `wslpath` puis appellent `scripts/launch_from_windows.sh`.

**Conséquences.**
- Un seul environnement d’exécution (le `.venv` WSL), pas de Python Windows requis.
- Le pré-vol peut interroger les services Windows et `usbipd` directement depuis WSL.
- Dépendance à l’interop WSL et à `wsl.exe` ; les erreurs (WSL absent, distribution non configurée, port occupé) sont explicitées avec codes de sortie non nuls.

---

## ADR-03 — Écriture désactivée par défaut + confirmation explicite dans l’UI

**Contexte.** L’hacktivation modifie l’appareil et le redémarre deux fois ; le transfert IPA écrit sur l’appareil. Le projet est aussi utilisé en lecture seule pour le diagnostic et les tests.

**Décision.**
- CLI : `--allow-write` requis ; sans lui, `/api/hacktivate` et `/api/ipa/install` renvoient `403` et le bouton est désactivé avec explication.
- Lanceur bureau : démarre en mode écriture (sinon le parcours serait bloqué), mais l’UI affiche une bannière dédiée et **chaque** action d’écriture passe par une modale de confirmation explicite (`askConfirm`). `--read-only` reste disponible.
- Le serveur ne se fie pas qu’au bouton : il revérifie cible, mode, version, état, verrou `busy` et validation IPA.
- La validation d’IPA (téléversement/analyse) reste autorisée en lecture seule : elle n’écrit pas sur l’appareil.

**Conséquences.**
- Impossible d’écrire accidentellement en CLI ou par un simple clic.
- Deux modes clairement affichés (bannière + pastille) ; les tests existants de lecture seule (HTTP 403) sont conservés.
- L’appel direct à `/api/hacktivate` ou `/api/ipa/install` sans confirmation UI reste possible pour un script local conscient du risque (mode écriture uniquement) ; c’est un choix de compatibilité.

---

## ADR-04 — Écritures AFC par blocs de 32 Kio

**Contexte.** `pymobiledevice3` 11.55 définit `MAXIMUM_WRITE_SIZE = 1 GiB` et `set_file_contents()` peut envoyer tout un fichier dans un seul paquet AFC WRITE. Sur iOS 9 via usbipd/WSL, l’écriture unique de `downloads.28.sqlitedb` (122 880 octets) a figé l’appareil. Le flux réel a réussi après découpage en 32 Kio (3 × 32 Kio + 24 Kio, ~0,17 s).

**Décision.** `afc_write_chunked()` (hacktivation) et `afc_write_file_chunked()`/`afc_write_bytes_chunked()` (IPA) ouvrent le fichier avec `fopen(..., "w")`, écrivent des blocs de **32 768 octets** via `fwrite(chunk, chunk_size=32768)` et ferment avec `fclose`. `pymobiledevice3` reste épinglé à `11.55.0`.

**Conséquences.**
- Écritures bornées et fiables sur les vieilles implémentations AFC ; surcoût négligeable pour 122 Kio, plus sensible pour un gros IPA (mais sûr).
- Tests unitaires dédiés vérifiant la taille des blocs et la fermeture du handle ; toute mise à jour de `pymobiledevice3` doit être revalidée sur appareil.

---

## ADR-05 — `USBMUXD_SOCKET_ADDRESS=/var/run/usbmuxd` et `usbipd attach --auto-attach`

**Contexte.** Deux pièges ont bloqué les premières tentatives :
1. `pymobiledevice3` pouvait tenter un socket de type helper WSL (`127.0.0.1:27015`) au lieu du socket Unix local `/var/run/usbmuxd`.
2. Chaque redémarrage de l’appareil le ré-énumère en USB ; `usbipd` le détache alors et WSL ne le revoit plus (timeout `wait_for_device`).

**Décision.** Les scripts/le lanceur exportent `USBMUXD_SOCKET_ADDRESS=/var/run/usbmuxd` par défaut. Le pré-vol détecte l’état `usbipd` et recommande/exécute `usbipd attach --wsl --busid <BUSID> --auto-attach` ; l’état `Shared (forced)` propose `Restart-Service usbipd` avant le rattachement. L’UI rappelle ces commandes à l’étape 1/2.

**Conséquences.**
- Le rattachement survit aux deux redémarrages de l’hacktivation (validé sur iPod touch 5 et iPad mini 1).
- L’état `Shared (forced)` reste une limite de l’environnement Windows : le pré-vol aide à le diagnostiquer mais ne peut pas garantir `usbipd` en toutes circonstances.
- iPad (`05ac:12ab`) et iPod (`05ac:12aa`) sont reconnus par le parseur ; le dialogue de confiance « Faire confiance à cet ordinateur ? » doit être accepté sur l’appareil (rappelé à l’étape 1).

---

## ADR-06 — Garde-fou CPID `0x8942` et plage iOS 9.3.5 / 9.3.6

**Contexte.** La chaîne `itunesstored`/`MobileGestalt` est validée pour les A5 `S5L8942` (iPod touch 5, iPad mini 1 Wi-Fi) sous iOS 9.3.5/9.3.6. Le module historique accepte 7.0–10.3.4, mais les tests réels, les templates intégrés (`13G36`, `13G37`) et le ciblage utilisateur concernent 9.3.5/9.3.6. Un appareil A12 ou un iPad cellulaire ne doit pas être modifié par erreur.

**Décision.** `TARGET_CPID = 0x8942`, `TARGET_MODELS = {iPod5,1, iPad2,4, iPad2,5, iPad2,6, iPad2,7}`, `TARGET_IOS = {9.3.5, 9.3.6}`. Le CPID est lu via `ChipID` avec repli par `ProductType`. L’hacktivation exige : connecté, CPID cible, mode normal, iOS dans la plage, non déjà activé. L’UI affiche ces contrôles à l’étape 3.

**Conséquences.**
- Refus explicite des appareils non cibles et des modes DFU/Récupération.
- Les iPad cellulaires (`iPad2,6/7`) restent reconnus par le garde-fou CPID mais la baseband n’est pas traitée (documenté) ; aucune promesse de service cellulaire.
- Un A5 sous une autre version iOS (7.x–10.3.4 hors 9.3.5/9.3.6) est refusé par l’UI bien que le module bas niveau puisse le supporter.

---

## ADR-07 — Hacktivation locale uniquement, sans contournement serveur

**Contexte.** La seule voie logicielle locale identifiée pour l’écran d’Activation Lock A5 9.3.5 est la famille `hacktiv8` : utiliser `itunesstored` pour copier un plist dans le cache `MobileGestalt` et poser `ShouldHactivate=true`. Aucun ticket ni enregistrement d’activation serveur n’est forgé.

**Décision.** Implémenter uniquement ce flux local (adapté du code MIT `hacktiv8`), sans appel aux serveurs Apple, sans génération de record d’activation, sans collecte d’identifiant Apple. Le texte de l’UI, les notes et la documentation répètent que le verrou iCloud/Apple côté serveur n’est pas retiré.

**Conséquences.**
- Fonctionne sans jailbreak préalable, sans DFU, sans compte Apple ; nécessite iOS démarré, Wi-Fi et `lockdownd`/AFC.
- L’appareil reste associé au compte Apple/Find My côté serveur ; App Store/iCloud ne sont pas garantis ; un reset/effacement peut réinitialiser le cache.
- Aucune donnée d’un propriétaire précédent n’est accessible ; l’outil n’est pas un outil de déblocage « propre ».

---

## ADR-08 — Assistant jailbreak : détection + commandes copiables, pas d’automatisation Cydia

**Contexte.** Carbon (Safari) et les jailbreaks IPA (Phoenix, EverPwnage, etc.) s’exécutent sur l’appareil ; aucun n’est déclenchable depuis un hôte ou depuis l’écran d’Activation Lock. Automatiser l’installation de paquets Cydia serait fragile et impossible sans jailbreak actif.

**Décision.**
- L’outil détecte automatiquement : bannière SSH (port 22 via usbmux), AFC2 (`com.apple.afc2`), applications (`/Applications`), paquets dpkg (`/var/lib/dpkg/status`), binaires (`ipainstaller`, `sshd`). Si AFC2 manque mais que SSH répond, une commande d’inventaire SSH est tentée via paramiko.
- L’UI fournit les étapes et commandes (Carbon, dépôt iocaste, AppSync Unified, OpenSSH, Filza, tunnel `pymobiledevice3 usbmux forward 2222 22`, `ssh -p 2222 root@127.0.0.1`, `dpkg -l`, `ipainstaller`).
- La seule action SSH automatisée est `ipainstaller` pendant l’étape IPA, et uniquement si OpenSSH + `ipainstaller` sont déjà installés ; sinon le fichier est conservé et la commande manuelle est donnée.

**Conséquences.**
- Aucune fausse promesse : l’outil ne prétend pas « jailbreaker » ni « installer Cydia » tout seul.
- La détection est honnête : Cydia peut être présente alors que SSH/AFC2 sont inactifs après des redémarrages (cas réel observé sur iPad mini 1) ; l’outil affiche alors « jailbreak inactif » et invite à relancer Carbon puis iocaste.
- Dépendance optionnelle à paramiko pour l’inventaire SSH et `ipainstaller` ; sans lui, la détection AFC2 et les commandes manuelles restent disponibles.

---

## ADR-09 — Validation IPA locale et transfert AFC2 avec repli média

**Contexte.** Installer un IPA sur iOS 9.3.5 A5 exige une tranche 32-bit ARM et une version minimale ≤ 9.3.6. Sur un appareil jailbreaké, AFC2 permet d’écrire dans `/var/mobile/Documents` ; sans AFC2, l’AFC média ne donne accès qu’à `/var/mobile/Media` (`/Downloads`).

**Décision.**
- Analyse locale dans `ipa.py` (stdlib `zipfile`, `plistlib`, `struct`) : détection des tranches Mach-O thin/fat/fat64 via en-têtes, refus des binaires 64-bit seuls ou non-ARM, refus de `MinimumOSVersion > 9.3.6`, avertissements (universel, armv6, métadonnées manquantes, extension).
- Nom de fichier réduit à un basename sûr (`sanitize_ipa_filename`).
- Transfert chunké 32 Kio vers `/var/mobile/Documents/<safe>.ipa` via AFC2 ; si AFC2 échoue, repli vers `/Downloads/<safe>.ipa` (AFC média), chemin réel affiché à l’utilisateur.
- Installation uniquement si SSH + `ipainstaller` sont détectés ; nettoyage de l’IPA distant après installation réussie (option par défaut), fichier conservé sinon.
- Taille maximale 1 Gio ; stockage local `~/.cache/a5companion/ipa/` ; bouton « Retirer l’IPA local ».

**Conséquences.**
- L’utilisateur voit immédiatement pourquoi un IPA est incompatible avant tout transfert.
- Le transfert/installation réels sont couverts par des tests avec faux modules mais **non revalidés sur appareil dans la version 1.0.0** ; seul le parcours hacktivation a été validé matériellement. C’est documenté dans le README et TESTING.

---

## ADR-10 — Actions correctives pré-vol sur liste blanche + UAC

**Contexte.** Le pré-vol détecte des problèmes Windows/WSL, mais l’utilisateur non technique ne sait pas taper `Restart-Service usbipd` dans un terminal administrateur. Exécuter des commandes arbitraires depuis une API HTTP locale serait dangereux.

**Décision.** `POST /api/preflight/fix` n’accepte que quatre actions : `restart_usbipd`, `stop_amds`, `bind`, `attach`. Le `busid` est validé par regex. Les actions élevées ouvrent une invite UAC via `Start-Process powershell -Verb RunAs -Wait` ; l’UI affiche toujours la commande manuelle copiable et demande confirmation. Aucune action n’est lancée automatiquement au chargement.

**Conséquences.**
- Réduction du risque ; l’utilisateur garde le contrôle (UAC).
- `usbipd attach` non élevé peut échouer selon la configuration : le message d’erreur et la commande manuelle sont alors affichés.
- Les tests simulent le lanceur de commandes et vérifient la liste blanche, la validation busid et la construction de l’invite UAC.

---

## ADR-11 — Serveur stdlib, aucune IA ni appel réseau au runtime

**Contexte.** L’objectif est un outil autonome, hors ligne, sans service cloud ni dépendance à un modèle.

**Décision.** Serveur `http.server`, front statique local, aucune requête sortante du projet (hors commandes d’interop locales et éventuel `pip install` manuel de l’utilisateur). Aucun framework web, aucune base de données. Les tests sont hors ligne.

**Conséquences.**
- Démarrage rapide, surface d’attaque réduite, facile à auditer.
- Le serveur n’est pas conçu pour être exposé : pas d’auth/TLS, écoute locale uniquement.
- Les mises à jour de `pymobiledevice3` restent manuelles et doivent être revalidées.

---

## ADR-12 — Compatibilité Python 3.10+ et dépendances épinglées

**Contexte.** Le `.venv` existant utilise Python 3.14 dans WSL avec `pymobiledevice3==11.55.0` et `paramiko` (dépendance transitive). Le code doit rester lisible et reproductible.

**Décision.** `requires-python = ">=3.10"`, `pymobiledevice3==11.55.0` épinglé dans `requirements.txt` et `pyproject.toml`, `paramiko>=3.0` déclaré (utilisé pour le SSH optionnel), `pytest>=8` en dépendance de développement. Les imports de `pymobiledevice3` restent paresseux pour que mock/tests fonctionnent sans lui. Le `.venv/` n’est jamais suivi.

**Conséquences.**
- L’outil fonctionne sans aucune dépendance en mode mock (stdlib uniquement).
- La mise à jour de `pymobiledevice3` nécessite de revérifier le comportement AFC (`MAXIMUM_WRITE_SIZE`) et les méthodes utilisées (`AfcService`, `DiagnosticsService`, `select_device`).
- `pyproject.toml` configure `pytest` (`pythonpath = ["."]`, `testpaths = ["tests"]`).
