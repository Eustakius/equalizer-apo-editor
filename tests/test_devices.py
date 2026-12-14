"""Unit tests for Equalizer APO device manager and registry logic.

Run with: python -m tests.test_devices
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apoeditor.devices import (
    APO_EFX_CLSID,
    APO_LFX_CLSID,
    AudioDevice,
    format_device_directive,
    generate_powershell_installer_script,
    is_admin,
    list_devices,
)

FAILURES = []


def check(label: str, condition: bool, detail: str = ""):
    if not condition:
        FAILURES.append(label)
    status = "PASS" if condition else "FAIL"
    print(f"{status}  {label}" + (f"   {detail}" if detail else ""))


def main():
    # 1. Test AudioDevice formatting
    dev = AudioDevice(
        guid="{11111111-2222-3333-4444-555555555555}",
        name="Speakers (USB-Audio-1.0)",
        adapter="USB Audio DAC",
        flow="Render",
        state=1,
        apo_installed=True,
    )
    check(
        "AudioDevice display_name includes adapter when different",
        dev.display_name == "Speakers (USB-Audio-1.0) (USB Audio DAC)",
        dev.display_name,
    )
    check("AudioDevice state_str for 1 is Active", dev.state_str == "Active")

    dev_unplugged = AudioDevice(
        guid="{00000000-0000-0000-0000-000000000000}",
        name="Headphones",
        adapter="",
        flow="Render",
        state=8,
        apo_installed=False,
    )
    check("AudioDevice state_str for 8 is Unplugged", dev_unplugged.state_str == "Unplugged")

    # 2. Test format_device_directive
    directive = format_device_directive(dev)
    check(
        "format_device_directive formats name and GUID",
        directive == '"Speakers (USB-Audio-1.0)" {11111111-2222-3333-4444-555555555555}',
        directive,
    )

    # 3. Test list_devices on active Windows system
    if os.name == "nt":
        render_devs = list_devices("Render", include_unplugged=True)
        # CI runners have no audio endpoints, so only a real PC must list some.
        if os.environ.get("CI"):
            check("list_devices handles Render devices", isinstance(render_devs, list))
        else:
            check("list_devices returns a non-empty list of Render devices on Windows", len(render_devs) > 0)
        capture_devs = list_devices("Capture", include_unplugged=True)
        check("list_devices handles Capture devices", isinstance(capture_devs, list))

        # Check USB-Audio-1.0 is present and detected
        usb_matches = [d for d in render_devs if "USB-Audio-1.0" in d.display_name]
        if usb_matches:
            check("USB-Audio-1.0 found in Render devices", True, usb_matches[0].guid)
            check("USB-Audio-1.0 has apo_installed set", usb_matches[0].apo_installed is True)

    # 4. Test generate_powershell_installer_script
    test_install = ["{7979f911-669b-4af6-a341-1568e4017461}"]
    test_uninstall = ["{12345678-1234-1234-1234-123456789012}"]
    script = generate_powershell_installer_script(test_install, test_uninstall, flow="Render")

    check("script contains RegSecurityHelper definition", "RegSecurityHelper" in script)
    check("script contains TakeOwnershipAndGrantAdmin", "TakeOwnershipAndGrantAdmin" in script)
    check("script contains LFX CLSID", APO_LFX_CLSID in script)
    check("script contains EFX CLSID", APO_EFX_CLSID in script)
    check("script contains target install GUID", "{7979f911-669b-4af6-a341-1568e4017461}" in script)
    check("script contains target uninstall GUID", "{12345678-1234-1234-1234-123456789012}" in script)
    check("script restarts Audiosrv", "Restart-Service -Name 'Audiosrv' -Force" in script)

    # 6. Test mode selection in generate_powershell_installer_script
    lfx_script = generate_powershell_installer_script(test_install, [], flow="Render", mode="LFX/GFX")
    check("LFX/GFX script writes PKEY_LFX_STREAM_EFFECT (,1)", "{d04e05a6-594b-4fb6-a80d-01af5eed7d1d},1" in lfx_script)
    check("LFX/GFX script writes PKEY_GFX_ENDPOINT_EFFECT (,2)", "{d04e05a6-594b-4fb6-a80d-01af5eed7d1d},2" in lfx_script)
    check("USB DAC now detects as LFX/GFX mode", usb_matches[0].apo_mode == "LFX/GFX" if usb_matches else True)

    print("\nALL PASS" if not FAILURES else f"\n{len(FAILURES)} FAILED: {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
