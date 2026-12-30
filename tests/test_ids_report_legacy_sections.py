import pathlib
import tempfile
import unittest

from nvidia_driver_assistant import supported_chips
from nvidia_driver_assistant.ids_report import (
    build_document_catalog,
    build_report_data,
)


LATEST_SECTIONED_HTML = """\
<p><a name="Current" id="Current"></a></p>
<h3>Current NVIDIA GPUs</h3>
<table>
  <tr id="devid2D98"><td>GeForce RTX 5070</td></tr>
</table>

<p><a name="legacy_580.xx" id="legacy_580.xx"></a></p>
<table>
  <tr id="devid1340"><td>GeForce 830M</td></tr>
</table>

<p><a name="legacy_470.xx" id="legacy_470.xx"></a></p>
<table>
  <tr id="devid0FC6"><td>GeForce GTX 650</td></tr>
</table>

<p><a name="legacy_390.xx" id="legacy_390.xx"></a></p>
<table>
  <tr id="devid0DC4"><td>GeForce GTS 450</td></tr>
</table>

<p><a name="legacy_340.xx" id="legacy_340.xx"></a></p>
<table>
  <tr id="devid0191"><td>GeForce 8800 GTX</td></tr>
</table>

<p><a name="legacy_304.xx" id="legacy_304.xx"></a></p>
<table>
  <tr id="devid0040"><td>GeForce 6800 Ultra</td></tr>
  <tr id="devid0091"><td>GeForce 7800 GTX</td></tr>
  <tr id="devid00C1"><td>GeForce 6800</td></tr>
</table>

<p><a name="legacy_173.14.xx" id="legacy_173.14.xx"></a></p>
<table>
  <tr id="devid0161"><td>GeForce 6200</td></tr>
</table>
"""


class FullLatestDocumentCatalogTests(unittest.TestCase):

    def _write_latest_document(self, directory):
        path = pathlib.Path(directory) / "supportedchips620.html"
        path.write_text(
            LATEST_SECTIONED_HTML,
            encoding="utf-8",
        )
        return str(path)

    def test_catalog_includes_all_legacy_sections_from_latest_document(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._write_latest_document(tmpdir)

            catalog, warnings = build_document_catalog(tmpdir)

        self.assertEqual(warnings, [])

        self.assertEqual(
            catalog["620"]["2d98"],
            ["GeForce RTX 5070"],
        )
        self.assertEqual(
            catalog["580"]["1340"],
            ["GeForce 830M"],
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
        self.assertEqual(
            catalog["304"]["0040"],
            ["GeForce 6800 Ultra"],
        )
        self.assertEqual(
            catalog["304"]["0091"],
            ["GeForce 7800 GTX"],
        )
        self.assertEqual(
            catalog["304"]["00c1"],
            ["GeForce 6800"],
        )
        self.assertEqual(
            catalog["173"]["0161"],
            ["GeForce 6200"],
        )

    def test_older_ids_are_classified_under_their_documented_branches(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._write_latest_document(tmpdir)

            reports = [
                {
                    "branch": "340",
                    "filename": "nvidia-340xx.ids",
                    "path": str(
                        pathlib.Path(tmpdir) / "nvidia-340xx.ids"
                    ),
                    "listed_count": 4,
                    "documented_count": 1,
                    "missing_ids": [],
                    "undocumented_ids": [
                        "0040",
                        "0091",
                        "00c1",
                        "0161",
                        "abcd",
                    ],
                    "duplicate_ids": [],
                    "invalid_tokens": [],
                    "matches": False,
                }
            ]

            report_data = build_report_data(
                reports,
                ids_dir=tmpdir,
                data_dir=tmpdir,
            )

        report = report_data["reports"][0]

        misplaced = {
            item["device_id"]: item
            for item in report["misplaced_devices"]
        }

        self.assertEqual(
            misplaced["0040"]["names"],
            ["GeForce 6800 Ultra"],
        )
        self.assertEqual(
            misplaced["0040"]["documented_branches"],
            ["304"],
        )
        self.assertEqual(
            misplaced["0091"]["documented_branches"],
            ["304"],
        )
        self.assertEqual(
            misplaced["0161"]["documented_branches"],
            ["173"],
        )
        self.assertEqual(
            report["unknown_ids"],
            ["abcd"],
        )

    def test_diagnostic_catalog_does_not_expand_id_generation_scope(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = self._write_latest_document(tmpdir)

            # The normal parser used by the latest .ids generator must
            # continue returning only Current-section IDs.
            current_ids = supported_chips.parse_current(path)

            # The diagnostic catalog is deliberately broader.
            catalog, _ = build_document_catalog(tmpdir)

        self.assertEqual(current_ids, {"2d98"})
        self.assertIn("0040", catalog["304"])
        self.assertNotIn("0040", current_ids)


if __name__ == "__main__":
    unittest.main(verbosity=2)
