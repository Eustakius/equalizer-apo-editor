"""Equalizer APO Device Manager & Registry Integration.

Provides device discovery, status inspection, and registry manipulation to install
or remove Equalizer APO (LFX and EFX Audio Processing Objects) on Windows MMDevices.
"""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
import json
import os
import subprocess
import sys
import tempfile
from typing import Literal

try:
    import winreg
except ImportError:
    winreg = None  # Non-Windows fallback for linting / mocking

# Equalizer APO CLSIDs registered under HKLM\SOFTWARE\Classes\AudioEngine\AudioProcessingObjects
APO_LFX_CLSID = "{EACD2258-FCAC-4FF4-B36D-419E924A6D79}"
APO_EFX_CLSID = "{EC1CC9CE-FAED-4822-828A-82A81A6F018F}"

# Core Audio PKEYs in FxProperties
PKEY_LFX_STREAM_EFFECT = "{d04e05a6-594b-4fb6-a80d-01af5eed7d1d},1"
PKEY_GFX_ENDPOINT_EFFECT = "{d04e05a6-594b-4fb6-a80d-01af5eed7d1d},2"
PKEY_FX_STREAM_EFFECT = "{d04e05a6-594b-4fb6-a80d-01af5eed7d1d},5"
PKEY_FX_MODE_EFFECT = "{d04e05a6-594b-4fb6-a80d-01af5eed7d1d},6"
PKEY_FX_ENDPOINT_EFFECT = "{d04e05a6-594b-4fb6-a80d-01af5eed7d1d},7"

PKEY_SFX_PROCESSING_MODES = "{d3993a3f-99c2-4402-b5ec-a92a0367664b},5"
PKEY_MFX_PROCESSING_MODES = "{d3993a3f-99c2-4402-b5ec-a92a0367664b},6"
PKEY_EFX_PROCESSING_MODES = "{d3993a3f-99c2-4402-b5ec-a92a0367664b},7"

PKEY_AUDIO_ENDPOINT_DISABLE_SYSFX = "{1da5d803-d492-4edd-8c23-e0c0ffee7f0e},5"
AUDIO_SIGNALPROCESSINGMODE_DEFAULT = "{C18E2F7E-933D-4965-B7D1-1EEF228D2AF3}"

# Friendly Name & Adapter PKEYs in Properties
PKEY_DEVICE_FRIENDLYNAME = "{a45c254e-df1c-4efd-8020-67d146a850e0},2"
PKEY_DEVICE_ADAPTER_1 = "{b3f8fa53-0004-438e-9003-51a46e139bfc},6"
PKEY_DEVICE_ADAPTER_2 = "{b3f8fa53-0004-438e-9002-51a46e12930c},6"
PKEY_DEVICE_ADAPTER_3 = "{b3f8fa53-0004-438e-9003-51a46e139bfc},26"


@dataclass
class AudioDevice:
    guid: str
    name: str
    adapter: str
    flow: Literal["Render", "Capture"]
    state: int  # 1 = Active, 2 = Disabled, 4 = Not present, 8 = Unplugged
    apo_installed: bool
    apo_mode: str = ""  # "SFX/EFX", "LFX/GFX", "SFX/MFX", or ""
    is_default: bool = False

    @property
    def display_name(self) -> str:
        if self.adapter and self.adapter != self.name:
            return f"{self.name} ({self.adapter})"
        return self.name

    @property
    def state_str(self) -> str:
        if self.state == 1:
            return "Active"
        elif self.state == 2:
            return "Disabled"
        elif self.state in (4, 8):
            return "Unplugged"
        return "Unknown"


def is_admin() -> bool:
    """Check if current process has administrative elevation."""
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def list_devices(
    flow: Literal["Render", "Capture"] = "Render",
    include_unplugged: bool = True,
) -> list[AudioDevice]:
    """Scan the Windows MMDevices registry and return all audio endpoints."""
    if winreg is None or os.name != "nt":
        return []

    root_path = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\{flow}"
    devices: list[AudioDevice] = []

    try:
        root_key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root_path)
    except OSError:
        return devices

    count = winreg.QueryInfoKey(root_key)[0]
    for i in range(count):
        try:
            guid = winreg.EnumKey(root_key, i)
        except OSError:
            continue

        dev_path = rf"{root_path}\{guid}"
        state = 0
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, dev_path) as dev_key:
                try:
                    state, _ = winreg.QueryValueEx(dev_key, "DeviceState")
                except OSError:
                    state = 0
        except OSError:
            continue

        # Filter out unplugged if requested
        if not include_unplugged and state != 1:
            continue

        name = "Unknown Device"
        adapter = ""
        prop_path = rf"{dev_path}\Properties"
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, prop_path) as prop_key:
                try:
                    name, _ = winreg.QueryValueEx(prop_key, PKEY_DEVICE_FRIENDLYNAME)
                except OSError:
                    pass

                for a_key in (PKEY_DEVICE_ADAPTER_1, PKEY_DEVICE_ADAPTER_2, PKEY_DEVICE_ADAPTER_3):
                    try:
                        val, _ = winreg.QueryValueEx(prop_key, a_key)
                        if val:
                            adapter = str(val)
                            break
                    except OSError:
                        pass
        except OSError:
            pass

        # Check Equalizer APO installation status in FxProperties
        apo_installed = False
        apo_mode = ""
        fx_path = rf"{dev_path}\FxProperties"
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, fx_path) as fx_key:
                val_count = winreg.QueryInfoKey(fx_key)[1]
                keys_present: dict[str, str] = {}
                for v in range(val_count):
                    try:
                        v_name, v_val, _ = winreg.EnumValue(fx_key, v)
                        if isinstance(v_val, str):
                            upper_val = v_val.upper()
                            if "EACD2258" in upper_val or "EC1CC9CE" in upper_val:
                                apo_installed = True
                                keys_present[v_name.strip()] = upper_val
                    except OSError:
                        continue
                if apo_installed:
                    if any(k.endswith(",1") or k.endswith(",2") for k in keys_present):
                        apo_mode = "LFX/GFX"
                    elif any(k.endswith(",6") for k in keys_present):
                        apo_mode = "SFX/MFX"
                    else:
                        apo_mode = "SFX/EFX"
        except OSError:
            pass

        devices.append(
            AudioDevice(
                guid=guid,
                name=name,
                adapter=adapter,
                flow=flow,
                state=state,
                apo_installed=apo_installed,
                apo_mode=apo_mode,
            )
        )

    # Sort: Active first, then by Friendly Name
    devices.sort(key=lambda d: (0 if d.state == 1 else 1, d.name.lower()))
    return devices


def format_device_directive(device: AudioDevice) -> str:
    """Format an Equalizer APO Device directive for config.txt."""
    if device.name:
        return f'"{device.name}" {device.guid}'
    return device.guid


def _normalize_guid_flow(
    item: str | tuple[str, str], default_flow: str
) -> tuple[str, str]:
    """Normalize a guid or (flow, guid)/(guid, flow) pair into (guid, flow)."""
    if isinstance(item, tuple):
        first, second = item
        if first in ("Render", "Capture"):
            return second, first
        return first, second
    return item, default_flow


def generate_powershell_installer_script(
    install_guids: list[str | tuple[str, str]],
    uninstall_guids: list[str | tuple[str, str]],
    flow: str = "Render",
    mode: Literal["SFX/EFX", "LFX/GFX", "SFX/MFX"] = "SFX/EFX",
) -> str:
    """Generate an elevated PowerShell script that sets ownership, updates registry keys,
    and restarts the Windows Audio service.
    """
    script_lines = [
        "$ErrorActionPreference = 'Stop'",
        r"$code = @'",
        "using System;",
        "using System.Runtime.InteropServices;",
        "using System.Security.Principal;",
        "using System.Security.AccessControl;",
        "using Microsoft.Win32;",
        "public class RegSecurityHelper {",
        "    [DllImport(\"advapi32.dll\", SetLastError = true)]",
        "    public static extern bool OpenProcessToken(IntPtr ProcessHandle, uint DesiredAccess, out IntPtr TokenHandle);",
        "    [DllImport(\"advapi32.dll\", SetLastError = true, CharSet = CharSet.Auto)]",
        "    public static extern bool LookupPrivilegeValue(string lpSystemName, string lpName, out long lpLuid);",
        "    [StructLayout(LayoutKind.Sequential, Pack = 1)]",
        "    public struct TOKEN_PRIVILEGES { public int PrivilegeCount; public long Luid; public int Attributes; }",
        "    [DllImport(\"advapi32.dll\", SetLastError = true)]",
        "    public static extern bool AdjustTokenPrivileges(IntPtr TokenHandle, bool DisableAllPrivileges, ref TOKEN_PRIVILEGES NewState, int BufferLength, IntPtr PreviousState, IntPtr ReturnLength);",
        "    public static void EnablePrivilege(string privilege) {",
        "        IntPtr hToken;",
        "        OpenProcessToken(System.Diagnostics.Process.GetCurrentProcess().Handle, 0x0020 | 0x0008, out hToken);",
        "        TOKEN_PRIVILEGES tp = new TOKEN_PRIVILEGES { PrivilegeCount = 1, Attributes = 2 };",
        "        LookupPrivilegeValue(null, privilege, out tp.Luid);",
        "        AdjustTokenPrivileges(hToken, false, ref tp, 0, IntPtr.Zero, IntPtr.Zero);",
        "    }",
        "    public static bool TakeOwnershipAndGrantAdmin(string subkeyPath) {",
        "        EnablePrivilege(\"SeTakeOwnershipPrivilege\");",
        "        EnablePrivilege(\"SeRestorePrivilege\");",
        "        using (RegistryKey key = Registry.LocalMachine.OpenSubKey(subkeyPath, RegistryKeyPermissionCheck.ReadWriteSubTree, RegistryRights.TakeOwnership)) {",
        "            if (key == null) return false;",
        "            RegistrySecurity sec = key.GetAccessControl();",
        "            sec.SetOwner(new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid, null));",
        "            key.SetAccessControl(sec);",
        "        }",
        "        using (RegistryKey key = Registry.LocalMachine.OpenSubKey(subkeyPath, RegistryKeyPermissionCheck.ReadWriteSubTree, RegistryRights.ChangePermissions)) {",
        "            if (key == null) return false;",
        "            RegistrySecurity sec = key.GetAccessControl();",
        "            sec.AddAccessRule(new RegistryAccessRule(new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid, null), RegistryRights.FullControl, InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit, PropagationFlags.None, AccessControlType.Allow));",
        "            key.SetAccessControl(sec);",
        "        }",
        "        return true;",
        "    }",
        "}",
        "'@",
        "Add-Type -TypeDefinition $code",
    ]

    # Install block
    for item in install_guids:
        guid, dev_flow = _normalize_guid_flow(item, flow)
        key_rel = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\{dev_flow}\{guid}\FxProperties"
        device_ops = [
            f"[RegSecurityHelper]::TakeOwnershipAndGrantAdmin('{key_rel}') | Out-Null",
            f"$key = [Microsoft.Win32.Registry]::LocalMachine.OpenSubKey('{key_rel}', $true)",
            "if ($key) {",
        ]

        if mode == "LFX/GFX":
            device_ops.extend([
                f"    $key.SetValue('{PKEY_LFX_STREAM_EFFECT}', '{APO_LFX_CLSID}', [Microsoft.Win32.RegistryValueKind]::String)",
                f"    $key.SetValue('{PKEY_GFX_ENDPOINT_EFFECT}', '{APO_EFX_CLSID}', [Microsoft.Win32.RegistryValueKind]::String)",
                f"    try {{ $key.DeleteValue('{PKEY_FX_STREAM_EFFECT}') }} catch {{}}",
                f"    try {{ $key.DeleteValue('{PKEY_FX_MODE_EFFECT}') }} catch {{}}",
                f"    try {{ $key.DeleteValue('{PKEY_FX_ENDPOINT_EFFECT}') }} catch {{}}",
            ])
        elif mode == "SFX/MFX":
            device_ops.extend([
                f"    $key.SetValue('{PKEY_FX_STREAM_EFFECT}', '{APO_LFX_CLSID}', [Microsoft.Win32.RegistryValueKind]::String)",
                f"    $key.SetValue('{PKEY_SFX_PROCESSING_MODES}', [string[]]@('{AUDIO_SIGNALPROCESSINGMODE_DEFAULT}'), [Microsoft.Win32.RegistryValueKind]::MultiString)",
                f"    $key.SetValue('{PKEY_FX_MODE_EFFECT}', '{APO_EFX_CLSID}', [Microsoft.Win32.RegistryValueKind]::String)",
                f"    $key.SetValue('{PKEY_MFX_PROCESSING_MODES}', [string[]]@('{AUDIO_SIGNALPROCESSINGMODE_DEFAULT}'), [Microsoft.Win32.RegistryValueKind]::MultiString)",
                f"    try {{ $key.DeleteValue('{PKEY_LFX_STREAM_EFFECT}') }} catch {{}}",
                f"    try {{ $key.DeleteValue('{PKEY_GFX_ENDPOINT_EFFECT}') }} catch {{}}",
                f"    try {{ $key.DeleteValue('{PKEY_FX_ENDPOINT_EFFECT}') }} catch {{}}",
                f"    try {{ $key.DeleteValue('{PKEY_EFX_PROCESSING_MODES}') }} catch {{}}",
            ])
        else:  # SFX/EFX (Windows 10/11 default)
            device_ops.extend([
                f"    $key.SetValue('{PKEY_FX_STREAM_EFFECT}', '{APO_LFX_CLSID}', [Microsoft.Win32.RegistryValueKind]::String)",
                f"    $key.SetValue('{PKEY_SFX_PROCESSING_MODES}', [string[]]@('{AUDIO_SIGNALPROCESSINGMODE_DEFAULT}'), [Microsoft.Win32.RegistryValueKind]::MultiString)",
                f"    $key.SetValue('{PKEY_FX_ENDPOINT_EFFECT}', '{APO_EFX_CLSID}', [Microsoft.Win32.RegistryValueKind]::String)",
                f"    $key.SetValue('{PKEY_EFX_PROCESSING_MODES}', [string[]]@('{AUDIO_SIGNALPROCESSINGMODE_DEFAULT}'), [Microsoft.Win32.RegistryValueKind]::MultiString)",
                f"    try {{ $key.DeleteValue('{PKEY_LFX_STREAM_EFFECT}') }} catch {{}}",
                f"    try {{ $key.DeleteValue('{PKEY_GFX_ENDPOINT_EFFECT}') }} catch {{}}",
                f"    try {{ $key.DeleteValue('{PKEY_FX_MODE_EFFECT}') }} catch {{}}",
                f"    try {{ $key.DeleteValue('{PKEY_MFX_PROCESSING_MODES}') }} catch {{}}",
            ])

        device_ops.extend([
            "    try { $key.DeleteValue('{d04e05a6-594b-4fb6-a80d-01af5eed7d1d},3') } catch {}",
            "    try { $key.DeleteValue('{b725f130-47ef-101a-a5f1-02608c9eebac},10') } catch {}",
            f"    $key.SetValue('{PKEY_AUDIO_ENDPOINT_DISABLE_SYSFX}', 0, [Microsoft.Win32.RegistryValueKind]::DWord)",
            "    $key.Close()",
            "}",
        ])
        script_lines.extend(device_ops)

    # Uninstall block
    for item in uninstall_guids:
        guid, dev_flow = _normalize_guid_flow(item, flow)
        key_rel = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\{dev_flow}\{guid}\FxProperties"
        script_lines.extend([
            f"[RegSecurityHelper]::TakeOwnershipAndGrantAdmin('{key_rel}') | Out-Null",
            f"$key = [Microsoft.Win32.Registry]::LocalMachine.OpenSubKey('{key_rel}', $true)",
            "if ($key) {",
            f"    try {{ $key.DeleteValue('{PKEY_LFX_STREAM_EFFECT}') }} catch {{}}",
            f"    try {{ $key.DeleteValue('{PKEY_GFX_ENDPOINT_EFFECT}') }} catch {{}}",
            f"    try {{ $key.DeleteValue('{PKEY_FX_STREAM_EFFECT}') }} catch {{}}",
            f"    try {{ $key.DeleteValue('{PKEY_SFX_PROCESSING_MODES}') }} catch {{}}",
            f"    try {{ $key.DeleteValue('{PKEY_FX_MODE_EFFECT}') }} catch {{}}",
            f"    try {{ $key.DeleteValue('{PKEY_MFX_PROCESSING_MODES}') }} catch {{}}",
            f"    try {{ $key.DeleteValue('{PKEY_FX_ENDPOINT_EFFECT}') }} catch {{}}",
            f"    try {{ $key.DeleteValue('{PKEY_EFX_PROCESSING_MODES}') }} catch {{}}",
            "    $key.Close()",
            "}",
        ])

    # Restart audio service so changes are picked up live
    script_lines.extend([
        "Restart-Service -Name 'Audiosrv' -Force",
    ])

    return "\r\n".join(script_lines)


def apply_apo_configuration(
    install_guids: list[str | tuple[str, str]],
    uninstall_guids: list[str | tuple[str, str]],
    flow: Literal["Render", "Capture"] = "Render",
    mode: Literal["SFX/EFX", "LFX/GFX", "SFX/MFX"] = "SFX/EFX",
) -> tuple[bool, str]:
    """Apply APO registration changes to the specified devices.

    If not elevated, requests UAC elevation once and executes seamlessly.
    """
    if not install_guids and not uninstall_guids:
        return True, "No changes requested."

    ps_code = generate_powershell_installer_script(install_guids, uninstall_guids, flow, mode=mode)

    # Write temporary script
    temp_dir = tempfile.gettempdir()
    script_path = os.path.join(temp_dir, "apo_device_installer.ps1")
    with open(script_path, "w", encoding="utf-8") as f:
        f.write(ps_code)

    try:
        if is_admin():
            # Run directly in elevated process
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script_path],
                capture_output=True,
                text=True,
                timeout=25,
            )
            if result.returncode == 0:
                return True, "Successfully updated Equalizer APO devices and restarted audio service."
            return False, f"Installation script failed: {result.stderr or result.stdout}"
        else:
            # Trigger Windows UAC elevation via ShellExecuteW
            ret = ctypes.windll.shell32.ShellExecuteW(
                None,
                "runas",
                "powershell.exe",
                f"-NoProfile -ExecutionPolicy Bypass -File \"{script_path}\"",
                None,
                1,  # SW_SHOWNORMAL
            )
            # ShellExecuteW returns an integer > 32 on success
            if ret > 32:
                return True, "Requested administrator elevation. Equalizer APO devices updated."
            return False, "Administrator elevation was cancelled by user."
    except Exception as exc:
        return False, f"Failed to execute device installer: {exc}"
    finally:
        # Schedule removal or leave temp
        pass
