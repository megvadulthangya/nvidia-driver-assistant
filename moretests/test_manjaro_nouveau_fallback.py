#!/usr/bin/env python3
# SPDX-FileCopyrightText: Gábor Gyöngyösi <megvadulthangya@gmail.com>
# SPDX-License-Identifier: MIT

"""Tests for the Manjaro Nouveau fallback and MISO package detection."""

import io
import os
import sys
import tempfile
import unittest

from contextlib import redirect_stdout, redirect_stderr
from types import SimpleNamespace
from unittest.mock import patch

from nvidia_driver_assistant import cli
from nvidia_driver_assistant.mhwd_ids import get_available_mhwd_branches


class ManjaroNouveauFallbackTests(unittest.TestCase):

    def _create_package(self, directory, filename):
        """Create an empty package archive placeholder."""
        path = os.path.join(directory, filename)

        with open(path, "wb"):
            pass

        return path

    def _show_cli_output(self, title, output):
        """Display the actual user-facing CLI output in the test log."""
        print("\n" + "=" * 72, file=sys.stderr)
        print(title, file=sys.stderr)
        print("-" * 72, file=sys.stderr)
        print(output.rstrip(), file=sys.stderr)
        print("=" * 72 + "\n", file=sys.stderr, flush=True)

    def test_miso_package_directory_detection(self):
        """An existing MISO package directory is detected as available."""
        with tempfile.TemporaryDirectory() as temp_dir:
            self.assertEqual(
                get_available_mhwd_branches(temp_dir),
                set(),
            )

            missing_dir = os.path.join(temp_dir, "missing")

            self.assertIsNone(
                get_available_mhwd_branches(missing_dir)
            )

    def test_detects_all_nvidia_utils_package_families(self):
        """All five supported NVIDIA utils package families are detected."""
        with tempfile.TemporaryDirectory() as temp_dir:
            packages = (
                "nvidia-utils-620.85.02-1-x86_64.pkg.tar.zst",
                "nvidia-580xx-utils-580.196.11-1-x86_64.pkg.tar.xz",
                "nvidia-470xx-utils-470.256.02-1-x86_64.pkg.tar.gz",
                "nvidia-390xx-utils-390.157-1-x86_64.pkg.tar.zst",
                "nvidia-340xx-utils-340.108-1-x86_64.pkg.tar.xz",
            )

            for filename in packages:
                self._create_package(temp_dir, filename)

            self.assertEqual(
                get_available_mhwd_branches(temp_dir),
                {
                    "latest",
                    "580",
                    "470",
                    "390",
                    "340",
                },
            )

    def test_latest_package_version_is_not_hardcoded(self):
        """A future primary branch package version is detected as latest."""
        with tempfile.TemporaryDirectory() as temp_dir:
            self._create_package(
                temp_dir,
                "nvidia-utils-710.12.01-1-x86_64.pkg.tar.zst",
            )

            self.assertEqual(
                get_available_mhwd_branches(temp_dir),
                {"latest"},
            )

    def test_ignores_non_driver_packages_and_invalid_archives(self):
        """Unrelated packages, invalid names and directories are ignored."""
        with tempfile.TemporaryDirectory() as temp_dir:
            irrelevant_packages = (
                "lib32-nvidia-580xx-utils-580.196.11-1-x86_64.pkg.tar.zst",
                "nvidia-580xx-settings-580.196.11-1-x86_64.pkg.tar.zst",
                "nvidia-580xx-dkms-580.196.11-1-x86_64.pkg.tar.zst",
                "nvidia-580xx-utils-debug-580.196.11-1-x86_64.pkg.tar.zst",
                "nvidia-utils-debug-710.12.01-1-x86_64.pkg.tar.zst",
                "nvidia-580xx-utils-580.196.11-1-x86_64.pkg.tar.zst.sig",
            )

            for filename in irrelevant_packages:
                self._create_package(temp_dir, filename)

            directory_name = (
                "nvidia-580xx-utils-580.196.11-1-x86_64.pkg.tar.zst"
            )
            os.mkdir(os.path.join(temp_dir, directory_name))

            self.assertEqual(
                get_available_mhwd_branches(temp_dir),
                set(),
            )

    def _run_cli(self, live_environment):
        """Run the CLI with one simulated unsupported NVIDIA GPU."""
        device = SimpleNamespace(
            name="GeForce GTX 650",
            id="0FC6",
            legacy_int=470,
            original_legacy_branch="470",
            driver_hint="proprietary_required",
        )

        system_info = SimpleNamespace(
            id="manjaro",
            version_id="26.0",
            display_name=lambda: "Manjaro",
        )

        distro_registry = {
            "manjaro": {
                "min_official_branch": 580,
                "fallback_method": "nouveau",
                "fallback_branches": (),
            },
        }

        stdout = io.StringIO()
        stderr = io.StringIO()

        available_branches = set() if live_environment else None

        with (
            patch.object(
                cli,
                "get_available_mhwd_branches",
                return_value=available_branches,
            ),
            patch.object(
                cli,
                "recommend_driver",
                return_value=(
                    "closed",
                    None,
                    [device],
                    {"0FC6": device},
                ),
            ),
            patch.object(
                cli,
                "get_distro",
                return_value=system_info,
            ),
            patch.object(
                cli,
                "DISTRO_REGISTRY",
                distro_registry,
            ),
            patch.object(
                sys,
                "argv",
                ["nvidia-driver-assistant"],
            ),
            redirect_stdout(stdout),
            redirect_stderr(stderr),
        ):
            with self.assertRaises(SystemExit) as result:
                cli.main()

        self.assertEqual(result.exception.code, 0)

        return stdout.getvalue() + stderr.getvalue()

    def test_live_environment_uses_boot_menu_instructions(self):
        """MISO live systems receive the open-source boot option."""
        output = self._run_cli(live_environment=True)

        self.assertIn("NVIDIA 470 driver", output)
        self.assertIn(
            "Boot with open source drivers",
            output,
        )
        self.assertNotIn(
            "sudo mhwd -i pci video-linux",
            output,
        )
        self.assertNotIn("AUR", output)

        self._show_cli_output(
            "MISO LIVE ENVIRONMENT - USER-FACING OUTPUT",
            output,
        )

    def test_installed_system_uses_mhwd_instructions(self):
        """Installed systems receive the MHWD Nouveau installation command."""
        output = self._run_cli(live_environment=False)

        self.assertIn("NVIDIA 470 driver", output)
        self.assertIn(
            "sudo mhwd -i pci video-linux",
            output,
        )
        self.assertNotIn(
            "Boot with open source drivers",
            output,
        )
        self.assertNotIn("AUR", output)

        self._show_cli_output(
            "INSTALLED MANJARO SYSTEM - USER-FACING OUTPUT",
            output,
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
