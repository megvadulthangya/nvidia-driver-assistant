"""Discover NVIDIA driver branches from the local MHWD PCI database."""

# SPDX-FileCopyrightText: Gábor Gyöngyösi <megvadulthangya@gmail.com>
# SPDX-License-Identifier: MIT

import logging
import os
import re

from . import supported_chips


DEFAULT_MHWD_PROFILE_DIR = (
    "/var/lib/mhwd/db/pci/graphic_drivers"
)
DEFAULT_MISO_MHWD_PROFILE_DIR = (
    "/run/miso/sfs/mhwdfs/var/lib/mhwd/db/pci/graphic_drivers"
)
DEFAULT_MHWD_IDS_DIR = "/var/lib/mhwd/ids/pci"
DEFAULT_MISO_MHWD_IDS_DIR = (
    "/run/miso/sfs/mhwdfs/var/lib/mhwd/ids/pci"
)

MHWDCONFIG_FILENAME = "MHWDCONFIG"
MHWD_BRANCH_UNSUPPORTED = "unsupported"

_ID_TOKEN_RE = re.compile(
    r"^(?:0x)?([0-9a-f]{4})$",
    re.IGNORECASE,
)

_ASSIGNMENT_RE = re.compile(
    r'''^\s*(?P<key>[A-Z_]+)\s*=\s*(?:"(?P<double>[^"]*)"|'(?P<single>[^']*)'|(?P<bare>[^#\s]+))\s*(?:#.*)?$'''
)

_NVIDIA_PROFILE_RE = re.compile(
    r"(?:^|[-_])nvidia(?:-(?P<branch>[0-9]+)xx)?(?=$|[-_])",
    re.IGNORECASE,
)


def _normalize_device_id(value):
    """Normalize one four-digit PCI device ID, or return None."""
    match = _ID_TOKEN_RE.fullmatch(str(value).strip())
    if not match:
        return None
    return match.group(1).lower()


def _extract_profile_branch(profile_name):
    """Extract a numeric NVIDIA branch or 'current' from an MHWD name."""
    match = _NVIDIA_PROFILE_RE.search(str(profile_name or ""))
    if match is None:
        return None

    branch = match.group("branch")
    return branch if branch else "current"


def _parse_assignments(content):
    """Yield simple static shell assignments without executing the file."""
    for line in content.splitlines():
        match = _ASSIGNMENT_RE.match(line)
        if match is None:
            continue

        value = (
            match.group("double")
            if match.group("double") is not None
            else match.group("single")
            if match.group("single") is not None
            else match.group("bare")
        )
        yield match.group("key"), value


def _resolve_profile_directory(profile_dir=None):
    """Resolve the installed or MISO MHWD graphics-profile directory."""
    if profile_dir is not None:
        path = os.path.abspath(os.path.expanduser(profile_dir))
        return path if os.path.isdir(path) else None

    # Prefer the read-only SquashFS database in a MISO live session.
    # On an installed system this path is absent, so the normal /var/lib
    # database is selected.
    for candidate in (
        DEFAULT_MISO_MHWD_PROFILE_DIR,
        DEFAULT_MHWD_PROFILE_DIR,
    ):
        if os.path.isdir(candidate):
            return os.path.abspath(candidate)

    return None


def _resolve_ids_directories(profile_dir, ids_dir=None):
    """Return safe search roots for MHWD .ids files."""
    if ids_dir is not None:
        return [os.path.abspath(os.path.expanduser(ids_dir))]

    profile_dir = os.path.abspath(profile_dir)
    miso_root = "/run/miso/sfs/mhwdfs"

    try:
        is_miso_profile = (
            os.path.commonpath((profile_dir, miso_root)) == miso_root
        )
    except ValueError:
        is_miso_profile = False

    if is_miso_profile:
        return [
            DEFAULT_MISO_MHWD_IDS_DIR,
            DEFAULT_MHWD_IDS_DIR,
        ]

    return [
        DEFAULT_MHWD_IDS_DIR,
        DEFAULT_MISO_MHWD_IDS_DIR,
    ]


def _read_ids_file(path):
    """Read normalized PCI IDs from one MHWD .ids file."""
    device_ids = set()

    try:
        with open(path, "r", encoding="utf-8", errors="replace") as stream:
            for line in stream:
                data = line.split("#", 1)[0]
                for token in data.split():
                    device_id = _normalize_device_id(token)
                    if device_id is not None:
                        device_ids.add(device_id)
    except OSError as exc:
        logging.debug(
            "mhwd_profiles: cannot read ID list %s: %s",
            path,
            exc,
        )

    return device_ids


def _read_nvidia_ids_reference(token, ids_directories):
    """Read an NVIDIA .ids reference using only the configured IDs roots."""
    reference = str(token).strip().lstrip(">")
    basename = os.path.basename(reference)

    if not (
        basename.lower().startswith("nvidia")
        and basename.lower().endswith(".ids")
    ):
        return set()

    for directory in ids_directories:
        path = os.path.join(directory, basename)
        if os.path.isfile(path):
            return _read_ids_file(path)

    logging.debug(
        "mhwd_profiles: NVIDIA ID list %s referenced by MHWDCONFIG was not found",
        basename,
    )
    return set()


def _collect_group_ids(values, ids_directories):
    """Resolve DEVICEIDS values from one NVIDIA vendor block."""
    device_ids = set()
    all_devices = False

    for value in values:
        for token in str(value).split():
            if token == "*":
                all_devices = True
                continue

            if token.startswith(">") or token.lower().endswith(".ids"):
                device_ids.update(
                    _read_nvidia_ids_reference(token, ids_directories)
                )
                continue

            normalized = _normalize_device_id(token)
            if normalized is not None:
                device_ids.add(normalized)

    return device_ids, all_devices


def _collect_group_blacklist(values):
    """Normalize BLACKLISTEDDEVICEIDS values from one NVIDIA vendor block."""
    result = set()

    for value in values:
        for token in str(value).split():
            normalized = _normalize_device_id(token)
            if normalized is not None:
                result.add(normalized)

    return result


def _parse_nvidia_profile(content, profile_path, ids_directories):
    """Parse the static NVIDIA identity and selectors from MHWDCONFIG."""
    profile_name = None
    vendor_groups = []
    current_group = None

    for key, value in _parse_assignments(content):
        if key == "NAME" and profile_name is None:
            profile_name = value.strip()
            continue

        if key == "VENDORIDS":
            current_group = {
                "vendor_ids": {
                    token.lower()
                    for token in value.split()
                },
                "device_values": [],
                "blacklist_values": [],
            }
            vendor_groups.append(current_group)
            continue

        if current_group is None:
            continue

        if key == "DEVICEIDS":
            current_group["device_values"].append(value)
        elif key == "BLACKLISTEDDEVICEIDS":
            current_group["blacklist_values"].append(value)

    branch = _extract_profile_branch(profile_name)
    if branch is None:
        return None

    directory_branch = _extract_profile_branch(
        os.path.basename(profile_path)
    )
    if (
        directory_branch is not None
        and directory_branch != branch
    ):
        logging.warning(
            "mhwd_profiles: ignoring mismatched profile directory '%s' "
            "and MHWDCONFIG NAME '%s'",
            os.path.basename(profile_path),
            profile_name,
        )
        return None

    nvidia_groups = [
        group
        for group in vendor_groups
        if "10de" in group["vendor_ids"]
    ]
    if not nvidia_groups:
        return None

    device_ids = set()
    blacklisted_ids = set()
    all_devices = False

    for group in nvidia_groups:
        group_ids, group_all_devices = _collect_group_ids(
            group["device_values"],
            ids_directories,
        )
        device_ids.update(group_ids)
        all_devices = all_devices or group_all_devices
        blacklisted_ids.update(
            _collect_group_blacklist(group["blacklist_values"])
        )

    return {
        "branch": branch,
        "name": profile_name,
        "path": profile_path,
        "device_ids": device_ids,
        "blacklisted_ids": blacklisted_ids,
        "all_devices": all_devices,
        "is_hybrid": profile_name.startswith("video-hybrid-"),
    }


def discover_mhwd_nvidia_profiles(profile_dir=None, ids_dir=None):
    """Discover actual NVIDIA MHWD profiles and their supported PCI IDs.

    The branch is derived from each profile's MHWDCONFIG NAME field. The
    profile's NVIDIA VENDORIDS block determines which DEVICEIDS selector
    applies. Referenced nvidia*.ids files are read from the MHWD IDs database.

    MHWDCONFIG is shell-style configuration and may contain executable
    expressions. This function deliberately parses only simple assignments;
    it never sources or executes the configuration.

    Returns a mapping of branch identifiers to profile records. The generic
    video-nvidia and hybrid *-nvidia-prime profiles use the 'current' key.
    Returns None when no MHWD profile directory can be accessed.
    """
    resolved_profile_dir = _resolve_profile_directory(profile_dir)
    if resolved_profile_dir is None:
        return None

    ids_directories = _resolve_ids_directories(
        resolved_profile_dir,
        ids_dir,
    )

    try:
        entries = sorted(
            os.scandir(resolved_profile_dir),
            key=lambda entry: entry.name,
        )
    except OSError as exc:
        logging.warning(
            "mhwd_profiles: cannot list profile directory %s: %s",
            resolved_profile_dir,
            exc,
        )
        return None

    profiles = {}

    for entry in entries:
        try:
            if not entry.is_dir(follow_symlinks=True):
                continue
        except OSError:
            continue

        config_path = os.path.join(
            entry.path,
            MHWDCONFIG_FILENAME,
        )
        if not os.path.isfile(config_path):
            continue

        try:
            with open(
                config_path,
                "r",
                encoding="utf-8",
                errors="replace",
            ) as stream:
                content = stream.read()
        except OSError as exc:
            logging.debug(
                "mhwd_profiles: cannot read %s: %s",
                config_path,
                exc,
            )
            continue

        profile = _parse_nvidia_profile(
            content,
            entry.path,
            ids_directories,
        )
        if profile is None:
            continue

        profiles.setdefault(profile["branch"], []).append(profile)

    return profiles


def _profile_supports_device(profile, device_id):
    """Apply the NVIDIA DEVICEIDS and BLACKLISTEDDEVICEIDS selectors."""
    if device_id in profile["blacklisted_ids"]:
        return False

    return (
        profile["all_devices"]
        or device_id in profile["device_ids"]
    )


def _branch_number(branch):
    """Return a numeric priority for an MHWD branch key."""
    if branch == "current":
        primary = supported_chips.SUPPORTED_CHIPS_PRIMARY_BRANCH
        if primary and str(primary).isdigit():
            return int(primary)
        return float("inf")

    try:
        return int(branch)
    except (TypeError, ValueError):
        return -1


def _configured_minimum(min_official_branch):
    """Resolve the Manjaro minimum from the distro configuration by default."""
    if min_official_branch is not None:
        try:
            return int(min_official_branch)
        except (TypeError, ValueError):
            logging.warning(
                "mhwd_profiles: invalid min_official_branch value %r; "
                "not applying a branch threshold",
                min_official_branch,
            )
            return None

    try:
        from .config import DISTRO_REGISTRY

        manjaro_info = DISTRO_REGISTRY.get("manjaro", {})
        value = manjaro_info.get("min_official_branch")
        return int(value) if value is not None else None
    except (ImportError, TypeError, ValueError):
        return None


def select_mhwd_branch_from_profiles(
    device_id,
    profile_dir=None,
    ids_dir=None,
    min_official_branch=None,
):
    """Select the newest compatible branch represented by local MHWD profiles.

    A numeric branch is returned only when a corresponding MHWD NVIDIA
    profile actually matches the PCI ID. 'current' represents the generic
    NVIDIA profile and is ordered using the packaged primary branch number.

    If the only matching MHWD NVIDIA profiles are below the configured
    minimum, return MHWD_BRANCH_UNSUPPORTED. If no matching NVIDIA profile
    exists, return None so MHWD can retain its own normal selection.
    """
    normalized_id = _normalize_device_id(device_id)
    if normalized_id is None:
        return None

    profiles = discover_mhwd_nvidia_profiles(
        profile_dir=profile_dir,
        ids_dir=ids_dir,
    )
    if profiles is None:
        return None

    compatible_branches = {
        branch
        for branch, branch_profiles in profiles.items()
        if any(
            _profile_supports_device(profile, normalized_id)
            for profile in branch_profiles
        )
    }
    if not compatible_branches:
        return None

    minimum = _configured_minimum(min_official_branch)

    if minimum is None:
        return max(
            compatible_branches,
            key=_branch_number,
        )

    eligible_branches = {
        branch
        for branch in compatible_branches
        if _branch_number(branch) >= minimum
    }
    if eligible_branches:
        return max(
            eligible_branches,
            key=_branch_number,
        )

    return MHWD_BRANCH_UNSUPPORTED
