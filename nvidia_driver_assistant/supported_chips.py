"""Parsers for NVIDIA supportedchips.html documents across driver generations.

Modern NVIDIA driver documents may use either:
- section anchors and ``devidXXXX`` table-row IDs;
- ordinary product tables with a ``Device PCI ID`` column.

Older 470/390/340 documents also use product tables and append older
legacy-driver lists after their own supported products.

All documents are stored as supportedchips<BRANCH>.html files.
"""

# SPDX-FileCopyrightText: Gábor Gyöngyösi <megvadulthangya@gmail.com>
# SPDX-License-Identifier: MIT

import logging
import os
import re
from html.parser import HTMLParser


_PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
_DATA_DIR = os.path.join(_PACKAGE_DIR, "data")

_DOCUMENT_RE = re.compile(
    r"^supportedchips(?P<branch>\d{3})\.html$",
    re.IGNORECASE,
)

_DOCUMENT_VERSION_RE = re.compile(
    r"\bfollow\s+the\s+link\s+for\s+the\s+"
    r"(?P<version>\d+(?:\.\d+){1,3})\s+driver\b",
    re.IGNORECASE,
)

_SECTION_RE = re.compile(
    r"^legacy_(\d+)(?:\.\d+)*\.xx$",
    re.IGNORECASE,
)

_ROW_RE = re.compile(
    r"^devid([0-9a-f]{4})(?:_[0-9a-f]{4}_[0-9a-f]{4})?$",
    re.IGNORECASE,
)

_PCI_ID_TOKEN_RE = re.compile(
    r"(?<![0-9a-f])(?:0x)?([0-9a-f]{4})(?![0-9a-f])",
    re.IGNORECASE,
)

_LEGACY_INTRO_RE = re.compile(
    r"below\s+are\s+the\s+legacy\s+gpus\s+that\s+are\s+no\s+longer\s+"
    r"supported\s+in\s+the\s+unified\s+driver"
    r"|the\s+\d{3}\.xx\s+driver\s+supports\s+the\s+following\s+set\s+of\s+gpus",
    re.IGNORECASE,
)

_CHIPS_595_FILE = os.path.join(
    _DATA_DIR,
    "supportedchips595.html",
)

_CHIPS_580_FILE = os.path.join(
    _DATA_DIR,
    "supportedchips580.html",
)

_CHIPS_470_FILE = os.path.join(
    _DATA_DIR,
    "supportedchips470.html",
)

_CHIPS_390_FILE = os.path.join(
    _DATA_DIR,
    "supportedchips390.html",
)

_CHIPS_340_FILE = os.path.join(
    _DATA_DIR,
    "supportedchips340.html",
)


def get_available_document_branches(data_dir=None):
    """Return all locally available NVIDIA document branch identifiers."""
    if data_dir is None:
        data_dir = _DATA_DIR

    if not os.path.isdir(data_dir):
        return []

    branches = set()

    try:
        filenames = os.listdir(data_dir)
    except OSError as exc:
        logging.warning(
            "supported_chips: cannot list document directory %s: %s",
            data_dir,
            exc,
        )
        return []

    for filename in filenames:
        match = _DOCUMENT_RE.fullmatch(filename)

        if match:
            branches.add(match.group("branch"))

    return sorted(
        branches,
        key=int,
        reverse=True,
    )


def get_primary_document_branch(data_dir=None):
    """Return the highest available primary modern driver branch.

    The 595 document is independently tracked and does not replace
    the primary Production Branch document.
    """
    branches = get_available_document_branches(data_dir)

    primary_branches = [
        branch
        for branch in branches
        if int(branch) >= 600
    ]

    if not primary_branches:
        return None

    return max(primary_branches, key=int)


def get_primary_document_path(data_dir=None):
    """Return the document path for the primary modern driver branch."""
    if data_dir is None:
        data_dir = _DATA_DIR

    branch = get_primary_document_branch(data_dir)

    if branch is None:
        branch = "620"

    return os.path.join(
        data_dir,
        "supportedchips%s.html" % branch,
    )


# Retain the historical private name for callers that still reference it.
_CHIPS_FILE = get_primary_document_path()


def _get_branch_document_path(branch, data_dir=None):
    """Return the document path for one numeric driver branch."""
    if data_dir is None:
        data_dir = _DATA_DIR

    return os.path.join(
        data_dir,
        "supportedchips%s.html" % branch,
    )


def get_document_path(branch, data_dir=None):
    """Return the NVIDIA supportedchips document path for a driver branch.

    ``latest`` and ``6xx`` resolve to the primary Production Branch document.
    Numeric branches resolve to their independently tracked documents.
    """
    value = str(branch).strip().lower()

    if value in ("latest", "6xx"):
        return get_primary_document_path(data_dir)

    if not re.fullmatch(r"\d{3}", value):
        raise ValueError(
            "Unsupported NVIDIA document branch: %s" % branch
        )

    return _get_branch_document_path(value, data_dir)


class _SupportedChipsHTMLParser(HTMLParser):
    """Collect modern document rows and the section active when each begins."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.current_branch = None
        self.current_row = None
        self.rows = []

    def handle_starttag(self, tag, attrs):
        attrs = {
            key.lower(): value
            for key, value in attrs
            if value is not None
        }

        if tag.lower() == "a":
            anchor = attrs.get("name") or attrs.get("id")

            if anchor:
                if anchor.lower() == "current":
                    self.current_branch = "current"
                else:
                    match = _SECTION_RE.match(anchor)

                    if match:
                        self.current_branch = match.group(1)

            return

        if tag.lower() == "tr":
            row_id = attrs.get("id", "")
            match = _ROW_RE.match(row_id)

            if match and self.current_branch:
                self.current_row = {
                    "device_id": match.group(1).lower(),
                    "branch": self.current_branch,
                    "text": [],
                }

    def handle_data(self, data):
        if self.current_row is not None and data.strip():
            self.current_row["text"].append(data.strip())

    def handle_endtag(self, tag):
        if tag.lower() == "tr" and self.current_row is not None:
            self.current_row["name_text"] = " ".join(
                self.current_row.pop("text")
            )
            self.rows.append(self.current_row)
            self.current_row = None

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)


class _LegacySupportedChipsHTMLParser(HTMLParser):
    """Read product tables before the embedded legacy-driver lists.

    This parser is used for both older NVIDIA documents and newer
    documents that use the Device PCI ID product-table format.
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_table = False
        self.in_row = False
        self.in_cell = False
        self.current_row_cells = None
        self.current_cell_parts = None
        self.table_device_id_column = None
        self.legacy_section_started = False
        self.text_probe = ""
        self.rows = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()

        if tag == "table":
            self.in_table = True
            self.table_device_id_column = None
            return

        if not self.in_table:
            return

        if tag == "tr":
            self.in_row = True
            self.current_row_cells = []
            self.current_cell_parts = None

        elif tag in ("td", "th") and self.in_row:
            self.in_cell = True
            self.current_cell_parts = []

    def handle_data(self, data):
        # NVIDIA's legacy-section introduction can be split across tags.
        self.text_probe = (
            self.text_probe + " " + data
        ).lower()[-600:]

        if _LEGACY_INTRO_RE.search(self.text_probe):
            self.legacy_section_started = True

        if self.in_cell and self.current_cell_parts is not None:
            self.current_cell_parts.append(data)

    def handle_endtag(self, tag):
        tag = tag.lower()

        if tag in ("td", "th") and self.in_cell:
            cell_text = " ".join(
                "".join(self.current_cell_parts or []).split()
            )
            self.current_row_cells.append(cell_text)
            self.current_cell_parts = None
            self.in_cell = False
            return

        if tag == "tr" and self.in_row:
            self._finish_row()
            self.current_row_cells = None
            self.current_cell_parts = None
            self.in_row = False
            self.in_cell = False
            return

        if tag == "table":
            self.in_table = False
            self.table_device_id_column = None

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def _finish_row(self):
        cells = self.current_row_cells or []

        normalized = [
            " ".join(cell.split()).lower()
            for cell in cells
        ]

        # NVIDIA can repeat the table header for each product family.
        # Identify the PCI column independently for every table.
        for index, cell in enumerate(normalized):
            if "device pci id" in cell:
                self.table_device_id_column = index
                return

        if (
            self.legacy_section_started
            or self.table_device_id_column is None
        ):
            return

        column = self.table_device_id_column

        if column >= len(cells):
            return

        # The PCI-ID cell may contain the device ID followed by subsystem
        # vendor/device IDs. Only the first token is the PCI device ID.
        matches = _PCI_ID_TOKEN_RE.findall(cells[column])

        if not matches:
            return

        name = cells[0] if cells else ""

        self.rows.append(
            {
                "device_id": matches[0].lower(),
                "name_text": name,
                "branch": None,
            }
        )


class _DocumentTextHTMLParser(HTMLParser):
    """Collect text from an NVIDIA HTML document."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        if data and data.strip():
            self.parts.append(data.strip())


def parse_document_version(content):
    """Extract the driver version referenced by an NVIDIA supportedchips page.

    NVIDIA's supportedchips documents identify their driver version in prose
    similar to:

        follow the link for the 580.196.11 driver

    The HTML may split this sentence across multiple elements, so the parser
    first collects the document text and then searches the normalized text.
    """
    if not isinstance(content, str) or not content.strip():
        raise ValueError(
            "NVIDIA supportedchips document is empty"
        )

    parser = _DocumentTextHTMLParser()

    try:
        parser.feed(content)
        parser.close()
    except Exception as exc:
        raise ValueError(
            "Could not parse NVIDIA supportedchips HTML: %s" % exc
        ) from exc

    document_text = " ".join(parser.parts)
    document_text = " ".join(document_text.split())

    versions = sorted(
        set(
            _DOCUMENT_VERSION_RE.findall(document_text)
        )
    )

    if not versions:
        raise ValueError(
            "Could not find the NVIDIA driver version in "
            "the supportedchips document"
        )

    if len(versions) > 1:
        raise ValueError(
            "Multiple NVIDIA driver versions found in "
            "the supportedchips document: %s"
            % ", ".join(versions)
        )

    return versions[0]


def parse_html(content):
    """Parse modern NVIDIA HTML and return row records, or None if empty."""
    if not isinstance(content, str) or not content.strip():
        return None

    parser = _SupportedChipsHTMLParser()

    try:
        parser.feed(content)
        parser.close()
    except Exception as exc:
        logging.warning(
            "supported_chips: HTML parsing failed: %s",
            exc,
        )
        return None

    return parser.rows or None


def parse_legacy_html(content):
    """Parse product-table HTML before any embedded legacy-driver lists."""
    if not isinstance(content, str) or not content.strip():
        return None

    parser = _LegacySupportedChipsHTMLParser()

    try:
        parser.feed(content)
        parser.close()
    except Exception as exc:
        logging.warning(
            "supported_chips: product-table parsing failed: %s",
            exc,
        )
        return None

    if not parser.legacy_section_started:
        logging.warning(
            "supported_chips: legacy-section boundary not found "
            "in product-table document"
        )
        return None

    return parser.rows or None


def _read_document(path, label):
    if not os.path.isfile(path):
        logging.debug(
            "supported_chips: %s document not found: %s",
            label,
            path,
        )
        return None

    try:
        with open(
            path,
            "r",
            encoding="utf-8",
            errors="replace",
        ) as stream:
            return stream.read()

    except OSError as exc:
        logging.warning(
            "supported_chips: cannot read %s document %s: %s",
            label,
            path,
            exc,
        )
        return None


def get_document_version(path):
    """Return the actual driver version referenced by a document.

    A missing file returns None. This is useful for source-tree unit tests
    where the downloaded NVIDIA HTML documents are deliberately absent.
    An existing but unreadable or unrecognized document raises ValueError.
    """
    if not os.path.isfile(path):
        logging.debug(
            "supported_chips: version document not found: %s",
            path,
        )
        return None

    content = _read_document(path, "version")

    if content is None:
        raise ValueError(
            "Could not read NVIDIA supportedchips document: %s" % path
        )

    try:
        return parse_document_version(content)
    except ValueError as exc:
        raise ValueError(
            "Could not determine NVIDIA driver version from %s: %s"
            % (path, exc)
        ) from exc


def parse_records(path=None):
    """Return modern parser records from a file, or None when unavailable."""
    if path is None:
        path = get_primary_document_path()

    content = _read_document(path, "modern")

    if content is None:
        return None

    rows = parse_html(content)

    if rows is None:
        logging.debug(
            "supported_chips: modern section format not detected in %s",
            path,
        )

    return rows


def parse_legacy_records(path):
    """Return product-table records, or None when unavailable."""
    content = _read_document(path, "product-table")

    if content is None:
        return None

    rows = parse_legacy_html(content)

    if rows is None:
        logging.warning(
            "supported_chips: no supported-device product tables found in %s",
            path,
        )

    return rows


def parse(path=None):
    """Parse a complete NVIDIA document as {PCI ID: branch}.

    Supports both:
    - section-based documents, where Current and legacy branches
      are explicitly identified;
    - product-table documents, where the primary supported-device
      list appears before the embedded legacy-driver lists.
    """
    rows = parse_records(path)

    if rows:
        result = {}

        for row in rows:
            device_id = row["device_id"]
            branch = row["branch"]

            # Preserve the existing precedence:
            # an explicit legacy row wins over a Current row.
            if device_id not in result or branch != "current":
                result[device_id] = branch

        return result or None

    if path is None:
        path = get_primary_document_path()

    table_rows = parse_legacy_records(path)

    if not table_rows:
        return None

    return {
        row["device_id"]: "current"
        for row in table_rows
    }


def parse_current(path=None):
    """Return IDs in a document's primary supported-device list.

    First try NVIDIA's section-based format. If it is not present,
    fall back to the product-table format used by the 620 and 595
    documents and by the older legacy documents.
    """
    if path is None:
        path = _CHIPS_580_FILE

    rows = parse_records(path)

    if rows:
        result = {
            row["device_id"]
            for row in rows
            if row["branch"] == "current"
        }

        if result:
            return result

    table_rows = parse_legacy_records(path)

    if not table_rows:
        return None

    return {
        row["device_id"]
        for row in table_rows
    } or None


def parse_legacy_supportedchips(path):
    """Return IDs from an older driver's own supported-device tables."""
    rows = parse_legacy_records(path)

    if not rows:
        return None

    return {
        row["device_id"]
        for row in rows
    } or None


def load_supported_driver_sets(data_dir=None):
    """Load every available branch document into independent device-ID sets.

    The document parser is selected by content format, not by the
    numeric driver branch. This allows future driver families to use
    either supportedchips document structure.
    """
    if data_dir is None:
        data_dir = _DATA_DIR

    result = {}

    for branch in get_available_document_branches(data_dir):
        path = _get_branch_document_path(
            branch,
            data_dir,
        )

        supported_ids = parse_current(path)

        if not supported_ids:
            logging.warning(
                "supported_chips: no valid supported-device IDs "
                "loaded for branch %s from %s",
                branch,
                path,
            )
            continue

        result[branch] = supported_ids

    return result


def _branch_from_path(path):
    """Extract the numeric branch identifier from a document filename."""
    if not path:
        return None

    match = _DOCUMENT_RE.fullmatch(
        os.path.basename(path)
    )

    if match:
        return match.group("branch")

    return None


def validate_documents(primary_path=None, legacy580_path=None):
    """Validate the primary modern and 580 NVIDIA documents."""
    if primary_path is None:
        primary_path = get_primary_document_path()

    primary = parse(primary_path)

    if not primary:
        raise ValueError(
            "Primary NVIDIA supportedchips document contains "
            "no parseable device rows: %s" % primary_path
        )

    # Both supportedchips document formats may contain only the
    # primary Current list. The legacy branches are validated using
    # their own independent documents below.
    if "current" not in set(primary.values()):
        raise ValueError(
            "Primary NVIDIA supportedchips document has no "
            "parseable Current GPU rows: %s" % primary_path
        )

    if legacy580_path is None:
        legacy580_path = _CHIPS_580_FILE

    current580 = parse_current(legacy580_path)

    if not current580:
        raise ValueError(
            "supportedchips580.html has no parseable Current GPU rows"
        )

    primary_branch = _branch_from_path(primary_path) or "unknown"

    logging.info(
        "supported_chips: validated primary branch %s "
        "(%d device IDs) and 580 Current IDs (%d)",
        primary_branch,
        len(primary),
        len(current580),
    )

    return primary, current580


def validate_all_documents(
    primary_path=None,
    legacy580_path=None,
    legacy470_path=None,
    legacy390_path=None,
    legacy340_path=None,
    legacy595_path=None,
):
    """Validate all required NVIDIA sources and return per-branch ID sets."""
    primary, current580 = validate_documents(
        primary_path,
        legacy580_path,
    )

    if primary_path is None:
        primary_path = get_primary_document_path()

    primary_branch = _branch_from_path(primary_path)

    if primary_branch is None:
        primary_branch = get_primary_document_branch() or "620"

    result = {
        primary_branch: {
            device_id
            for device_id, branch in primary.items()
            if branch == "current"
        },
        "580": current580,
    }

    legacy_paths = {
        "470": legacy470_path or _CHIPS_470_FILE,
        "390": legacy390_path or _CHIPS_390_FILE,
        "340": legacy340_path or _CHIPS_340_FILE,
    }

    for branch, path in legacy_paths.items():
        supported_ids = parse_legacy_supportedchips(path)

        if not supported_ids:
            raise ValueError(
                "supportedchips%s.html contains no validated "
                "%s driver device IDs"
                % (branch, branch)
            )

        result[branch] = supported_ids

    # The 595 document is independently tracked.
    # It is mandatory when explicitly supplied by the build process.
    if legacy595_path is not None or os.path.isfile(_CHIPS_595_FILE):
        path = legacy595_path or _CHIPS_595_FILE
        supported595 = parse_current(path)

        if not supported595:
            raise ValueError(
                "supportedchips595.html has no parseable "
                "Current GPU rows"
            )

        result["595"] = supported595

    logging.info(
        "supported_chips: validated per-driver sets: %s",
        ", ".join(
            "%s=%d" % (branch, len(ids))
            for branch, ids in sorted(
                result.items(),
                key=lambda item: int(item[0]),
                reverse=True,
            )
        ),
    )

    return result


# Load documents at import time. The PKGBUILD downloads and packages
# the selected primary branch plus 595/580/470/390/340 documents.
SUPPORTED_CHIPS_PRIMARY_BRANCH = get_primary_document_branch()
SUPPORTED_CHIPS = parse(get_primary_document_path())

SUPPORTED_CHIPS_BY_DRIVER = load_supported_driver_sets()

SUPPORTED_CHIPS_PRIMARY_CURRENT = (
    SUPPORTED_CHIPS_BY_DRIVER.get(
        SUPPORTED_CHIPS_PRIMARY_BRANCH
    )
    if SUPPORTED_CHIPS_PRIMARY_BRANCH
    else None
)

# Compatibility aliases retained for existing Device/recommendation code.
SUPPORTED_CHIPS_6XX = SUPPORTED_CHIPS_PRIMARY_CURRENT
SUPPORTED_CHIPS_580 = SUPPORTED_CHIPS_BY_DRIVER.get("580")
SUPPORTED_CHIPS_595 = SUPPORTED_CHIPS_BY_DRIVER.get("595")
SUPPORTED_CHIPS_580_CURRENT = SUPPORTED_CHIPS_580
SUPPORTED_CHIPS_470 = SUPPORTED_CHIPS_BY_DRIVER.get("470")
SUPPORTED_CHIPS_390 = SUPPORTED_CHIPS_BY_DRIVER.get("390")
SUPPORTED_CHIPS_340 = SUPPORTED_CHIPS_BY_DRIVER.get("340")


if __name__ == "__main__":
    import sys
    from collections import Counter

    target = (
        sys.argv[1]
        if len(sys.argv) > 1
        else get_primary_document_path()
    )

    logging.basicConfig(level=logging.INFO)

    data = parse(target)

    if data is None:
        print("Parser returned no device entries")
        raise SystemExit(1)

    counts = Counter(data.values())

    print("Document: %s" % target)
    print("Total unique device IDs: %d" % len(data))

    for branch, count in sorted(
        counts.items(),
        key=lambda item: (
            item[0] == "current",
            -int(item[0]) if item[0].isdigit() else 0,
        ),
    ):
        print("  %-8s %d entries" % (branch, count))

    print("")
    print("Available driver documents:")

    for branch in get_available_document_branches():
        print("  %s" % branch)
