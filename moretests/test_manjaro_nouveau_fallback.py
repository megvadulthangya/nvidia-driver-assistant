#!/usr/bin/env python3
# SPDX-FileCopyrightText: Gábor Gyöngyösi <megvadulthangya@gmail.com>
# SPDX-License-Identifier: MIT

"""Tests for the Manjaro Nouveau fallback and MISO detection."""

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
