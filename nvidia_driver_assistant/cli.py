"""Main entry point and argument parsing for nvidia-driver-assistant."""

# SPDX-FileCopyrightText: Copyright (c) 2024 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-FileCopyrightText: Gábor Gyöngyösi <megvadulthangya@gmail.com>
# SPDX-License-Identifier: MIT

import os
import sys
import json
import logging
import argparse

from .config import (
    DISTRO_REGISTRY,
    MANJARO_MIN_OFFICIAL_LEGACY_BRANCH,
    ARCH_MIN_REPO_LEGACY_BRANCH,
    ARCH_AUR_ONLY_BRANCHES,
    min_supported_legacy_branch,
    default,
    open_supported,
)
from .system import get_distro, override_distro
from .device import _safe_branch_int
from .database import simulated_gpus
from .recommendation import (
    recommend_driver,
    merge_unsupported_into_legacy,
    manjaro_get_legacy_branch,
)
from .output import (
    print_fallback_instructions,
    print_nouveau_fallback_instructions,
    install_driver,
    print_instructions,
)
from .mhwd_ids import (
    DEFAULT_IDS_DIR,
    check_ids,
    generate_ids,
    get_available_mhwd_branches,
    select_mhwd_branch,
)
from .ids_report import write_check_report


# JSON paths.
default_directory = os.path.dirname(
    os.path.dirname(os.path.realpath(__file__))
)
default_json_path = os.path.join(
    default_directory,
    "supported-gpus",
    "supported-gpus.json",
)
install_json_path = (
    "/usr/share/nvidia-driver-assistant/"
    "supported-gpus/supported-gpus.json"
)


def _print_nouveau_hint(devices, distro_info, dest=None):
    """Print a Nouveau hint for GPUs below the distro's configured threshold."""
    if dest is None:
        dest = sys.stderr

    nouveau_below = (
        distro_info.get("nouveau_hint_below")
        if distro_info
        else None
    )

    if not nouveau_below:
        return

    nouveau_devs = [
        dev
        for dev in devices
        if dev.legacy_int >= 0 and dev.legacy_int < nouveau_below
    ]

    if nouveau_devs:
        print(
            "\nNote: The open-source Nouveau driver may provide basic "
            "display support for these older devices. Nouveau is usually "
            "included with your distribution's default installation.",
            file=dest,
        )


def _print_unsupported_error(unsupported_devices, distro_info):
    """Print an error for legacy devices requiring an unsupported driver."""
    print(
        "\nError: The following GPU(s) require a legacy driver "
        "that is no longer supported:",
        file=sys.stderr,
    )

    for dev in unsupported_devices:
        print(
            "  %s (%s) - requires legacy branch %s"
            % (dev.name, dev.id, dev.original_legacy_branch),
            file=sys.stderr,
        )

    print(
        "\nThese GPUs are not supported by current NVIDIA drivers. "
        "Please consider upgrading your hardware.",
        file=sys.stderr,
    )

    _print_nouveau_hint(
        unsupported_devices,
        distro_info,
        dest=sys.stderr,
    )


def _resolve_mhwd_config(legacy_branch, branch_locked):
    """Map a selected driver branch to a Manjaro MHWD config name."""
    branch = branch_locked or legacy_branch

    if branch:
        branch_str = str(branch).split(".")[0]

        if branch_str and branch_str != "latest":
            return "video-nvidia-%sxx" % branch_str

    return "video-nvidia"


def _resolve_mhwd_branch(device_id):
    """Return the highest-priority compatible branch available to MHWD.

    The hardware compatibility and local package availability checks are
    handled by select_mhwd_branch(). The result is "current" for the
    primary Production Branch or a numeric legacy branch.
    """
    return select_mhwd_branch(device_id)


def _format_id_list(device_ids, limit=20):
    """Format a short preview of a list of PCI Device IDs."""
    values = list(device_ids)

    if not values:
        return "(none)"

    preview = ", ".join(values[:limit])

    if len(values) > limit:
        preview += ", ... (+%d more)" % (len(values) - limit)

    return preview


def _print_ids_check_report(reports):
    """Print the read-only MHWD NVIDIA IDs audit."""
    print("MHWD NVIDIA .ids audit")
    print("======================")

    errors_found = False
    review_found = False

    for report in reports:
        branch = report["branch"]
        filename = report["filename"]

        print("")
        print("%s (%s)" % (filename, branch))

        if "error" in report:
            errors_found = True
            print("  [ERROR] %s" % report["error"])
            continue

        if report["matches"]:
            print(
                "  [MATCH] %d IDs; all entries match the NVIDIA document."
                % report["listed_count"]
            )
            continue

        review_found = True

        print("  [REVIEW] The file differs from the NVIDIA document.")
        print(
            "  IDs in .ids:       %d"
            % report["listed_count"]
        )
        print(
            "  IDs in document:   %d"
            % report["documented_count"]
        )

        if report["missing_ids"]:
            print(
                "  Documented but missing from .ids (%d): %s"
                % (
                    len(report["missing_ids"]),
                    _format_id_list(report["missing_ids"]),
                )
            )

        if report["undocumented_ids"]:
            print(
                "  Not found in NVIDIA document (%d): %s"
                % (
                    len(report["undocumented_ids"]),
                    _format_id_list(report["undocumented_ids"]),
                )
            )

        if report["duplicate_ids"]:
            print(
                "  Duplicate IDs (%d): %s"
                % (
                    len(report["duplicate_ids"]),
                    _format_id_list(report["duplicate_ids"]),
                )
            )

        if report["invalid_tokens"]:
            print(
                "  Unrecognized entries (%d): %s"
                % (
                    len(report["invalid_tokens"]),
                    _format_id_list(report["invalid_tokens"]),
                )
            )

    print("")
    print("The audit did not modify any .ids file.")

    if review_found:
        print(
            "Review items are informational. An ID missing from "
            "NVIDIA's document is not automatically considered invalid."
        )

    if errors_found:
        print("One or more files could not be checked.")
        return 1

    if not review_found:
        print("All checked files match their corresponding NVIDIA lists.")

    return 0


def main():
    # Detect the MISO live environment before processing command-line options.
    # An available MISO MHWD package directory returns a set, even when empty.
    # Outside the live environment, get_available_mhwd_branches() returns None.
    miso_live_environment = (
        get_available_mhwd_branches() is not None
    )

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--install",
        action="store_true",
        help="Install the recommended driver",
        default=False,
    )
    parser.add_argument(
        "--branch",
        nargs="?",
        type=str,
        help="Specify a NVIDIA Driver branch",
    )
    parser.add_argument(
        "--supported-gpus",
        nargs="?",
        type=str,
        help="Use a different supported-gpus.json file",
    )
    parser.add_argument(
        "--sys-path",
        nargs="?",
        type=str,
        help="Use a different /sys path. Useful for testing",
    )
    parser.add_argument(
        "--os-release-path",
        nargs="?",
        type=str,
        help="Use a different path for the os-release file. Useful for testing",
    )
    parser.add_argument(
        "--distro",
        nargs="?",
        type=str,
        help=(
            'Specify a Linux distro using the "DISTRO:VERSION" '
            "or \"DISTRO\" pattern. Useful for testing"
        ),
    )
    parser.add_argument(
        "--module-flavor",
        nargs="?",
        type=str,
        help=(
            'Specify a kernel module flavor; "open" and "closed" '
            "are accepted values"
        ),
    )

    multi_gpu_scenarios = [
        key
        for key, value in simulated_gpus.items()
        if isinstance(value, list)
    ]
    single_gpu_choices = [
        key
        for key, value in simulated_gpus.items()
        if isinstance(value, dict)
    ]

    sim_group = parser.add_mutually_exclusive_group()

    sim_group.add_argument(
        "--simulate-gpu",
        choices=single_gpu_choices,
        nargs="?",
        type=str,
        help="Specify a simulated GPU; useful for testing",
    )
    sim_group.add_argument(
        "--simulate-mixed",
        action="store_true",
        default=False,
        help=(
            "Simulate a mixed-GPU system "
            "(GTX 750 Ti + RTX 5070); useful for testing"
        ),
    )
    sim_group.add_argument(
        "--simulate-badmix",
        action="store_true",
        default=False,
        help=(
            "Simulate a mixed-GPU system "
            "(740A + RTX 5070); useful for testing"
        ),
    )

    parser.add_argument(
        "--mhwd",
        action="store_true",
        help='Signal MHWD to use "open" or "closed" driver',
        default=False,
    )
    parser.add_argument(
        "--mhwd-config",
        action="store_true",
        help="Print the MHWD config name",
        default=False,
    )
    parser.add_argument(
        "--mhwd-branch",
        action="store_true",
        help=(
            "Print the highest-priority compatible NVIDIA branch "
            "available in the local MHWD package store"
        ),
        default=False,
    )
    parser.add_argument(
        "--mhwd-device-id",
        nargs="?",
        type=str,
        help="NVIDIA PCI device ID used by --mhwd-branch",
    )

    ids_group = parser.add_mutually_exclusive_group()

    ids_group.add_argument(
        "--generate-ids",
        metavar="BRANCH",
        choices=("latest", "6xx", "580", "470", "390", "340"),
        help=(
            "Write one MHWD NVIDIA .ids list to stdout for the selected "
            "driver branch: latest (or 6xx), 580, 470, 390 or 340"
        ),
    )
    ids_group.add_argument(
        "--check-ids",
        action="store_true",
        help="Audit existing NVIDIA .ids files without modifying them",
        default=False,
    )

    # These are independent modifiers for --generate-ids. Both may be
    # supplied in one invocation; additions are applied before removals.
    parser.add_argument(
        "--add-ids",
        nargs="+",
        metavar="DEVICE_ID",
        help=(
            "Add space-separated or comma-separated PCI Device IDs to the "
            "generated .ids list (requires --generate-ids)"
        ),
    )
    parser.add_argument(
        "--remove-ids",
        nargs="+",
        metavar="DEVICE_ID",
        help=(
            "Remove space-separated or comma-separated PCI Device IDs from "
            "the generated .ids list (requires --generate-ids)"
        ),
    )

    parser.add_argument(
        "--ids-dir",
        metavar="DIR",
        help=(
            "MHWD PCI IDs directory used by --check-ids only "
            "(default: %s)" % DEFAULT_IDS_DIR
        ),
    )
    parser.add_argument(
        "--report",
        metavar="HTML",
        help=(
            "Write an enriched HTML report and an adjacent JSON report "
            "(requires --check-ids)"
        ),
    )

    parser.add_argument(
        "--json",
        action="store_true",
        help="Output the decision as JSON",
        default=False,
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="[OPTIONAL] Verbose output",
        default=False,
    )

    args = parser.parse_args()

    if args.report is not None and not args.check_ids:
        parser.error("--report can only be used with --check-ids.")

    # Manual ID adjustments are available only while generating a list.
    if (
        (args.add_ids is not None or args.remove_ids is not None)
        and args.generate_ids is None
    ):
        parser.error(
            "--add-ids and --remove-ids can only be used with --generate-ids."
        )

    # ID generation and checking are standalone operations.
    # Generation writes only to stdout; the caller decides where the
    # resulting package file is staged.
    ids_mode = (
        args.generate_ids is not None
        or args.check_ids
    )

    if args.ids_dir and not args.check_ids:
        parser.error(
            "--ids-dir can only be used with --check-ids. "
            "--generate-ids writes its content to stdout."
        )

    if ids_mode:
        incompatible_options = (
            args.install,
            args.branch is not None,
            args.supported_gpus is not None,
            args.sys_path is not None,
            args.os_release_path is not None,
            args.distro is not None,
            args.module_flavor is not None,
            args.simulate_gpu is not None,
            args.simulate_mixed,
            args.simulate_badmix,
            args.mhwd,
            args.mhwd_config,
            args.mhwd_branch,
            args.mhwd_device_id is not None,
            args.json,
        )

        if any(incompatible_options):
            parser.error(
                "--generate-ids and --check-ids are standalone operations "
                "and cannot be combined with driver detection or "
                "installation options"
            )

        try:
            if args.generate_ids is not None:
                # Preserve the original call when no manual overrides
                # are supplied. Existing callers and tests rely on it.
                if args.add_ids is None and args.remove_ids is None:
                    generated = generate_ids(args.generate_ids)
                else:
                    generated = generate_ids(
                        args.generate_ids,
                        add_ids=args.add_ids,
                        remove_ids=args.remove_ids,
                    )

                sys.stdout.write(generated)
                return 0

            reports = check_ids(ids_dir=args.ids_dir)

        except (OSError, ValueError) as exc:
            print("Error: %s" % exc, file=sys.stderr)
            sys.exit(1)

        exit_code = _print_ids_check_report(reports)

        # Write the enriched file reports after the normal console audit.
        # This also runs when the audit contains review items or file errors,
        # provided check_ids() returned its per-file results.
        if args.report is not None:
            try:
                html_path, json_path = write_check_report(
                    reports,
                    ids_dir=args.ids_dir,
                    html_path=args.report,
                )
            except (OSError, ValueError) as exc:
                print(
                    "Error writing the NVIDIA ID audit report: %s" % exc,
                    file=sys.stderr,
                )
                sys.exit(1)

            print("")
            print("HTML report: %s" % html_path)
            print("JSON report: %s" % json_path)

        if exit_code:
            sys.exit(exit_code)

        return 0

    # MHWD asks for the branch of the specific PCI device currently
    # being processed. This mode deliberately bypasses global multi-GPU
    # recommendation logic.
    if args.mhwd_branch:
        if not args.mhwd_device_id:
            parser.error(
                "--mhwd-branch requires --mhwd-device-id"
            )

        supported_branch = _resolve_mhwd_branch(
            args.mhwd_device_id
        )

        if supported_branch is None:
            exit(1)

        print(supported_branch)
        exit(0)

    if args.mhwd_device_id:
        parser.error(
            "--mhwd-device-id can only be used with --mhwd-branch"
        )

    needs_install = args.install
    branch_locked = args.branch
    supported_gpus = args.supported_gpus
    sys_path = args.sys_path
    os_release_path = args.os_release_path
    distro_override = args.distro
    module_override = args.module_flavor
    mhwd = args.mhwd
    mhwd_config = args.mhwd_config
    simulate_gpu = args.simulate_gpu
    simulate_mixed = args.simulate_mixed
    simulate_badmix = args.simulate_badmix
    json_output = args.json
    system_info = None

    # stdout must contain only the final result in --mhwd and
    # --mhwd-config modes.
    clean_stdout_modes = mhwd or mhwd_config
    info_stream = sys.stderr if clean_stdout_modes else sys.stdout

    if not supported_gpus:
        if os.path.isfile(install_json_path):
            supported_gpus = install_json_path
        elif os.path.isfile(default_json_path):
            supported_gpus = default_json_path

    if branch_locked:
        try:
            int_branch = int(branch_locked)
        except ValueError:
            print(
                "Error: %s is not an integer value" % branch_locked,
                file=sys.stderr,
            )
            exit(1)
        else:
            if int_branch < 560:
                print(
                    "Error: only releases >= 560 are allowed",
                    file=sys.stderr,
                )
                exit(1)

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    simulate_multi = None

    if simulate_mixed:
        simulate_multi = "mixed"
    elif simulate_badmix:
        simulate_multi = "badmix"

    suppress_warnings = mhwd or mhwd_config or json_output

    driver, legacy_branch, unsupported_devices, devices = recommend_driver(
        sys_path=sys_path,
        supported_gpus=supported_gpus,
        simulate_gpu=simulate_gpu,
        simulate_multi=simulate_multi,
        suppress_warnings=suppress_warnings,
    )

    if not driver:
        print(
            "Error: Failed to find a suitable driver",
            file=sys.stderr,
        )
        exit(1)

    # Determine distribution.
    if distro_override:
        system_info = override_distro(distro_override.lower())
    else:
        system_info = get_distro(os_release_path)

    if not system_info:
        exit(1)

    print(
        "Detected system:\n  %s %s\n"
        % (
            system_info.display_name(),
            system_info.version_id,
        ),
        file=info_stream,
    )

    skip_legacy_fallback = False

    # If the selected latest driver cannot support all detected GPUs,
    # prioritise the GPU(s) that require the newer driver.
    if unsupported_devices and devices:
        has_open_capable = any(
            dev.driver_hint in (default, open_supported)
            for dev in devices.values()
        )

        if has_open_capable:
            legacy_names = [
                "%s (PCI ID: %s, legacy branch: %s)"
                % (
                    dev.name,
                    dev.id,
                    dev.original_legacy_branch,
                )
                for dev in unsupported_devices
            ]

            if not suppress_warnings:
                print(
                    "\nNote: There is no common NVIDIA driver branch "
                    "for all detected GPUs."
                )
                print(
                    "The following legacy GPU(s) are incompatible "
                    "with the driver required by the newer GPU(s):"
                )

                for name in legacy_names:
                    print("  %s" % name)

                print(
                    "\nPrioritising the newer GPU(s). The legacy GPU(s) "
                    "listed above will NOT function with the selected driver.\n"
                )

            logging.debug(
                "Mixed-GPU priority: discarding incompatible legacy "
                "devices in favour of newer GPU(s). Legacy devices: %s",
                ", ".join(legacy_names),
            )

            unsupported_devices = []
            legacy_branch = None
            driver = "open"
            skip_legacy_fallback = True

    # Distribution-specific legacy handling.
    distro_info = DISTRO_REGISTRY.get(system_info.id)

    if distro_info and unsupported_devices:
        min_branch = distro_info.get("min_official_branch")
        fallback = distro_info.get("fallback_method", "error")

        if min_branch is not None:
            repo_devices = [
                dev
                for dev in unsupported_devices
                if dev.legacy_int >= 0
                and dev.legacy_int >= min_branch
            ]
            fallback_devices = [
                dev
                for dev in unsupported_devices
                if dev.legacy_int < 0
                or dev.legacy_int < min_branch
            ]
        else:
            repo_devices = []
            fallback_devices = list(unsupported_devices)

        if repo_devices and not fallback_devices:
            repo_note = distro_info.get("repo_available_note")

            if repo_note:
                print("\n%s" % repo_note, file=sys.stderr)

            legacy_branch = merge_unsupported_into_legacy(
                repo_devices,
                legacy_branch,
            )
            unsupported_devices = []

        elif repo_devices and fallback_devices:
            repo_note = distro_info.get("repo_available_note")

            if repo_note:
                print("\n%s" % repo_note, file=sys.stderr)

            legacy_branch = merge_unsupported_into_legacy(
                repo_devices,
                legacy_branch,
            )
            unsupported_devices = fallback_devices

        else:
            unsupported_devices = fallback_devices

        if unsupported_devices and fallback == "nouveau":
            if mhwd_config:
                # MHWD cannot install a branch handled by the Nouveau fallback.
                exit(1)

            print_nouveau_fallback_instructions(
                unsupported_devices,
                live_environment=miso_live_environment,
            )
            exit(0)

        elif unsupported_devices and fallback == "aur":
            if mhwd_config:
                # MHWD cannot install AUR-only branches.
                exit(1)

            device_header = distro_info.get(
                "fallback_device_header",
                "Legacy GPU(s) detected:",
            )
            print(
                "\n%s" % device_header.format(min_branch=min_branch),
                file=sys.stderr,
            )

            for dev in unsupported_devices:
                print(
                    "  %s (PCI ID: %s) requires the legacy driver branch %s"
                    % (
                        dev.name,
                        dev.id,
                        dev.original_legacy_branch,
                    ),
                    file=sys.stderr,
                )

            branches = sorted({
                dev.legacy_int
                for dev in unsupported_devices
                if dev.legacy_int >= 0
            })

            print_fallback_instructions(
                system_info.id,
                branches,
            )
            _print_nouveau_hint(
                unsupported_devices,
                distro_info,
            )
            exit(0)

        elif unsupported_devices and fallback == "error":
            _print_unsupported_error(
                unsupported_devices,
                distro_info,
            )
            exit(1)

    if unsupported_devices:
        _print_unsupported_error(
            unsupported_devices,
            distro_info,
        )
        exit(1)

    # Use detected legacy branch if no branch was specified.
    if legacy_branch and not branch_locked:
        print(
            "Legacy GPU detected. Using driver branch %s.\n"
            % legacy_branch,
            file=info_stream,
        )
        branch_locked = legacy_branch

    # Final safety net: branches <=580 must not use open kernel modules.
    if driver == "open" and branch_locked:
        effective_branch = _safe_branch_int(str(branch_locked))

        if 0 <= effective_branch <= 580:
            logging.debug(
                "Legacy branch %s does not support open kernel modules; "
                "switching recommendation from open to closed.",
                branch_locked,
            )
            driver = "closed"

    # Fallback-only branches (supported but not in official repositories).
    if not distro_info:
        distro_info = DISTRO_REGISTRY.get(system_info.id)

    if distro_info and branch_locked:
        branch_number = _safe_branch_int(str(branch_locked))
        fallback_branches = distro_info.get(
            "fallback_branches",
            (),
        )

        if (
            branch_number >= 0
            and branch_number in fallback_branches
        ):
            if mhwd_config:
                exit(1)

            fallback = distro_info.get(
                "fallback_method",
                "error",
            )

            if fallback == "aur":
                print(
                    "\n%s official repositories no longer include "
                    "branch %s.xx."
                    % (
                        system_info.id.capitalize(),
                        branch_number,
                    )
                )

                pkg_tpl = distro_info.get(
                    "fallback_package_template",
                    "nvidia-{branch}xx-dkms",
                )
                utils_tpl = distro_info.get(
                    "fallback_utils_template",
                    "nvidia-{branch}xx-utils",
                )

                print("You can find it in the AUR (Arch User Repository) as:")
                print(
                    "  - %s"
                    % pkg_tpl.format(branch=branch_number)
                )
                print(
                    "  - %s"
                    % utils_tpl.format(branch=branch_number)
                )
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
                    "\n%s official repositories no longer include "
                    "branch %s.xx."
                    % (
                        system_info.id.capitalize(),
                        branch_number,
                    )
                )
                print(
                    "\nYou may need to install this driver branch manually."
                )

            nouveau_below = distro_info.get("nouveau_hint_below")

            if nouveau_below and branch_number < nouveau_below:
                print(
                    "\nNote: The open-source Nouveau driver may provide "
                    "basic display support for GPUs on this legacy branch. "
                    "Nouveau is usually included with your distribution's "
                    "default installation."
                )

            exit(0)

    logging.debug("Recommended driver: %s", driver)

    if mhwd_config:
        config_name = _resolve_mhwd_config(
            legacy_branch,
            branch_locked,
        )
        print(config_name)
        exit(0)

    if mhwd:
        print(driver)
        exit(0)

    if json_output:
        device_list = []

        for dev in devices.values() if devices else []:
            device_info = {
                "pci_id": dev.id,
                "name": dev.name,
                "is_legacy": bool(dev.original_legacy_branch),
                "subsystem_vendor": dev.subvendorid,
                "subsystem_device": dev.subdevid,
                "legacy": (
                    dev.original_legacy_branch
                    if dev.original_legacy_branch
                    else None
                ),
                "nvidia_supported_branch": dev.nvidia_supported_branch,
                "supports_latest_6xx": dev.supports_latest_6xx,
                "supports_580": dev.supports_580,
            }
            device_list.append(device_info)

        result = {
            "driver": "nvidia",
            "module_flavor": driver,
            "branch": branch_locked,
            "legacy_closed_kernel_enforced": True,
            "min_supported_legacy_branch": min_supported_legacy_branch,
            "manjaro_min_official_legacy_branch": (
                MANJARO_MIN_OFFICIAL_LEGACY_BRANCH
            ),
            "arch_min_repo_legacy_branch": ARCH_MIN_REPO_LEGACY_BRANCH,
            "arch_aur_only_branches": list(ARCH_AUR_ONLY_BRANCHES),
            "devices": device_list,
        }

        print(json.dumps(result, indent=2))
        exit(0)

    if module_override:
        driver = module_override.lower()

        if driver not in ("open", "closed"):
            print(
                'Error: invalid module flavor. Accepted values are "open" and "closed".',
                file=sys.stderr,
            )
            exit(1)

    logging.debug("OS detected: %s", system_info.id)

    if (
        not branch_locked
        and not skip_legacy_fallback
        and system_info.id == "manjaro"
        and devices
    ):
        manjaro_branch = manjaro_get_legacy_branch(devices)

        if manjaro_branch:
            branch_locked = manjaro_branch

    if needs_install:
        success = install_driver(
            driver,
            system_info.id,
            system_info.version_id,
            branch_locked,
        )

        if not success:
            sys.exit(1)

    else:
        exit(
            0
            if print_instructions(
                driver,
                system_info.id,
                system_info.version_id,
                branch_locked,
            )
            else 1
        )
