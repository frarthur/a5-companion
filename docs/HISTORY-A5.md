# Histoire et technique — hacktivation locale A5 (iOS 9.3.5)

Ce document explique d’où vient le flux d’hacktivation d’A5 Companion, comment il fonctionne sur un appareil A5 `S5L8942` sous iOS 9.3.5/9.3.6, ce qui a dû être corrigé pour cet environnement (WSL 2 + `usbipd-win`), et ce que la hacktivation **n’est pas**. Il ne contient aucun identifiant d’appareil (numéro de série, UDID, ECID) ni de compte Apple.

## 1. Lignée : de `hacktiv8` à A5 Companion

- **`hacktiv8`** (ex-`A5_Bypass_OSS`, Copyright (c) 2026 overcast302, licence MIT) est un outil d’hacktivation pour iOS 7.0–10.3.4 non jailbreaké. Son chemin principal pour iOS 9.3.5/9.3.6 est l’exploit **`itunesstored`** : faire copier un fichier par le démon `itunesstored` via une base SQLite déposée dans `Downloads`, afin de modifier le cache `MobileGestalt` de l’appareil.
- **A5 Companion** adapte ce chemin en Python/asyncio avec `pymobiledevice3==11.55.0` : construction du payload SQLite, template `MobileGestalt` intégré, écriture AFC, redémarrages, attente de reconnexion et d’activation. Le code adapté vit dans `a5companion/legacy_hacktivation.py` ; la licence MIT et l’attribution d’origine sont conservées dans `THIRD_PARTY_hacktiv8_LICENSE.txt`.
- Le projet a été développé dans un dépôt de recherche, validé sur deux appareils réels (iPod touch 5 `iPod5,1` et iPad mini 1 Wi-Fi `iPad2,5`, tous deux iOS 9.3.5 build `13G36`, CPID `0x8942`), puis extrait dans son dépôt autonome `a5-companion` (historique Git conservé par `git subtree split`) pour la version **1.0.0**.
- La version 1.0.0 ajoute le parcours guidé en 6 étapes, le pré-vol Windows/WSL, l’assistant jailbreak (détection + commandes), l’installateur IPA et le lanceur bureau. Le flux d’hacktivation lui-même n’a pas changé depuis sa validation matérielle.

## 2. Le flux `itunesstored` / `MobileGestalt`, étape par étape

1. **Session `lockdownd`** via usbmux (`create_using_usbmux()`). L’appareil doit être en **mode normal** (iOS démarré, écran Hello ou accueil), avec `lockdownd` et le service AFC média joignables. Si `ActivationState=Activated`, le flux s’arrête.
2. **Construction du payload SQLite `downloads.28.sqlitedb`** (122 880 octets) à partir de `payload.sql` (iOS ≥ 8 ; `payload_ios7.sql` pour iOS 7). Les marqueurs `SOURCE_PATH` et `DEST_PATH` sont remplacés par :
   - source : `/private/var/mobile/Media/Downloads/patched.plist` ;
   - destination : `/private/var/mobile/Library/Caches/com.apple.MobileGestalt.plist` pour iOS < 10.3 (chemin conteneur `systemgroup.com.apple.mobilegestaltcache` pour iOS ≥ 10.3).
   La base contient une entrée `asset` (pid `1234567893`) qui demande à `itunesstored` de copier le fichier source vers la destination.
3. **Template `MobileGestalt`** : `templates.json` fournit, pour les builds `13G36` et `13G37` (iOS 9.3.5 / 9.3.6), un UUID de cache et une taille de `CacheData` (331 × 9 octets). `patch_gestalt()` ajoute dans `CacheExtra` la clé `a6vjPkzcRjrsXmniFsm0dg` = `true`, c’est-à-dire **`ShouldHactivate`** (« Whether lockdown should hactivate the device »), puis sérialise un plist binaire. Le log attendu est `Using built-in MobileGestalt template for build 13G36`.
4. **Écriture AFC** dans le dossier `Downloads` de l’appareil (service AFC média, pas AFC2) : nettoyage, puis écriture de `Downloads/downloads.28.sqlitedb` et `Downloads/patched.plist` par **blocs de 32 Kio** (`afc_write_chunked`). Une petite pause de 3 s précède l’écriture de la base, puis les deux fichiers sont déposés.
5. **Premier redémarrage** via `DiagnosticsService.restart()`. La déconnexion USB pendant le reboot lève `ConnectionTerminatedError` : elle est attendue et traitée comme un signal de redémarrage.
6. **Attente de reconnexion** (`wait_for_device`, 360 s, sondage toutes les 2 s) puis **contrôle `ShouldHactivate`** : après 15 s, `DiagnosticsService.mobilegestalt(keys=["ShouldHactivate"])` est interrogé jusqu’à 12 fois (toutes les 5 s). Tant que la valeur n’est pas vraie, la boucle réessaie ; l’appareil traite l’asset via `itunesstored` (d’où la nécessité du **Wi-Fi** sur l’appareil et sur l’hôte).
7. **Second redémarrage** dès que `ShouldHactivate=true` : `restart()` est rappelé, l’appareil redémarre vers l’état activé.
8. **Attente de l’activation** (`wait_for_activation`) : après reconnexion, `ActivationState` est relu toutes les 5 s pendant 180 s maximum, avec reconnexion si la session tombe. Le succès est `ActivationState=Activated` ; l’interface rafraîchit alors la sonde et affiche l’appareil activé localement.

### Repli prévu

- Si le build n’a pas de template intégré ou si le template n’est pas accepté, le code bascule sur `pull_cache()` : une base SQLite demande à `itunesstored` de copier le cache `MobileGestalt` réel vers `/private/var/mobile/Media/Downloads/pulled.plist` ; le cache récupéré est patché (`patch_gestalt`) puis repoussé, avec 30 s d’attente supplémentaires. Pour `13G36`/`13G37`, c’est le template direct qui a été utilisé lors des validations réelles.
- `ConnectionTerminatedError` n’est « normale » que pendant un redémarrage ; en dehors, elle signale une perte de lien USB.

## 3. Ce qui a été corrigé pour cet environnement

Les premiers échecs ne venaient pas de la primitive `itunesstored` mais du transport USB/WSL et d’une hypothèse sur la taille des écritures AFC.

| Problème observé | Cause | Correctif |
| --- | --- | --- |
| Attente de reconnexion infinie après le premier reboot | `usbipd` détache l’appareil lorsqu’il se ré-énumère en USB au redémarrage ; WSL ne le revoit plus. | `usbipd attach --wsl --busid <BUSID> --auto-attach` (le rattachement survit aux redémarrages). L’UI/le pré-vol le détectent et le recommandent. |
| Timeout du scan alors que l’appareil est attaché côté Windows | `pymobiledevice3` peut choisir un socket de type helper WSL (`127.0.0.1:27015`) au lieu du socket Unix local. | Export de `USBMUXD_SOCKET_ADDRESS=/var/run/usbmuxd` dans `run_wsl.sh`, `launch_from_windows.sh` et l’environnement du serveur lancé par `launch.py`. |
| État `Shared (forced)` bloquant dans `usbipd` | État résiduel de `usbipd-win`. | Pré-vol : action « Redémarrer usbipd » (UAC) puis rattachement ; correctif de terrain : `Restart-Service usbipd`. |
| Gel pendant l’écriture de `downloads.28.sqlitedb` | `pymobiledevice3` 11.55 peut envoyer tout le fichier (122 880 octets) en un seul paquet AFC WRITE (`MAXIMUM_WRITE_SIZE` = 1 GiB) ; via usbipd/WSL sur iOS 9, l’écriture unique figeait. | `afc_write_chunked()` : `fopen(..., "w")`, `fwrite` par blocs de **32 768 octets**, `fclose`. 122 880 octets = 3 × 32 Kio + 24 Kio (~0,17 s mesuré). Le même helper est utilisé pour les IPA. |
| iPad non détecté comme iPod | L’iPad expose `05ac:12ab` en mode normal, l’iPod `05ac:12aa`. | Le pré-vol reconnaît les deux VID:PID Apple (`05ac:*`) et les modes DFU (`1227`) / Recovery (`1281`) ; le parseur ne se limite pas à `12aa`. |
| `lockdownd` ne répond pas sur iPad | Dialogue « Faire confiance à cet ordinateur ? » en attente sur l’appareil. | Accepter le dialogue sur l’appareil ; rappelé à l’étape 1. |
| Conflit avec le service Apple Mobile Device | Le service Windows peut gêner `usbipd`/`lockdownd`. | Le pré-vol le détecte (`Status=Running`) et propose de l’arrêter (UAC), avec commande manuelle. |
| Refus d’appareils non cibles | Un iPod/iPad A5 est `0x8942`, mais un A12 ou un autre modèle ne doit pas être modifié. | Garde-fou `TARGET_CPID=0x8942` (via `ChipID`, repli par `ProductType` pour `iPod5,1`, `iPad2,4/5/6/7`), mode normal, iOS 9.3.5/9.3.6, non déjà activé, verrou `busy`. |
| Appareil déjà activé ou version non supportée | Le flux ne doit pas réécrire inutilement. | Vérifications avant écriture ; message explicite. |

## 4. Ce que la hacktivation locale est — et n’est pas

**Elle est** une activation **locale** : `lockdownd` considère l’appareil comme hactivé grâce au drapeau `ShouldHactivate=true` dans le cache `MobileGestalt`. L’appareil dépasse l’écran Hello et atteint un écran d’accueil utilisable, ce qui permet ensuite Safari, Carbon, Cydia, etc. Aucun compte Apple n’est requis pour le flux lui-même, mais le Wi-Fi est nécessaire sur l’appareil et sur l’hôte.

**Elle n’est pas :**
- un retrait de l’Activation Lock / « Localiser » côté serveur Apple : l’appareil reste associé au compte Apple d’origine ; seul le propriétaire légitime peut retirer cette association ;
- un déblocage de compte Apple, iCloud, App Store, FaceTime/iMessage ou un « déblocage propre » revendable ;
- une récupération des données de l’utilisateur précédent ;
- une garantie de fonctionnement de l’App Store ou du sideload d’IPA signés (des rapports tiers indiquent que la connexion à un compte Apple et le sideload peuvent ne plus fonctionner après hacktivation ; non reproduit ici) ;
- un contournement de la baseband : les iPad cellulaires (`iPad2,6/7`) ne sont pas traités, le service cellulaire n’est pas promis ;
- une persistance absolue : un reset/effacement ou une restauration peut effacer le cache `MobileGestalt` et faire réapparaître l’écran Hello ; la persistance après reboots répétés doit être vérifiée ;
- un jailbreak ;
- une exécution de checkm8 : A5 `0x8942` n’est pas exploitable depuis l’hôte WSL/Windows ; un handoff matériel externe (Pico/RP2040) reste hors périmètre ;
- un appel aux serveurs Apple ou une génération de ticket d’activation : aucun enregistrement n’est forgé, aucun identifiant Apple n’est collecté.

## 5. Carbon, iocaste untether et pourquoi le jailbreak doit parfois être relancé

- **Carbon** est un jailbreak **semi-untethered** via WebKit/Safari : sur l’écran d’accueil local, ouvrir `http://carbon.sep.lol` dans Safari, appuyer sur « Run », attendre Cydia. Les échecs ou rechargements sont normaux ; plusieurs essais sont parfois nécessaires. Carbon est un outil tiers non audité ici. Alternatives : Phoenix v6, EverPwnage, p0laris, openpwnage, kok3shi9, Blizzard (IPA sideloadée avec certificat Apple ID) — aucun ne fonctionne depuis l’écran d’Activation Lock.
- **`iocaste untether`** (paquet `com.staturnz.iocaste`, dépôt Cydia `https://lukezgd.github.io/repo`, iOS 9.3.5/9.3.6 32-bit) est un untether qui s’installe **après** un jailbreak actif (Carbon, EverPwnage…) et maintient Cydia/SSH après redémarrage. Ce n’est pas un jailbreak autonome.
- Outils utiles installés depuis Cydia : **AppSync Unified** (`ai.akemi.appsyncunified`) pour les IPA non signés, **OpenSSH** (`openssh`) pour l’accès root via SSH (mot de passe par défaut `alpine`), **Filza** pour parcourir les fichiers, `ipainstaller` pour installer un IPA en ligne de commande.
- **Pourquoi relancer Carbon après une hacktivation ?** L’hacktivation redémarre l’appareil deux fois. Un jailbreak semi-untethered (Carbon avant iocaste, ou avant que l’untether ne soit effectif) ne survit pas toujours à ces redémarrages. Cas réel observé sur l’iPad mini 1 : Cydia était présente dans `/Applications`, mais après la hacktivation `jailbroken=False` — pas de SSH USB (port 22), pas d’AFC2. Il faut alors relancer Carbon via Safari, puis réinstaller `iocaste untether`, AppSync Unified, Filza et OpenSSH.
- **SSH via USB** : `PYTHONPATH=. .venv/bin/python -m pymobiledevice3 usbmux forward 2222 22` (laisser ouvert), puis `ssh -p 2222 root@127.0.0.1` (mot de passe `alpine`). A5 Companion détecte la bannière SSH, AFC2, les applications et les paquets dpkg ; pour l’IPA, il peut exécuter `ipainstaller` si OpenSSH et `ipainstaller` sont présents.
- **Installation d’IPA** : sur un appareil jailbreaké, un IPA 32-bit compatible iOS 9 peut être transféré dans `/var/mobile/Documents` (AFC2) puis installé via `ipainstaller` ; sans AFC2, l’outil se replie sur `/Downloads` (AFC média). Vérifier d’abord la compatibilité 32-bit/iOS 9.3.6 dans l’interface.

## 6. Matériel et validation

| Élément | Valeur documentée (sans identifiant personnel) |
| --- | --- |
| Appareils validés | iPod touch 5 (`iPod5,1`) et iPad mini 1 Wi-Fi (`iPad2,5`) |
| SoC / CPID | A5 `S5L8942` / `0x8942` |
| iOS / build | 9.3.5 / `13G36` |
| Transport | Windows + WSL 2 Ubuntu + `usbipd-win` + `usbmuxd` (`/var/run/usbmuxd`) |
| Backend | `pymobiledevice3==11.55.0` |
| Résultat hacktivation | `ShouldHactivate=true` → second reboot → `ActivationState=Activated` sur les deux appareils |
| Journal de validation | `docs/HACKTIVATION_WALKTHROUGH.md` (parcours technique) |

**Non revalidé sur matériel dans la version 1.0.0** : le transfert IPA AFC2/AFC média et l’installation `ipainstaller` via paramiko, la collecte SSH d’inventaire (AFC2 testé par le code mais pas rejoué sur appareil dans cette version), et l’ensemble des correctifs pré-vol exécutés depuis l’interface (les commandes `usbipd`/PowerShell ont été vérifiées en lecture seule). Ces chemins sont couverts par des tests unitaires avec faux modules ; les limites sont documentées dans `README.md` et `docs/TESTING.md`.

## 7. Références

- `hacktiv8` : <https://github.com/overcast302/hacktiv8> (MIT) — logique `itunesstored`/MobileGestalt d’origine.
- `iocaste` : <https://github.com/staturnzz/iocaste> ; dépôt LukeZGD <https://lukezgd.github.io/repo>.
- Carbon : <http://carbon.sep.lol/> ; guide : <https://ios.cfw.guide/using-carbon>.
- Clé `ShouldHactivate` : <https://theapplewiki.com/wiki/List_of_MobileGestalt_keys>.
- `pymobiledevice3` : <https://github.com/doronz88/pymobiledevice3>.
- Legacy-iOS-Kit / checkm8-a5 (références de recherche, aucun code embarqué) : <https://github.com/LukeZGD/Legacy-iOS-Kit>, <https://github.com/LukeZGD/checkm8-a5>.
- Dépôt du projet : <https://github.com/frarthur/a5-companion>.
