import contextlib

# SPDX-FileCopyrightText: Gábor Gyöngyösi <megvadulthangya@gmail.com>
# SPDX-License-Identifier: MIT
import io
import os
import pathlib
import tempfile
import unittest
from unittest.mock import patch

from nvidia_driver_assistant import cli, mhwd_ids


class SupportedBranchDiscoveryTests(unittest.TestCase):

    def test_returns_all_compatible_branches_in_priority_order(self):
        supported_documents = {
            "620": {"1abc"},
            "595": {"2def"},
            "580": {"1380"},
            "470": {"1380"},
            "390": {"1380"},
            "340": {"1380"},
        }

        with patch.dict(
            mhwd_ids.supported_chips.SUPPORTED_CHIPS_BY_DRIVER,
            supported_documents,
            clear=True,
        ):
            branches = mhwd_ids.get_supported_branches("1380")

        self.assertEqual(
            branches,
            ["580", "470", "390", "340"],
        )

    def test_returns_primary_and_alternative_modern_branches(self):
        supported_documents = {
            "620": {"1380"},
            "595": {"1380"},
            "580": {"1380"},
            "470": set(),
            "390": set(),
            "340": set(),
        }

        with patch.dict(
            mhwd_ids.supported_chips.SUPPORTED_CHIPS_BY_DRIVER,
            supported_documents,
            clear=True,
        ):
            branches = mhwd_ids.get_supported_branches("1380")

        self.assertEqual(
            branches,
            ["620", "595", "580"],
        )

    def test_future_driver_families_are_sorted_numerically(self):
        supported_documents = {
            "700": {"1380"},
            "620": {"1380"},
            "595": {"1380"},
            "580": {"1380"},
        }

        with patch.dict(
            mhwd_ids.supported_chips.SUPPORTED_CHIPS_BY_DRIVER,
            supported_documents,
            clear=True,
        ):
            branches = mhwd_ids.get_supported_branches("1380")

        self.assertEqual(
            branches,
            ["700", "620", "595", "580"],
        )

    def test_accepts_prefixed_pci_device_id(self):
        supported_documents = {
            "620": set(),
            "595": set(),
            "580": {"1380"},
            "470": {"1380"},
        }

        with patch.dict(
            mhwd_ids.supported_chips.SUPPORTED_CHIPS_BY_DRIVER,
            supported_documents,
            clear=True,
        ):
            branches = mhwd_ids.get_supported_branches("0x1380")

        self.assertEqual(
            branches,
            ["580", "470"],
        )

    def test_returns_empty_list_for_unknown_device_id(self):
        supported_documents = {
            "620": {"1abc"},
            "595": {"2def"},
            "580": {"3abc"},
            "470": {"4def"},
            "390": {"5abc"},
        }

        with patch.dict(
            mhwd_ids.supported_chips.SUPPORTED_CHIPS_BY_DRIVER,
            supported_documents,
            clear=True,
        ):
            branches = mhwd_ids.get_supported_branches("1380")

        self.assertEqual(branches, [])

    def test_rejects_invalid_device_id(self):
        self.assertEqual(
            mhwd_ids.get_supported_branches("invalid"),
            [],
        )
        self.assertEqual(
            mhwd_ids.get_supported_branches("138"),
            [],
        )
        self.assertEqual(
            mhwd_ids.get_supported_branches("12345"),
            [],
        )
        self.assertEqual(
            mhwd_ids.get_supported_branches(None),
            [],
        )


class MHWDPackageDiscoveryTests(unittest.TestCase):

    def _create_package(self, directory, filename):
        path = pathlib.Path(directory) / filename
        path.write_bytes(b"")
        return path

    def test_detects_only_supported_main_driver_utils_packages(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            packages = (
                "nvidia-utils-620.73.04-1-x86_64.pkg.tar.zst",
                "nvidia-470xx-utils-470.256.02-2-x86_64.pkg.tar.zst",
                "nvidia-390xx-utils-390.157-8-x86_64.pkg.tar.zst",
                "nvidia-340xx-utils-340.108-7-x86_64.pkg.tar.zst",
                "nvidia-580xx-settings-580.196.11-1-x86_64.pkg.tar.zst",
                "nvidia-595xx-utils-595.01-1-x86_64.pkg.tar.zst",
                "lib32-nvidia-470xx-utils-470.256.02-1-x86_64.pkg.tar.zst",
                "linux618-nvidia-580xx-580.196.11-1-x86_64.pkg.tar.zst",
            )

            for filename in packages:
                self._create_package(tmpdir, filename)

            available = mhwd_ids.get_available_mhwd_branches(tmpdir)

        self.assertEqual(
            available,
            {"latest", "470", "390", "340"},
        )

    def test_accepts_supported_arch_package_archive_formats(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._create_package(
                tmpdir,
                "nvidia-470xx-utils-470.256.02-2-x86_64.pkg.tar.xz",
            )
            self._create_package(
                tmpdir,
                "nvidia-390xx-utils-390.157-8-x86_64.pkg.tar.gz",
            )

            available = mhwd_ids.get_available_mhwd_branches(tmpdir)

        self.assertEqual(
            available,
            {"470", "390"},
        )

    def test_existing_empty_directory_returns_empty_set(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            available = mhwd_ids.get_available_mhwd_branches(tmpdir)

        self.assertEqual(available, set())

    def test_missing_package_directory_returns_none(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            missing_dir = os.path.join(tmpdir, "missing")

            available = mhwd_ids.get_available_mhwd_branches(missing_dir)

        self.assertIsNone(available)


class MHWDSelectableBranchTests(unittest.TestCase):

    def test_gtx_750_ti_falls_back_to_highest_available_compatible_branch(self):
        supported_documents = {
            "620": {"2d98"},
            "595": {"2d99"},
            "580": {"1380"},
            "470": {"1380"},
            "390": {"1380"},
            "340": {"1380"},
        }

        with patch.dict(
            mhwd_ids.supported_chips.SUPPORTED_CHIPS_BY_DRIVER,
            supported_documents,
            clear=True,
        ):
            with patch.object(
                mhwd_ids.supported_chips,
                "SUPPORTED_CHIPS_PRIMARY_BRANCH",
                "620",
            ):
                with patch.object(
                    mhwd_ids,
                    "get_available_mhwd_branches",
                    return_value={"latest", "470", "390", "340"},
                ):
                    branch = mhwd_ids.select_mhwd_branch("1380")

        self.assertEqual(branch, "470")

    def test_primary_branch_is_returned_as_current(self):
        supported_documents = {
            "620": {"2d98"},
            "595": {"2d98"},
            "580": {"2d98"},
            "470": set(),
            "390": set(),
            "340": set(),
        }

        with patch.dict(
            mhwd_ids.supported_chips.SUPPORTED_CHIPS_BY_DRIVER,
            supported_documents,
            clear=True,
        ):
            with patch.object(
                mhwd_ids.supported_chips,
                "SUPPORTED_CHIPS_PRIMARY_BRANCH",
                "620",
            ):
                with patch.object(
                    mhwd_ids,
                    "get_available_mhwd_branches",
                    return_value={"latest", "580"},
                ):
                    branch = mhwd_ids.select_mhwd_branch("2d98")

        self.assertEqual(branch, "current")

    def test_595_document_does_not_create_an_mhwd_selection(self):
        supported_documents = {
            "620": set(),
            "595": {"1380"},
            "580": set(),
            "470": set(),
            "390": set(),
            "340": set(),
        }

        with patch.dict(
            mhwd_ids.supported_chips.SUPPORTED_CHIPS_BY_DRIVER,
            supported_documents,
            clear=True,
        ):
            with patch.object(
                mhwd_ids.supported_chips,
                "SUPPORTED_CHIPS_PRIMARY_BRANCH",
                "620",
            ):
                with patch.object(
                    mhwd_ids,
                    "get_available_mhwd_branches",
                    return_value={"latest"},
                ):
                    branch = mhwd_ids.select_mhwd_branch("1380")

        self.assertIsNone(branch)

    def test_returns_none_when_no_compatible_branch_package_is_available(self):
        supported_documents = {
            "620": {"1abc"},
            "595": set(),
            "580": {"1380"},
            "470": {"1380"},
            "390": set(),
            "340": set(),
        }

        with patch.dict(
            mhwd_ids.supported_chips.SUPPORTED_CHIPS_BY_DRIVER,
            supported_documents,
            clear=True,
        ):
            with patch.object(
                mhwd_ids.supported_chips,
                "SUPPORTED_CHIPS_PRIMARY_BRANCH",
                "620",
            ):
                with patch.object(
                    mhwd_ids,
                    "get_available_mhwd_branches",
                    return_value={"latest", "390"},
                ):
                    branch = mhwd_ids.select_mhwd_branch("1380")

        self.assertIsNone(branch)

    def test_missing_live_package_directory_preserves_repository_mode(self):
        supported_documents = {
            "620": {"1abc"},
            "595": {"1380"},
            "580": {"1380"},
            "470": {"1380"},
            "390": set(),
            "340": set(),
        }

        with patch.dict(
            mhwd_ids.supported_chips.SUPPORTED_CHIPS_BY_DRIVER,
            supported_documents,
            clear=True,
        ):
            with patch.object(
                mhwd_ids.supported_chips,
                "SUPPORTED_CHIPS_PRIMARY_BRANCH",
                "620",
            ):
                with patch.object(
                    mhwd_ids,
                    "get_available_mhwd_branches",
                    return_value=None,
                ):
                    branch = mhwd_ids.select_mhwd_branch("1380")

        self.assertEqual(branch, "580")


class GenerateMHWDIDsTests(unittest.TestCase):

    def test_generate_returns_mhwd_format_and_does_not_write_files(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(
                mhwd_ids,
                "_get_document_ids",
                return_value={"0191", "0fef", "062e"},
            ) as get_ids:
                output = mhwd_ids.generate_ids("340")

            get_ids.assert_called_once_with("340")

            self.assertEqual(
                output,
                (
                    "# List generated by mhwd. Do not edit manually.\n"
                    "0191 062e 0fef\n"
                ),
            )

            self.assertEqual(os.listdir(tmpdir), [])

    def test_latest_and_6xx_aliases_generate_primary_ids(self):
        with patch.object(
            mhwd_ids,
            "_get_document_ids",
            return_value={"1e02", "31c3"},
        ) as get_ids:
            output = mhwd_ids.generate_ids("6xx")

        get_ids.assert_called_once_with("latest")
        self.assertTrue(output.endswith("1e02 31c3\n"))

    def test_latest_uses_primary_current_document(self):
        with patch.object(
            mhwd_ids.supported_chips,
            "parse_current",
            return_value={"1e02", "31c3"},
        ) as parser:
            ids = mhwd_ids._get_document_ids("latest")

        parser.assert_called_once_with(
            mhwd_ids.supported_chips.get_primary_document_path()
        )
        self.assertEqual(ids, {"1e02", "31c3"})

    def test_580_uses_580_document_current_list(self):
        with patch.object(
            mhwd_ids.supported_chips,
            "parse_current",
            return_value={"1340", "2d18"},
        ) as parser:
            ids = mhwd_ids._get_document_ids("580")

        parser.assert_called_once_with(
            mhwd_ids.supported_chips._CHIPS_580_FILE
        )
        self.assertEqual(ids, {"1340", "2d18"})

    def test_older_branches_use_their_own_document_parser(self):
        cases = (
            ("470", "_CHIPS_470_FILE"),
            ("390", "_CHIPS_390_FILE"),
            ("340", "_CHIPS_340_FILE"),
        )

        for branch, path_attribute in cases:
            with self.subTest(branch=branch):
                source_path = getattr(
                    mhwd_ids.supported_chips,
                    path_attribute,
                )

                with patch.object(
                    mhwd_ids.supported_chips,
                    "parse_legacy_supportedchips",
                    return_value={"0fc6", "0191"},
                ) as parser:
                    ids = mhwd_ids._get_document_ids(branch)

                parser.assert_called_once_with(source_path)
                self.assertEqual(ids, {"0fc6", "0191"})

    def test_invalid_branch_is_rejected(self):
        with self.assertRaises(ValueError):
            mhwd_ids.generate_ids("304")

    def test_empty_document_is_rejected(self):
        with patch.object(
            mhwd_ids,
            "_get_document_ids",
            side_effect=ValueError("empty source document"),
        ):
            with self.assertRaisesRegex(
                ValueError,
                "empty source document",
            ):
                mhwd_ids.generate_ids("580")


class CheckMHWDIDsTests(unittest.TestCase):

    def test_check_audits_existing_file_without_modifying_it(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = pathlib.Path(tmpdir) / "nvidia.ids"
            original = (
                "# List generated by mhwd. Do not edit manually.\n"
                "0191 1e02\n"
            )
            path.write_text(original, encoding="ascii")

            with patch.object(
                mhwd_ids,
                "_get_document_ids",
                return_value={"0191", "1e02"},
            ) as get_ids:
                reports = mhwd_ids.check_ids(tmpdir)

            get_ids.assert_called_once_with("latest")
            self.assertEqual(len(reports), 1)
            self.assertTrue(reports[0]["matches"])

            self.assertEqual(
                path.read_text(encoding="ascii"),
                original,
            )

    def test_check_reports_missing_undocumented_and_duplicate_ids(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = pathlib.Path(tmpdir) / "nvidia.ids"
            original = "0191 0191 ffff\n"
            path.write_text(original, encoding="ascii")

            with patch.object(
                mhwd_ids,
                "_get_document_ids",
                return_value={"0191", "1e02"},
            ):
                reports = mhwd_ids.check_ids(tmpdir)

            report = reports[0]

            self.assertFalse(report["matches"])
            self.assertEqual(report["missing_ids"], ["1e02"])
            self.assertEqual(report["undocumented_ids"], ["ffff"])
            self.assertEqual(report["duplicate_ids"], ["0191"])

            self.assertEqual(
                path.read_text(encoding="ascii"),
                original,
            )

    def test_check_reports_unrecognized_tokens(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = pathlib.Path(tmpdir) / "nvidia.ids"
            path.write_text("0191 bad-token\n", encoding="ascii")

            with patch.object(
                mhwd_ids,
                "_get_document_ids",
                return_value={"0191"},
            ):
                reports = mhwd_ids.check_ids(tmpdir)

            self.assertEqual(
                reports[0]["invalid_tokens"],
                ["1:bad-token"],
            )

    def test_check_does_not_require_all_five_files(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = pathlib.Path(tmpdir) / "nvidia-390xx.ids"
            path.write_text("06c0 118a\n", encoding="ascii")

            with patch.object(
                mhwd_ids,
                "_get_document_ids",
                return_value={"06c0", "118a"},
            ) as get_ids:
                reports = mhwd_ids.check_ids(tmpdir)

            get_ids.assert_called_once_with("390")
            self.assertEqual(len(reports), 1)
            self.assertEqual(reports[0]["branch"], "390")

    def test_check_errors_when_directory_is_missing_or_has_no_target_files(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            missing_dir = os.path.join(tmpdir, "missing")

            with self.assertRaises(FileNotFoundError):
                mhwd_ids.check_ids(missing_dir)

            with self.assertRaises(FileNotFoundError):
                mhwd_ids.check_ids(tmpdir)


class MHWDIDsCLITests(unittest.TestCase):

    def test_generate_writes_only_ids_payload_to_stdout(self):
        payload = (
            "# List generated by mhwd. Do not edit manually.\n"
            "0191 0fef\n"
        )
        stdout = io.StringIO()

        with patch.object(
            cli,
            "generate_ids",
            return_value=payload,
        ) as generate:
            with patch(
                "sys.argv",
                [
                    "nvidia-driver-assistant",
                    "--generate-ids",
                    "340",
                ],
            ):
                with contextlib.redirect_stdout(stdout):
                    cli.main()

        generate.assert_called_once_with("340")
        self.assertEqual(stdout.getvalue(), payload)

    def test_check_uses_read_only_checker(self):
        reports = [
            {
                "branch": "latest",
                "filename": "nvidia.ids",
                "path": "/tmp/nvidia.ids",
                "listed_count": 1,
                "documented_count": 1,
                "missing_ids": [],
                "undocumented_ids": [],
                "duplicate_ids": [],
                "invalid_tokens": [],
                "matches": True,
            }
        ]
        stdout = io.StringIO()

        with patch.object(
            cli,
            "check_ids",
            return_value=reports,
        ) as checker:
            with patch(
                "sys.argv",
                [
                    "nvidia-driver-assistant",
                    "--check-ids",
                ],
            ):
                with contextlib.redirect_stdout(stdout):
                    cli.main()

        checker.assert_called_once_with(ids_dir=None)
        self.assertIn(
            "The audit did not modify any .ids file.",
            stdout.getvalue(),
        )

    def test_mhwd_branch_resolution_uses_available_branch_selector(self):
        with patch.object(
            cli,
            "select_mhwd_branch",
            return_value="470",
        ) as selector:
            branch = cli._resolve_mhwd_branch("0x1380")

        selector.assert_called_once_with("0x1380")
        self.assertEqual(branch, "470")

    def test_ids_dir_is_not_accepted_for_generation(self):
        with patch(
            "sys.argv",
            [
                "nvidia-driver-assistant",
                "--generate-ids",
                "580",
                "--ids-dir",
                "/tmp/ids",
            ],
        ):
            with self.assertRaises(SystemExit) as raised:
                cli.main()

        self.assertEqual(raised.exception.code, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
