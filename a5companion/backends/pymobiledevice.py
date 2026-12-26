"""Real device backend using pymobiledevice3 (normal mode / usbmux)."""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
import os
from typing import Any, Dict, Mapping

from a5companion.models import ActivationState, DeviceMode, DeviceSnapshot

CPID_BY_MODEL = {
    "iPod5,1": 0x8942,
    "iPad2,4": 0x8942,
    "iPad2,5": 0x8942,
    "iPad2,6": 0x8942,
    "iPad2,7": 0x8942,
}

JAILBREAK_APP_NAMES = frozenset({
    "cydia.app",
    "sileo.app",
    "installer.app",
    "zebra.app",
})
SSH_PORT = 22
SSH_DEFAULT_PASSWORD = "alpine"
COMPONENT_KEYS = (
    "cydia",
    "sileo",
    "ssh",
    "afc2",
    "iocaste",
    "appsync",
    "openssh",
    "filza",
    "ipainstaller",
)


def _as_int(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else 0
    if isinstance(value, (bytes, bytearray, memoryview)):
        try:
            value = bytes(value).decode("utf-8").strip()
        except (UnicodeDecodeError, ValueError):
            return 0
    text = str(value).strip()
    if not text:
        return 0
    try:
        return int(text, 0)
    except ValueError:
        try:
            return int(text, 16)
        except ValueError:
            return 0


def resolve_cpid(values: Mapping[str, Any] | None) -> int:
    """Resolve the SoC CPID from lockdown values, with a model fallback."""
    if not isinstance(values, Mapping):
        return 0
    cpid = _as_int(values.get("ChipID"))
    if cpid:
        return cpid
    product = values.get("ProductType")
    if isinstance(product, (bytes, bytearray)):
        product = bytes(product).decode("utf-8", errors="ignore")
    if isinstance(product, str):
        product = product.strip()
        return CPID_BY_MODEL.get(product, 0)
    return 0


def normalize_activation_state(value: Any) -> str:
    """Map raw lockdownd ActivationState values to the public enum strings."""
    if isinstance(value, ActivationState):
        return value.value
    if value is None:
        return ActivationState.UNKNOWN.value
    if hasattr(value, "value") and isinstance(value.value, str):
        value = value.value
    if isinstance(value, (bytes, bytearray)):
        value = bytes(value).decode("utf-8", errors="ignore")
    if not isinstance(value, str):
        return ActivationState.UNKNOWN.value
    text = value.strip().casefold()
    if text == ActivationState.ACTIVATED.value.casefold():
        return ActivationState.ACTIVATED.value
    if text == ActivationState.UNACTIVATED.value.casefold():
        return ActivationState.UNACTIVATED.value
    return ActivationState.UNKNOWN.value


def _chip_id_from_lockdown(lockdown) -> int:
    try:
        value = getattr(lockdown, "chip_id", None)
    except Exception:
        return 0
    return _as_int(value)


def _ecid_from_lockdown(values: Mapping[str, Any], lockdown) -> int:
    candidates = [values.get("UniqueChipID")]
    try:
        candidates.append(getattr(lockdown, "unique_chip_id", None))
    except Exception:
        pass
    try:
        candidates.append(getattr(lockdown, "ecid", None))
    except Exception:
        pass
    for candidate in candidates:
        ecid = _as_int(candidate)
        if ecid:
            return ecid
    return 0


async def _close_lockdown(lockdown) -> None:
    if lockdown is None:
        return
    try:
        result = lockdown.close()
        if inspect.isawaitable(result):
            await result
    except Exception:
        pass


class PymobiledeviceBackend:
    name = "pymobiledevice3"
    supports_write = True

    def __init__(
        self,
        timeout: float = 15.0,
        activation_timeout: float = 180.0,
        wait_activation: bool = True,
    ):
        self.timeout = float(timeout)
        self.activation_timeout = float(activation_timeout)
        self.wait_activation = bool(wait_activation)

    @staticmethod
    def is_available() -> bool:
        return importlib.util.find_spec("pymobiledevice3") is not None

    async def _detect_jailbroken_ssh(self, lockdown, timeout: float) -> bool:
        sock = None
        try:
            from pymobiledevice3.usbmux import select_device

            udid = getattr(lockdown, "udid", None)
            device = await asyncio.wait_for(select_device(udid=udid), timeout=timeout)
            if device is None:
                return False
            sock = await asyncio.wait_for(device.connect(SSH_PORT), timeout=timeout)
            sock.settimeout(timeout)
            banner = await asyncio.wait_for(
                asyncio.to_thread(sock.recv, 16), timeout=timeout
            )
            return bytes(banner).startswith(b"SSH-")
        except Exception:
            return False
        finally:
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass

    async def _detect_jailbroken_afc(self, lockdown, timeout: float) -> bool:
        try:
            from pymobiledevice3.services.afc import AfcService

            async def _check() -> bool:
                async with AfcService(
                    lockdown=lockdown, service_name="com.apple.afc2"
                ) as afc:
                    entries = await afc.listdir("/Applications")
                    return any(
                        str(name).strip().lower() in JAILBREAK_APP_NAMES
                        for name in entries
                    )

            return bool(await asyncio.wait_for(_check(), timeout=timeout))
        except Exception:
            return False

    async def _detect_jailbroken(self, lockdown) -> bool:
        timeout = max(0.5, min(self.timeout, 5.0))
        if await self._detect_jailbroken_ssh(lockdown, timeout):
            return True
        return await self._detect_jailbroken_afc(lockdown, timeout)

    # ------------------------------------------------------------------
    # Optional SSH helpers (paramiko) and component detection
    # ------------------------------------------------------------------
    async def _open_ssh_socket(self, lockdown, timeout: float):
        from pymobiledevice3.usbmux import select_device

        udid = getattr(lockdown, "udid", None)
        device = await asyncio.wait_for(select_device(udid=udid), timeout=timeout)
        if device is None:
            return None
        return await asyncio.wait_for(device.connect(SSH_PORT), timeout=timeout)

    def _ssh_password(self) -> str:
        return os.environ.get("A5_SSH_PASSWORD") or SSH_DEFAULT_PASSWORD

    async def _ssh_exec(
        self, lockdown, command: str, timeout: Optional[float] = None
    ) -> tuple[int, str, str]:
        """Run a command as root over SSH through the usbmux socket.

        Requires the optional ``paramiko`` dependency and OpenSSH already
        installed on the device.  Raises RuntimeError if unavailable.
        """
        timeout = float(timeout or max(0.5, min(self.timeout, 20.0)))
        try:
            import paramiko
        except ImportError as exc:  # pragma: no cover - paramiko is optional
            raise RuntimeError("paramiko is not installed (optional SSH support)") from exc
        sock = await self._open_ssh_socket(lockdown, timeout)
        if sock is None:
            raise RuntimeError("SSH device endpoint not available via usbmux")

        def _run() -> tuple[int, str, str]:
            transport = paramiko.Transport(sock)
            try:
                transport.banner_timeout = timeout
                transport.connect(username="root", password=self._ssh_password())
                channel = transport.open_session()
                channel.settimeout(timeout)
                channel.exec_command(command)
                stdout = channel.makefile("rb").read().decode("utf-8", errors="replace")
                stderr = channel.makefile_stderr("rb").read().decode("utf-8", errors="replace")
                code = channel.recv_exit_status()
                return int(code), stdout, stderr
            finally:
                try:
                    transport.close()
                except Exception:
                    pass
                try:
                    sock.close()
                except Exception:
                    pass

        return await asyncio.wait_for(asyncio.to_thread(_run), timeout=timeout + 5.0)

    @staticmethod
    def _parse_component_dump(output: str) -> Dict[str, Any]:
        """Parse the marker-delimited output of the SSH inventory command."""
        sections: Dict[str, str] = {}
        current = None
        for raw in (output or "").splitlines():
            line = raw.strip()
            if line in ("__APPS__", "__DPKG__", "__BIN__", "__END__"):
                current = line.strip("_")
                sections.setdefault(current, "")
                continue
            if current:
                sections[current] += line + "\n"
        return sections

    async def _collect_components(self, lockdown) -> Dict[str, bool]:
        """Best-effort detection of jailbreak components (safe booleans only)."""
        timeout = max(0.5, min(self.timeout, 6.0))
        components: Dict[str, bool] = {key: False for key in COMPONENT_KEYS}
        components["ssh"] = await self._detect_jailbroken_ssh(lockdown, timeout)

        apps: list[str] = []
        dpkg_text = ""
        bins: list[str] = []

        try:
            from pymobiledevice3.services.afc import AfcService

            async def _via_afc() -> None:
                nonlocal apps, dpkg_text, bins
                async with AfcService(
                    lockdown=lockdown, service_name="com.apple.afc2"
                ) as afc:
                    apps = [str(x) for x in await afc.listdir("/Applications")]
                    components["afc2"] = True
                    try:
                        raw = await afc.get_file_contents("/var/lib/dpkg/status")
                        if isinstance(raw, (bytes, bytearray)):
                            dpkg_text = bytes(raw).decode("utf-8", errors="ignore")
                        elif isinstance(raw, str):
                            dpkg_text = raw
                    except Exception:
                        pass
                    for remote_dir in ("/usr/bin", "/usr/sbin"):
                        try:
                            entries = await afc.listdir(remote_dir)
                            bins.extend(str(x) for x in entries)
                        except Exception:
                            pass

            await asyncio.wait_for(_via_afc(), timeout=timeout)
        except Exception:
            pass

        if components["ssh"] and not components["afc2"]:
            try:
                command = (
                    "echo __APPS__; ls /Applications 2>/dev/null; "
                    "echo __DPKG__; cat /var/lib/dpkg/status 2>/dev/null; "
                    "echo __BIN__; ls /usr/bin/ipainstaller /usr/sbin/sshd 2>/dev/null; "
                    "echo __END__"
                )
                _code, stdout, _stderr = await self._ssh_exec(
                    lockdown, command, timeout=timeout
                )
                sections = self._parse_component_dump(stdout)
                apps = [line.strip() for line in sections.get("APPS", "").splitlines() if line.strip()]
                dpkg_text = sections.get("DPKG", "")
                bins = [line.strip() for line in sections.get("BIN", "").splitlines() if line.strip()]
                if apps or dpkg_text or bins:
                    # SSH inventory succeeded; treat AFC2 as unavailable unless
                    # it was already confirmed above.
                    components["afc2"] = components["afc2"]
            except Exception:
                pass

        lower_apps = {os.path.basename(app).lower() for app in apps if app}
        components["cydia"] = "cydia.app" in lower_apps
        components["sileo"] = bool(lower_apps & {"sileo.app", "zebra.app", "installer.app"})
        components["filza"] = "filza.app" in lower_apps
        lower_bins = {os.path.basename(b).lower() for b in bins if b}
        if "ipainstaller" in lower_bins:
            components["ipainstaller"] = True
        if "sshd" in lower_bins:
            components["openssh"] = True
        if apps and "cydia.app" in lower_apps:
            # Cydia present through SSH/AFC2 is enough to flag the component.
            components["cydia"] = True

        if dpkg_text:
            from a5companion.jailbreak import installed_package_names, package_presence

            names = installed_package_names(dpkg_text)
            presence = package_presence(names)
            for key in ("iocaste", "appsync", "openssh", "filza"):
                if presence.get(key):
                    components[key] = True
            if any(name.lower() == "ipainstaller" for name in names):
                components["ipainstaller"] = True
        return components

    async def probe(self) -> DeviceSnapshot:
        try:
            from pymobiledevice3.lockdown import create_using_usbmux
        except ImportError as exc:
            raise RuntimeError(
                "pymobiledevice3 is not installed. Install with: pip install -r requirements.txt"
            ) from exc

        try:
            lockdown = await asyncio.wait_for(
                create_using_usbmux(), timeout=self.timeout
            )
        except (asyncio.TimeoutError, TimeoutError):
            return DeviceSnapshot(
                connected=False,
                backend=self.name,
                note="Timed out waiting for a normal-mode device via usbmux",
            )
        except Exception as exc:
            return DeviceSnapshot(
                connected=False,
                backend=self.name,
                note=f"No normal-mode device visible via usbmux: {exc}",
            )

        try:
            try:
                values = await asyncio.wait_for(
                    lockdown.get_value(), timeout=self.timeout
                )
            except (asyncio.TimeoutError, TimeoutError):
                return DeviceSnapshot(
                    connected=False,
                    backend=self.name,
                    note="Timed out reading device values from lockdownd",
                )
            if not isinstance(values, dict):
                values = {}
            product = str(values.get("ProductType") or "").strip()
            version = str(values.get("ProductVersion") or "").strip()
            build = str(values.get("BuildVersion") or "").strip()
            state = normalize_activation_state(values.get("ActivationState"))
            cpid = resolve_cpid(values) or _chip_id_from_lockdown(lockdown)
            ecid = _ecid_from_lockdown(values, lockdown)
            try:
                jailbroken = await asyncio.wait_for(
                    self._detect_jailbroken(lockdown), timeout=self.timeout
                )
            except Exception:
                jailbroken = False
            components: Dict[str, Any] = {}
            if jailbroken:
                try:
                    components = await asyncio.wait_for(
                        self._collect_components(lockdown), timeout=self.timeout + 6.0
                    )
                except Exception:
                    components = {}
            return DeviceSnapshot(
                connected=True,
                mode=DeviceMode.NORMAL.value,
                product_type=product,
                product_version=version,
                build_version=build,
                cpid=cpid,
                ecid=ecid,
                activation_state=state,
                jailbroken=jailbroken,
                pwned=False,
                backend=self.name,
                note="Normal mode via lockdownd/usbmux",
                components=components,
            )
        except Exception as exc:
            return DeviceSnapshot(
                connected=False,
                backend=self.name,
                note=f"Failed to read device state: {exc}",
            )
        finally:
            await _close_lockdown(lockdown)

    async def hacktivate(self, log) -> DeviceSnapshot:
        try:
            from pymobiledevice3.lockdown import create_using_usbmux
            from a5companion.legacy_hacktivation import (
                ItunesstoredHacktivation,
                parse_version,
                wait_for_activation,
            )
        except ImportError as exc:
            raise RuntimeError(
                "pymobiledevice3 is not installed. Install with: pip install -r requirements.txt"
            ) from exc

        try:
            lockdown = await asyncio.wait_for(
                create_using_usbmux(), timeout=self.timeout
            )
        except (asyncio.TimeoutError, TimeoutError) as exc:
            raise RuntimeError(
                "Timed out opening a lockdownd session via usbmux"
            ) from exc
        except Exception as exc:
            raise RuntimeError(
                f"Failed to open a lockdownd session via usbmux: {exc}"
            ) from exc

        already_activated = False
        try:
            try:
                values = await asyncio.wait_for(
                    lockdown.get_value(), timeout=self.timeout
                )
            except (asyncio.TimeoutError, TimeoutError) as exc:
                raise RuntimeError("Timed out reading lockdown values") from exc
            except Exception as exc:
                raise RuntimeError(f"Failed to read lockdown values: {exc}") from exc
            if not isinstance(values, dict):
                values = {}
            state = normalize_activation_state(values.get("ActivationState"))
            if state == ActivationState.ACTIVATED.value:
                log("Device already reports Activated; nothing to do.")
                already_activated = True
            else:
                raw_version = values.get("ProductVersion")
                version = parse_version(raw_version)
                if not ((7,) <= version <= (10, 3, 4)):
                    raise RuntimeError(
                        f"Unsupported iOS version for local hacktivation: {raw_version!r}"
                    )
                product = str(values.get("ProductType") or "").strip() or "unknown device"
                build = str(values.get("BuildVersion") or "").strip() or "unknown build"
                log(f"Device: {product} iOS {raw_version or '?'} ({build})")
                log("Starting local hacktivation (itunesstored/MobileGestalt cache)...")
                service = ItunesstoredHacktivation(log=log)
                await service.run(lockdown)
        finally:
            await _close_lockdown(lockdown)

        if already_activated:
            return await self.probe()

        if self.wait_activation:
            await wait_for_activation(
                log=log,
                timeout=self.activation_timeout,
                reconnect_timeout=self.activation_timeout,
            )
        return await self.probe()

    async def install_ipa(
        self,
        local_path: str,
        safe_filename: str,
        log,
        install: bool = True,
        cleanup: bool = True,
    ) -> Dict[str, Any]:
        """Transfer a validated IPA to the device and optionally install it over SSH.

        Primary target: ``/var/mobile/Documents/<safe>.ipa`` through AFC2 when
        jailbroken.  Fallback: media AFC ``/Downloads/<safe>.ipa`` (exposed as
        ``/var/mobile/Media/Downloads/<safe>.ipa``).  Installation uses
        ``ipainstaller`` over SSH (paramiko) only when SSH and the binary are
        both available; otherwise the file is kept and manual commands are
        returned.  Every transfer is chunked at 32 KiB (see docs/HISTORY-A5.md).
        """
        from pymobiledevice3.lockdown import create_using_usbmux
        from pymobiledevice3.services.afc import AfcService

        from a5companion.ipa import (
            afc_write_file_chunked,
            device_documents_path,
            format_size,
            media_downloads_path,
        )

        local_path = str(local_path)
        if not os.path.isfile(local_path):
            raise RuntimeError(f"Fichier IPA introuvable : {local_path}")
        size_bytes = os.path.getsize(local_path)

        try:
            lockdown = await asyncio.wait_for(
                create_using_usbmux(), timeout=self.timeout
            )
        except (asyncio.TimeoutError, TimeoutError) as exc:
            raise RuntimeError("Timed out opening a lockdownd session via usbmux") from exc
        except Exception as exc:
            raise RuntimeError(f"Failed to open a lockdownd session via usbmux: {exc}") from exc

        transfer_timeout = max(self.activation_timeout, 300.0)
        try:
            try:
                values = await asyncio.wait_for(
                    lockdown.get_value(), timeout=self.timeout
                )
            except (asyncio.TimeoutError, TimeoutError) as exc:
                raise RuntimeError("Timed out reading lockdown values") from exc
            if not isinstance(values, dict):
                values = {}
            state = normalize_activation_state(values.get("ActivationState"))
            if state != ActivationState.ACTIVATED.value:
                raise RuntimeError(
                    "L'appareil doit être activé localement (ActivationState=Activated) "
                    "avant de transférer un IPA."
                )

            log(f"Transfert IPA : {safe_filename} ({format_size(size_bytes)})")
            transferred_path = ""
            used_afc2 = False
            try:
                async with AfcService(
                    lockdown=lockdown, service_name="com.apple.afc2"
                ) as afc:
                    remote = device_documents_path(safe_filename)
                    log(f"Écriture AFC2 vers {remote} (blocs de 32 Kio)...")
                    await asyncio.wait_for(
                        afc_write_file_chunked(afc, remote, local_path),
                        timeout=transfer_timeout,
                    )
                    transferred_path = remote
                    used_afc2 = True
            except Exception as exc:
                log(f"AFC2 indisponible ({exc}) : repli sur AFC média (Downloads)...")
                async with AfcService(lockdown=lockdown) as afc:
                    remote = media_downloads_path(safe_filename)
                    log(f"Écriture AFC média vers {remote} (blocs de 32 Kio)...")
                    await asyncio.wait_for(
                        afc_write_file_chunked(afc, remote, local_path),
                        timeout=transfer_timeout,
                    )
                    transferred_path = remote
            log(f"Wrote {transferred_path} ({format_size(size_bytes)})")

            install_remote = transferred_path
            if transferred_path.startswith("/Downloads/"):
                install_remote = "/var/mobile/Media" + transferred_path
            manual_command = f"ipainstaller {install_remote}"

            installed = False
            ssh_used = False
            cleaned = False
            message = f"IPA transféré dans {transferred_path}."
            if install:
                ssh_available = await self._detect_jailbroken_ssh(
                    lockdown, timeout=min(self.timeout, 5.0)
                )
                if ssh_available:
                    try:
                        log("SSH disponible : vérification d'ipainstaller...")
                        code, stdout, _stderr = await self._ssh_exec(
                            lockdown,
                            "command -v ipainstaller || which ipainstaller",
                            timeout=min(self.timeout, 12.0),
                        )
                        ipainstaller_path = (
                            stdout.strip().splitlines()[0].strip() if stdout.strip() else ""
                        )
                        if code != 0 or not ipainstaller_path:
                            log(
                                "ipainstaller introuvable sur l'appareil : "
                                "installation manuelle requise (Cydia ou Filza)."
                            )
                            message = (
                                f"IPA transféré dans {transferred_path}. ipainstaller absent : "
                                f"installez-le via Cydia ou utilisez Filza. Commande : {manual_command}"
                            )
                        else:
                            log(f"Installation via {ipainstaller_path} {install_remote} ...")
                            code, stdout, stderr = await self._ssh_exec(
                                lockdown,
                                f"{ipainstaller_path} {install_remote}",
                                timeout=max(self.timeout * 4, 120.0),
                            )
                            ssh_used = True
                            combined = "\n".join(part for part in (stdout.strip(), stderr.strip()) if part)
                            if code == 0:
                                installed = True
                                message = f"IPA installé via ipainstaller : {install_remote}"
                                if combined:
                                    message += f" — {combined[:200]}"
                                log(message)
                            else:
                                log(f"ipainstaller a échoué (code {code}) : {combined[:300]}")
                                message = (
                                    f"IPA transféré dans {transferred_path}, mais ipainstaller a échoué "
                                    f"(code {code}). Commande manuelle : {manual_command}"
                                )
                    except Exception as exc:
                        log(f"Installation SSH impossible : {exc}")
                        message = (
                            f"IPA transféré dans {transferred_path}. Installation SSH impossible ({exc}). "
                            f"Commande manuelle : {manual_command}"
                        )
                else:
                    log(
                        "SSH/OpenSSH indisponible : fichier conservé sur l'appareil, "
                        "installation manuelle via Filza ou ipainstaller."
                    )
                    message = (
                        f"IPA transféré dans {transferred_path}. OpenSSH/ipainstaller indisponible : "
                        f"installez l'IPA via Filza ou la commande : {manual_command}"
                    )

            if cleanup and installed:
                try:
                    if used_afc2:
                        async with AfcService(
                            lockdown=lockdown, service_name="com.apple.afc2"
                        ) as afc:
                            await afc.rm(transferred_path)
                    else:
                        async with AfcService(lockdown=lockdown) as afc:
                            await afc.rm(transferred_path)
                    cleaned = True
                    log(f"Nettoyage : {transferred_path} supprimé de l'appareil.")
                except Exception as exc:
                    log(f"Nettoyage impossible : {exc}")

            return {
                "ok": True,
                "filename": safe_filename,
                "device_path": transferred_path,
                "bytes": size_bytes,
                "installed": installed,
                "ssh_used": ssh_used,
                "cleaned": cleaned,
                "used_afc2": used_afc2,
                "command": manual_command,
                "message": message,
            }
        finally:
            await _close_lockdown(lockdown)
