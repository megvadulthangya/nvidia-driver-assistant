import contextlib
import io
import json
import os
import pathlib
import tempfile
import unittest
from unittest.mock import patch

from nvidia_driver_assistant import cli
from nvidia_driver_assistant.ids_report import (
    build_document_catalog,
    build_report_data,
    render_html_report,
    write_check_report,
)


PRIMARY_620_HTML = """\
<h3>Current NVIDIA GPUs</h3>
<table>
  <tr><th>NVIDIA GPU product</th><th>Device PCI ID*</th><th>VDPAU features</th></tr>
  <tr><td>GeForce RTX 5070</td><td>2D98</td><td>J</td></tr>
</table>
<p>The 304.xx driver supports the following set of GPUs:</p>
<table>
  <tr><th>NVIDIA GPU product</th><th>Device PCI ID</th></tr>
  <tr><td>Old GPU</td><td>00C2</td></tr>
</table>
"""

LEGACY_470_HTML = """\
<h3>NVIDIA GeForce GPUs</h3>
<table>
  <tr><th>NVIDIA GPU product</th><th>Device PCI ID*</th><th>VDPAU features</th></tr>
  <tr><td>GeForce GTX 650</td><td>0FC6</td><td>D</td></tr>
</table>
<p>Below are the legacy GPUs that are no longer supported in the unified driver.</p>
<p>The 390.xx driver supports the following set of GPUs:</p>
<table>
  <tr><th>NVIDIA GPU product</th><th>Device PCI ID*</th><th>VDPAU features</th></tr>
  <tr><td>GeForce GTS 450</td><td>0DC4</td><td>C</td></tr>
</table>
"""

LEGACY_390_HTML = """\
<h3>NVIDIA GeForce GPUs</h3>
<table>
  <tr><th>NVIDIA GPU product</th><th>Device PCI ID*</th><th>VDPAU features</th></tr>
  <tr><td>GeForce GTS 450</td><td>0DC4</td><td>C</td></tr>
</table>
<p>Below are the legacy GPUs that are no longer supported in the unified driver.</p>
<p>The 340.xx driver supports the following set of GPUs:</p>
<table>
  <tr><th>NVIDIA GPU product</th><th>Device PCI ID*</th><th>VDPAU features</th></tr>
  <tr><td>GeForce 8800 GTX</td><td>0191</td><td>-</td></tr>
</table>
"""

LEGACY_340_HTML = """\
<h3>NVIDIA GeForce GPUs</h3>
<table>
  <tr><th>NVIDIA GPU product</th><th>Device PCI ID</th><th>VDPAU features</th></tr>
  <tr><td>GeForce 8800 GTX</td><td>0x0191</td><td>-</td></tr>
</table>
<p>Below are the legacy GPUs that are no longer supported in the unified driver.</p>
<p>The 304.xx driver supports the following set of GPUs:</p>
<table>
  <tr><th>NVIDIA GPU product</th><th>Device PCI ID</th></tr>
  <tr><td>Old GPU</td><td>0x0040</td></tr>
</table>
"""


def _write_documents(directory):
    documents = {
        "supportedchips620.html": PRIMARY_620_HTML,
        "supportedchips470.html": LEGACY_470_HTML,
        "supportedchips390.html": LEGACY_390_HTML,
        "supportedchips340.html": LEGACY_340_HTML,
    }
    for filename, content in documents.items():
        (pathlib.Path(directory) / filename).write_text(
            content,
            encoding="utf-8",
        )


class NVIDIADeviceCatalogTests(unittest.TestCase):

    def test_catalog_reads_real_names_from_each_supportedchips_document(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_documents(tmpdir)
            catalog, warnings = build_document_catalog(tmpdir)

        self.assertEqual(warnings, [])
        self.assertEqual(
            catalog["620"]["2d98"],
            ["GeForce RTX 5070"],
        )
        self.assertEqual(
            catalog["470"]["0fc6"],
            ["GeForce GTX 650"],
        )
        self.assertEqual(
            catalog["390"]["0dc4"],
            ["GeForce GTS 450"],
        )
        self.assertEqual(
            catalog["340"]["0191"],
            ["GeForce 8800 GTX"],
        )

    def test_report_distinguishes_missing_misplaced_and_unknown_ids(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_documents(tmpdir)
            reports = [
                {
                    "branch": "340",
                    "filename": "nvidia-340xx.ids",
                    "path": os.path.join(tmpdir, "nvidia-340xx.ids"),
                    "listed_count": 3,
                    "documented_count": 1,
                    "missing_ids": ["0191"],
                    "undocumented_ids": ["0fc6", "ffff"],
                    "duplicate_ids": [],
                    "invalid_tokens": [],
                    "matches": False,
                }
            ]
            data = build_report_data(
                reports,
                ids_dir=tmpdir,
                data_dir=tmpdir,
            )

        report = data["reports"][0]
        self.assertEqual(
            report["missing_devices"][0]["names"],
            ["GeForce 8800 GTX"],
        )
        self.assertEqual(
            report["misplaced_devices"][0]["device_id"],
            "0fc6",
        )
        self.assertEqual(
            report["misplaced_devices"][0]["names"],
            ["GeForce GTX 650"],
        )
        self.assertEqual(
            report["misplaced_devices"][0]["documented_branches"],
            ["470"],
        )
        self.assertEqual(report["unknown_ids"], ["ffff"])
        self.assertEqual(data["summary"]["missing_ids"], 1)
        self.assertEqual(data["summary"]["misplaced_ids"], 1)
        self.assertEqual(data["summary"]["unknown_ids"], 1)

    def test_id_documented_in_multiple_branches_reports_all_branches(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_documents(tmpdir)
            (pathlib.Path(tmpdir) / "supportedchips470.html").write_text(
                LEGACY_470_HTML.replace(
                    "<tr><td>GeForce GTX 650</td><td>0FC6</td><td>D</td></tr>",
                    "<tr><td>GeForce GTX 650</td><td>0FC6</td><td>D</td></tr>\n"
                    "  <tr><td>GeForce GTS 450</td><td>0DC4</td><td>C</td></tr>",
                ),
                encoding="utf-8",
            )
            report = {
                "branch": "340",
                "filename": "nvidia-340xx.ids",
                "missing_ids": [],
                "undocumented_ids": ["0dc4"],
                "duplicate_ids": [],
                "invalid_tokens": [],
                "matches": False,
            }
            data = build_report_data(
                [report],
                ids_dir=tmpdir,
                data_dir=tmpdir,
            )

        self.assertEqual(
            data["reports"][0]["misplaced_devices"][0]["documented_branches"],
            ["470", "390"],
        )


class NVIDIAReportOutputTests(unittest.TestCase):

    def test_html_report_contains_names_and_escapes_source_text(self):
        report_data = {
            "generated_at": "2026-12-30T00:00:00+00:00",
            "ids_directory": "/tmp/ids<&>",
            "summary": {
                "files_checked": 1,
                "files_matching": 0,
                "files_with_errors": 0,
                "missing_ids": 1,
                "misplaced_ids": 1,
                "unknown_ids": 0,
                "duplicate_ids": 0,
                "invalid_tokens": 0,
            },
            "catalog_warnings": [],
            "reports": [
                {
                    "branch": "340",
                    "document_branch": "340",
                    "filename": "nvidia-340xx.ids",
                    "listed_count": 1,
                    "documented_count": 2,
                    "matches": False,
                    "missing_devices": [
                        {
                            "device_id": "0191",
                            "names": ["GeForce 8800 GTX"],
                            "documented_branches": ["340"],
                        }
                    ],
                    "misplaced_devices": [
                        {
                            "device_id": "0fc6",
                            "names": ["GeForce <GTX> 650"],
                            "documented_branches": ["470"],
                        }
                    ],
                    "unknown_ids": [],
                    "duplicate_ids": [],
                    "invalid_tokens": [],
                }
            ],
        }

        output = render_html_report(report_data)

        self.assertIn("GeForce 8800 GTX", output)
        self.assertIn("GeForce &lt;GTX&gt; 650", output)
        self.assertIn("/tmp/ids&lt;&amp;&gt;", output)
        self.assertNotIn("GeForce <GTX> 650", output)

    def test_writer_creates_html_and_adjacent_json(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = os.path.join(tmpdir, "docs")
            os.makedirs(data_dir)
            _write_documents(data_dir)

            reports = [
                {
                    "branch": "340",
                    "filename": "nvidia-340xx.ids",
                    "path": os.path.join(tmpdir, "nvidia-340xx.ids"),
                    "listed_count": 1,
                    "documented_count": 1,
                    "missing_ids": [],
                    "undocumented_ids": ["0fc6"],
                    "duplicate_ids": [],
                    "invalid_tokens": [],
                    "matches": False,
                }
            ]

            html_path, json_path = write_check_report(
                reports,
                ids_dir=tmpdir,
                html_path=os.path.join(tmpdir, "reports", "ids-audit"),
                data_dir=data_dir,
            )

            self.assertTrue(html_path.endswith("ids-audit.html"))
            self.assertTrue(json_path.endswith("ids-audit.json"))
            self.assertTrue(os.path.isfile(html_path))
            self.assertTrue(os.path.isfile(json_path))

            with open(json_path, "r", encoding="utf-8") as stream:
                saved = json.load(stream)

            self.assertEqual(
                saved["reports"][0]["misplaced_devices"][0]["names"],
                ["GeForce GTX 650"],
            )


class NVIDIAReportCLITests(unittest.TestCase):

    def test_check_ids_writes_requested_report_files(self):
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
        output = io.StringIO()

        with patch.object(cli, "get_available_mhwd_branches", return_value=None):
            with patch.object(cli, "check_ids", return_value=reports) as checker:
                with patch.object(
                    cli,
                    "write_check_report",
                    return_value=("/tmp/ids-audit.html", "/tmp/ids-audit.json"),
                ) as writer:
                    with patch("sys.argv", [
                        "nvidia-driver-assistant",
                        "--check-ids",
                        "--report",
                        "/tmp/ids-audit.html",
                    ]):
                        with contextlib.redirect_stdout(output):
                            result = cli.main()

        self.assertEqual(result, 0)
        checker.assert_called_once_with(ids_dir=None)
        writer.assert_called_once_with(
            reports,
            ids_dir=None,
            html_path="/tmp/ids-audit.html",
        )
        self.assertIn("HTML report: /tmp/ids-audit.html", output.getvalue())
        self.assertIn("JSON report: /tmp/ids-audit.json", output.getvalue())

    def test_report_option_requires_check_ids(self):
        with patch.object(cli, "get_available_mhwd_branches", return_value=None):
            with patch("sys.argv", [
                "nvidia-driver-assistant",
                "--report",
                "/tmp/ids-audit.html",
            ]):
                with self.assertRaises(SystemExit) as raised:
                    cli.main()

        self.assertEqual(raised.exception.code, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
