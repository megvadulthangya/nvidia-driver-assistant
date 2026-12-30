#!/usr/bin/env python3

# SPDX-FileCopyrightText: Gábor Gyöngyösi <megvadulthangya@gmail.com>
# SPDX-License-Identifier: MIT

"""Tests for per-device NVIDIA branch selection using the MHWD database."""

import os
import pathlib
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch


ROOT_DIR = os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))
)

if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)


from nvidia_driver_assistant import cli
from nvidia_driver_assistant import config
from nvidia_driver_assistant import mhwd_profiles
from nvidia_driver_assistant.mhwd_ids import select_mhwd_branch
from nvidia_driver_assistant.mhwd_profiles import (
    MHWD_BRANCH_UNSUPPORTED,
)


class MhwdBranchSelectionTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()

        self.profile_dir = os.path.join(
            self.temp_dir.name,
            "graphic_drivers",
        )
        self.ids_dir = os.path.join(
            self.temp_dir.name,
            "ids",
        )

        os.makedirs(self.profile_dir)
        os.makedirs(self.ids_dir)

        # Generic current NVIDIA profile.
        self._create_profile(
            directory_name="nvidia",
            profile_name="video-nvidia",
            ids_filename="nvidia.ids",
            device_ids=["2783"],
        )

        # Multiple branches supporting the same GPU.
        self._create_profile(
            directory_name="nvidia-580xx",
            profile_name="video-nvidia-580xx",
            ids_filename="nvidia-580xx.ids",
            device_ids=["0dc4"],
        )

        self._create_profile(
            directory_name="nvidia-470xx",
            profile_name="video-nvidia-470xx",
            ids_filename="nvidia-470xx.ids",
            device_ids=["0dc4", "0fc6"],
        )

        self._create_profile(
            directory_name="nvidia-390xx",
            profile_name="video-nvidia-390xx",
            ids_filename="nvidia-390xx.ids",
            device_ids=["0dc4"],
        )

        self._create_profile(
            directory_name="nvidia-340xx",
            profile_name="video-nvidia-340xx",
            ids_filename="nvidia-340xx.ids",
            device_ids=["0191"],
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def _create_profile(
        self,
        directory_name,
        profile_name,
        ids_filename,
        device_ids,
        extra_config="",
    ):
        """Create a realistic NVIDIA MHWD profile and its referenced IDs."""
        profile_path = os.path.join(
            self.profile_dir,
            directory_name,
        )

        os.makedirs(profile_path)

        config_content = (
            "# MHWD NVIDIA test profile\n"
            'NAME="%s"\n'
            'CLASSIDS="0300 0302"\n'
            'VENDORIDS="10de"\n'
            'DEVICEIDS=">/var/lib/mhwd/ids/pci/%s"\n'
            % (profile_name, ids_filename)
        )

        if extra_config:
            config_content += extra_config

        config_path = os.path.join(
            profile_path,
            "MHWDCONFIG",
        )

        pathlib.Path(config_path).write_text(
            config_content,
            encoding="utf-8",
        )

        ids_path = os.path.join(
            self.ids_dir,
            ids_filename,
        )

        pathlib.Path(ids_path).write_text(
            "# MHWD NVIDIA IDs\n"
            + " ".join(device_ids)
            + "\n",
            encoding="utf-8",
        )

    def _select_branch(self, device_id, minimum=340):
        """Call the real MHWD profile selector against the temporary DB."""
        return select_mhwd_branch(
            device_id,
            profile_dir=self.profile_dir,
            ids_dir=self.ids_dir,
            min_official_branch=minimum,
        )

    def _run_cli(self, device_id, minimum=580):
        """Run the actual CLI with the temporary MHWD database configured."""
        output = StringIO()

        missing_profile_dir = os.path.join(
            self.temp_dir.name,
            "missing-miso-profiles",
        )
        missing_ids_dir = os.path.join(
            self.temp_dir.name,
            "missing-miso-ids",
        )

        arguments = [
            "nvidia-driver-assistant",
            "--mhwd-branch",
            "--mhwd-device-id",
            device_id,
        ]

        with patch.object(
            cli,
            "get_available_mhwd_branches",
            return_value=None,
        ):
            with patch.object(
                mhwd_profiles,
                "DEFAULT_MISO_MHWD_PROFILE_DIR",
                missing_profile_dir,
            ):
                with patch.object(
                    mhwd_profiles,
                    "DEFAULT_MHWD_PROFILE_DIR",
                    self.profile_dir,
                ):
                    with patch.object(
                        mhwd_profiles,
                        "DEFAULT_MHWD_IDS_DIR",
                        self.ids_dir,
                    ):
                        with patch.object(
                            mhwd_profiles,
                            "DEFAULT_MISO_MHWD_IDS_DIR",
                            missing_ids_dir,
                        ):
                            with patch.dict(
                                config.DISTRO_REGISTRY,
                                {
                                    "manjaro": {
                                        "min_official_branch": minimum,
                                    }
                                },
                                clear=True,
                            ):
                                with patch.object(
                                    sys,
                                    "argv",
                                    arguments,
                                ):
                                    with redirect_stdout(output):
                                        with self.assertRaises(
                                            SystemExit
                                        ) as result:
                                            cli.main()

        return result.exception.code, output.getvalue()

    def test_selects_highest_compatible_profile_branch(self):
        self.assertEqual(
            self._select_branch("0dc4"),
            "580",
        )

        self.assertEqual(
            self._select_branch("0DC4"),
            "580",
        )

        self.assertEqual(
            self._select_branch("0x0dc4"),
            "580",
        )

    def test_current_profile_is_selected(self):
        self.assertEqual(
            self._select_branch("2783"),
            "current",
        )

    def test_legacy_profiles_are_selected_when_allowed(self):
        self.assertEqual(
            self._select_branch("0fc6", minimum=340),
            "470",
        )

        self.assertEqual(
            self._select_branch("0191", minimum=340),
            "340",
        )

    def test_minimum_branch_blocks_older_matching_profiles(self):
        self.assertEqual(
            self._select_branch("0fc6", minimum=580),
            MHWD_BRANCH_UNSUPPORTED,
        )

        self.assertEqual(
            self._select_branch("0191", minimum=580),
            MHWD_BRANCH_UNSUPPORTED,
        )

    def test_unknown_or_invalid_device_id_returns_none(self):
        for device_id in (
            "1234",
            "not-a-pci-id",
            "0x123456",
            "",
            None,
        ):
            with self.subTest(device_id=device_id):
                self.assertIsNone(
                    self._select_branch(device_id)
                )

    def test_missing_profile_database_returns_none(self):
        missing_profile_dir = os.path.join(
            self.temp_dir.name,
            "missing-profiles",
        )

        self.assertIsNone(
            select_mhwd_branch(
                "0dc4",
                profile_dir=missing_profile_dir,
                ids_dir=self.ids_dir,
            )
        )

    def test_cli_prints_selected_branch(self):
        exit_code, output = self._run_cli(
            "0dc4",
            minimum=580,
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(output.strip(), "580")

    def test_cli_prints_unsupported_sentinel(self):
        exit_code, output = self._run_cli(
            "0fc6",
            minimum=580,
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            output.strip(),
            MHWD_BRANCH_UNSUPPORTED,
        )

    def test_cli_returns_nonzero_for_unmatched_gpu(self):
        exit_code, output = self._run_cli(
            "1234",
            minimum=580,
        )

        self.assertEqual(exit_code, 1)
        self.assertEqual(output, "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
