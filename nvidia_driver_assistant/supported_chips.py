"""Parsers for NVIDIA supportedchips.html documents across driver generations.

Modern NVIDIA driver documents use section anchors and ``devidXXXX``
table-row IDs. Older 470/390/340 documents use ordinary HTML tables
with a ``Device PCI ID`` column.

Driver documents are stored as supportedchips<BRANCH>.html files.
The primary modern driver document is discovered by its numeric
branch identifier, allowing future driver families such as 700.xx.
"""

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

_LEGACY_TABLE_BRANCHES = {"340", "390", "470"}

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

    The 595 document is an independently tracked alternative branch.
    It must not replace the primary Production Branch document.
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
    """Return the document path for the primary modern driver branch.

    The 620 filename is the source-tree fallback when no documents have
    been downloaded yet. The installed package selects the actual
    primary branch from the documents present in its data directory.
    """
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
# The path now resolves to the explicitly named primary branch document.
_CHIPS_FILE = get_primary_document_path()


def _get_branch_document_path(branch, data_dir=None):
    """Return the document path for one numeric driver branch."""
    if data_dir is None:
        data_dir = _DATA_DIR

    return os.path.join(
        data_dir,
        "supportedchips%s.html" % branch,
    )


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
    """Read old-style Device PCI ID tables before embedded legacy lists."""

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
    """Parse older NVIDIA tables, excluding later embedded legacy lists."""
    if not isinstance(content, str) or not content.strip():
        return None

    parser = _LegacySupportedChipsHTMLParser()

    try:
        parser.feed(content)
        parser.close()
    except Exception as exc:
        logging.warning(
            "supported_chips: legacy HTML parsing failed: %s",
            exc,
        )
        return None

    if not parser.legacy_section_started:
        logging.warning(
            "supported_chips: legacy section boundary not found "
            "in older NVIDIA document"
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


def parse_records(path=None):
    """Return modern parser records from a file, or None when unavailable."""
    if path is None:
        path = get_primary_document_path()

    content = _read_document(path, "modern")

    if content is None:
        return None

    rows = parse_html(content)

    if rows is None:
        logging.warning(
            "supported_chips: no device rows found in %s",
            path,
        )

    return rows


def parse_legacy_records(path):
    """Return old-style table records, or None when unavailable."""
    content = _read_document(path, "legacy")

    if content is None:
        return None

    rows = parse_legacy_html(content)

    if rows is None:
        logging.warning(
            "supported_chips: no supported-device tables found in %s",
            path,
        )

    return rows


def parse(path=None):
    """Parse a modern document as {PCI ID: branch}.

    If a device ID occurs in both Current and a legacy section,
    the legacy section wins.
    """
    rows = parse_records(path)

    if not rows:
        return None

    result = {}

    for row in rows:
        device_id = row["device_id"]
        branch = row["branch"]

        if device_id not in result or branch != "current":
            result[device_id] = branch

    return result or None


def parse_current(path=None):
    """Return IDs in a modern document's Current table only."""
    if path is None:
        path = _CHIPS_580_FILE

    rows = parse_records(path)

    if not rows:
        return None

    result = {
        row["device_id"]
        for row in rows
        if row["branch"] == "current"
    }

    return result or None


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

    Old 340/390/470 documents use the legacy table parser.
    580 and newer documents use the modern Current-table parser.
    """
    if data_dir is None:
        data_dir = _DATA_DIR

    result = {}

    for branch in get_available_document_branches(data_dir):
        path = _get_branch_document_path(
            branch,
            data_dir,
        )

        if branch in _LEGACY_TABLE_BRANCHES:
            supported_ids = parse_legacy_supportedchips(path)
        else:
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

    branches = set(primary.values())

    if "current" not in branches:
        raise ValueError(
            "Primary NVIDIA supportedchips document has no "
            "parseable Current GPU rows: %s" % primary_path
        )

    if not any(branch != "current" for branch in branches):
        raise ValueError(
            "Primary NVIDIA supportedchips document has no "
            "parseable legacy GPU rows: %s" % primary_path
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
        "(%d device IDs, %d sections) and 580 Current IDs (%d)",
        primary_branch,
        len(primary),
        len(branches),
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

    # The 595 document is mandatory during package validation.
    # It remains optional for older source-tree callers that do not
    # provide it and do not have it in the package data directory.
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
