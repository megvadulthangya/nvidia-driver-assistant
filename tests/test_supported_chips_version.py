"""Tests for NVIDIA supportedchips document version extraction."""

# SPDX-FileCopyrightText: Gábor Gyöngyösi <gabor at gshoots dot hu>
# SPDX-License-Identifier: MIT

import pathlib
import tempfile
import unittest
from unittest.mock import patch

from nvidia_driver_assistant import mhwd_ids, supported_chips


class SupportedChipsDocumentVersionTests(unittest.TestCase):

    def _html(self, version):
        return (
            "<html><body>"
            "<p>"
            "For the most complete and accurate listing, "
            "follow the link for the "
            "<a href='#driver'>%s driver</a>, "
            "and then go to the Supported Products List."
            "</p>"
            "</body></html>"
        ) % version

    def _write_document(self, directory, branch, version):
        path = pathlib.Path(directory) / (
            "supportedchips%s.html" % branch
        )
        path.write_text(
            self._html(version),
            encoding="utf-8",
        )
        return str(path)

    def test_extracts_all_supported_driver_version_formats(self):
        versions = (
            "620.85.02",
            "580.196.11",
            "470.256.02",
            "390.157",
            "340.108",
        )

        for version in versions:
            with self.subTest(version=version):
                self.assertEqual(
                    supported_chips.parse_document_version(
                        self._html(version)
                    ),
                    version,
                )

    def test_extracts_version_when_html_splits_the_sentence(self):
        html = """
        <p>
            follow the link for the
            <a href="/driver/580">
                <strong>580.196.11</strong> driver
            </a>,
            and then go to the Supported Products List.
        </p>
        """

        self.assertEqual(
            supported_chips.parse_document_version(html),
            "580.196.11",
        )

    def test_rejects_document_without_version_reference(self):
        with self.assertRaisesRegex(
            ValueError,
            "Could not find the NVIDIA driver version",
        ):
            supported_chips.parse_document_version(
                "<html><body>Supported NVIDIA GPUs</body></html>"
            )

    def test_rejects_ambiguous_document_versions(self):
        html = (
            "<p>follow the link for the "
            "<a>580.196.11 driver</a></p>"
            "<p>follow the link for the "
            "<a>580.200.01 driver</a></p>"
        )

        with self.assertRaisesRegex(
            ValueError,
            "Multiple NVIDIA driver versions",
        ):
            supported_chips.parse_document_version(html)

    def test_latest_resolves_to_primary_production_branch_document(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._write_document(tmpdir, "595", "595.71.05")
            primary_path = self._write_document(
                tmpdir,
                "620",
                "620.85.02",
            )

            latest_path = supported_chips.get_document_path(
                "latest",
                data_dir=tmpdir,
            )

            self.assertEqual(latest_path, primary_path)
            self.assertEqual(
                supported_chips.get_document_version(latest_path),
                "620.85.02",
            )

    def test_legacy_branches_resolve_to_their_own_documents(self):
        versions = {
            "580": "580.196.11",
            "470": "470.256.02",
            "390": "390.157",
            "340": "340.108",
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            for branch, version in versions.items():
                self._write_document(
                    tmpdir,
                    branch,
                    version,
                )

            for branch, version in versions.items():
                with self.subTest(branch=branch):
                    path = supported_chips.get_document_path(
                        branch,
                        data_dir=tmpdir,
                    )

                    self.assertEqual(
                        supported_chips.get_document_version(path),
                        version,
                    )

    def test_rejects_unsupported_document_branch(self):
        with self.assertRaisesRegex(
            ValueError,
            "Unsupported NVIDIA document branch",
        ):
            supported_chips.get_document_path("unknown")

    def test_generated_ids_header_contains_document_version(self):
        with patch.object(
            mhwd_ids,
            "_get_document_ids",
            return_value={"0191", "1380"},
        ):
            with patch.object(
                supported_chips,
                "get_document_version",
                return_value="580.196.11",
            ):
                output = mhwd_ids.generate_ids("580")

        self.assertEqual(
            output.splitlines()[0],
            (
                "# List generated by nvidia-driver-assistant. "
                "Source: NVIDIA 580.196.11 "
                "supportedchips documentation."
            ),
        )

        self.assertEqual(
            output.splitlines()[1],
            "0191 1380",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
