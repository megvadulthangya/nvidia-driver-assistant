"""Output formatting, instruction display, and driver installation."""

# SPDX-FileCopyrightText: Copyright (c) 2024 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-FileCopyrightText: Gábor Gyöngyösi <megvadulthangya@gmail.com>
# SPDX-License-Identifier: MIT

import os
import sys

from .config import (
    DISTRO_REGISTRY,
    default,
    open_supported,
    instructions,
    branch_instructions,
)


def print_pretty_gpu_summary(devices):
    """Print a formatted summary of detected NVIDIA GPUs."""
    if not devices:
        print("No NVIDIA GPUs detected")
        return

    print("Detected GPUs:")
    print("-" * 70)

    for dev_id, dev in devices.items():
        legacy_info = (
            " (legacy: %s)" % dev.legacy_branch
            if dev.legacy_branch
            else ""
        )
        nvidia_info = (
            " [NVIDIA supportedchips: %s]" % dev.nvidia_supported_branch
            if dev.nvidia_supported_branch
            else ""
        )

        subsystem_info = ""
        if dev.subvendorid and dev.subdevid:
            subsystem_info = " [Subsystem: %s:%s]" % (
                dev.subvendorid,
                dev.subdevid,
            )

        print(
            "  %s%s%s"
            % (dev.name, nvidia_info, subsystem_info)
        )
        print("    PCI ID: %s%s" % (dev_id, legacy_info))

        if dev.driver_hint:
            driver_type = (
                "open"
                if dev.driver_hint in [default, open_supported]
                else "proprietary"
            )
            print("    → Recommended driver type: %s" % driver_type)

        print()

    print("-" * 70)
    print()


def show_multiple_match_warning(device_id, selected_name, all_names):
    """Show a warning when multiple GPU models match the same device ID."""
    print("\n" + "=" * 70, file=sys.stderr)
    print(
        "NOTICE: Multiple GPU models found in database for device ID:",
        file=sys.stderr,
    )
    print("  Device ID: %s" % device_id, file=sys.stderr)
    print("  Selected model: %s" % selected_name, file=sys.stderr)
    print("  Other possible models in database:", file=sys.stderr)

    for name in all_names:
        if name != selected_name:
            print("    - %s" % name, file=sys.stderr)

    print(
        "\n  Note: The driver selection is the same for all these models,",
        file=sys.stderr,
    )
    print(
        "  so this does not affect functionality or compatibility.",
        file=sys.stderr,
    )
    print(
        "  We automatically selected the most appropriate model based on",
        file=sys.stderr,
    )
    print(
        "  the available subsystem and database information.",
        file=sys.stderr,
    )
    print("=" * 70 + "\n", file=sys.stderr)


def print_fallback_instructions(distro_id, branches):
    """Print fallback installation instructions using DISTRO_REGISTRY data."""
    distro = DISTRO_REGISTRY.get(distro_id, {})
    fallback = distro.get("fallback_method", "error")
    msg = distro.get("fallback_message")
    pkg_tpl = distro.get(
        "fallback_package_template",
        "nvidia-{branch}xx-dkms",
    )

    if msg:
        print("\n%s" % msg)

    utils_tpl = distro.get(
        "fallback_utils_template",
        "nvidia-{branch}xx-utils",
    )

    if fallback == "aur":
        print("You can find them in the AUR (Arch User Repository) as:")

        for branch in branches:
            print("  - %s" % pkg_tpl.format(branch=branch))
            print("  - %s" % utils_tpl.format(branch=branch))

        print(
            "\nPlease use your preferred AUR helper "
            "(e.g., yay, paru) to install them."
        )
        print(
            "Note for Pamac users: Enable AUR support in "
            "'Preferences' > 'Third Party' > 'Enable AUR support'."
        )

    else:
        print(
            "The following legacy driver branches are not available "
            "in the official repositories:"
        )

        for branch in branches:
            print("  - branch %s" % branch)

        print("\nYou may need to install these driver branches manually.")


def print_nouveau_fallback_instructions(
    devices,
    live_environment=False,
):
    """Print Manjaro's Nouveau guidance for unsupported NVIDIA drivers."""
    for dev in devices:
        branch = dev.original_legacy_branch or "unknown"

        print(
            "\n%s (PCI ID: %s) requires the proprietary NVIDIA %s driver, "
            "which is no longer supported by Manjaro."
            % (
                dev.name,
                dev.id,
                branch,
            )
        )

    print("\nYou can use the open-source Nouveau driver instead:")

    if live_environment:
        print(
            '  Live USB: Reboot and select "Boot with open source drivers" '
            "from the boot menu."
        )
    else:
        print(
            "  Installed system: Install the open-source graphics driver "
            "using MHWD:"
        )
        print("    sudo mhwd -i pci video-linux")

    print(
        "\nPlease note that Nouveau may offer limited performance or "
        "feature support for your GPU."
    )


# Backward compatibility alias.
print_aur_instructions = print_fallback_instructions


def process_results(driver, distro_id, version_id, branch_id=None, install=False):
    """Process and display or execute installation instructions."""
    if branch_id:
        candidates = branch_instructions.get(
            "%s-%s" % (distro_id, driver)
        )
    else:
        candidates = instructions.get(
            "%s-%s" % (distro_id, driver)
        )

    if not candidates:
        print(
            "Error: could not find the instructions for %s-%s"
            % (distro_id, driver),
            file=sys.stderr,
        )
        return False

    distro_info = DISTRO_REGISTRY.get(distro_id)

    if distro_info and distro_info.get("kernel_substitution"):
        from .recommendation import manjaro_get_kernel_package

        kernel_package = manjaro_get_kernel_package()

        if kernel_package:
            candidates = [
                line.replace("KERNEL", kernel_package)
                for line in candidates
            ]

    if branch_id:
        suffix = (
            distro_info.get("branch_suffix", "")
            if distro_info
            else ""
        )
        effective_branch = str(branch_id) + suffix
        candidates = [
            line.replace("BRANCH", effective_branch)
            for line in candidates
        ]

    if install:
        print(
            "Installing the following package%s for the %s kernel module flavour:"
            % (
                "s" if len(candidates) > 1 else "",
                "legacy" if driver == "closed" else "open",
            )
        )

        status = 0

        for line in candidates:
            print("  %s\n" % line)
            status = os.system(line)

            if status != 0:
                print(
                    "\nError: failed to execute the following command:\n  %s"
                    % line,
                    file=sys.stderr,
                )
                break

        return status == 0

    print(
        "Please copy and paste the following command%s to install the %s kernel module flavour:"
        % (
            "s" if len(candidates) > 1 else "",
            "legacy" if driver == "closed" else "open",
        )
    )

    for line in candidates:
        print("  %s" % line)

    return True


def install_driver(driver, distro_id, version_id, branch_id=None):
    """Install the driver and show the NVIDIA EULA notice."""
    print(
        "Using the NVIDIA driver implies acceptance of the NVIDIA Software\n"
        'License Agreement, contained in the "LICENSE" file in the\n'
        '"/usr/share/nvidia-driver-assistant/driver_eula" directory\n'
    )

    return process_results(
        driver,
        distro_id,
        version_id,
        branch_id=branch_id,
        install=True,
    )


def print_instructions(driver, distro_id, version_id, branch_id=None):
    """Print installation instructions without executing them."""
    return process_results(
        driver,
        distro_id,
        version_id,
        branch_id=branch_id,
        install=False,
    )
