"""Enriched HTML and JSON reports for the read-only MHWD NVIDIA ID audit."""

# SPDX-FileCopyrightText: Gábor Gyöngyösi <megvadulthangya@gmail.com>
# SPDX-License-Identifier: MIT

from collections import defaultdict
from datetime import datetime, timezone
import html
import json
import os

from . import supported_chips


_REPORT_SCHEMA_VERSION = 1


def _default_data_dir():
    return os.path.join(
        os.path.dirname(os.path.abspath(supported_chips.__file__)),
        "data",
    )


def _catalog_records(path, document_branch, include_legacy_sections=False):
    """Return (driver_branch, row) pairs for the diagnostic device catalog.

    The latest Production Branch document is parsed in full, including its
    embedded legacy sections. Other documents contribute only their own
    primary supported-device lists.

    This function is exclusively for diagnostics. ID generation continues
    to use supported_chips.parse_current() and
    supported_chips.parse_legacy_supportedchips().
    """
    rows = supported_chips.parse_records(path)

    if rows:
        if include_legacy_sections:
            result = []

            for row in rows:
                section_branch = row.get("branch")

                if section_branch == "current":
                    target_branch = str(document_branch)

                elif (
                    isinstance(section_branch, str)
                    and section_branch.isdigit()
                ):
                    target_branch = section_branch

                else:
                    continue

                result.append((target_branch, row))

            if result:
                return result

        else:
            current_rows = [
                row for row in rows
                if row.get("branch") == "current"
            ]

            if current_rows:
                return [
                    (str(document_branch), row)
                    for row in current_rows
                ]

    # Product-table documents, including the independent 470/390/340
    # documents, do not necessarily use section anchors.
    table_rows = supported_chips.parse_legacy_records(path) or []

    return [
        (str(document_branch), row)
        for row in table_rows
    ]


def _branch_sort_key(branch):
    try:
        return int(branch)
    except (TypeError, ValueError):
        return -1


def build_document_catalog(data_dir=None):
    """Build {branch: {device_id: [names]}} from NVIDIA HTML documents.

    The latest Production Branch document contributes all of its parsed
    Current and legacy sections. Independently packaged branch documents
    contribute their own primary supported-device lists.

    This broader catalog is used only by the diagnostic report. It does not
    change the narrower device sets used when generating MHWD .ids files.
    """
    if data_dir is None:
        data_dir = _default_data_dir()

    data_dir = os.path.abspath(os.path.expanduser(data_dir))
    catalog = defaultdict(lambda: defaultdict(set))
    warnings = []

    primary_branch = (
        supported_chips.get_primary_document_branch(data_dir)
        or "620"
    )

    document_branches = (
        supported_chips.get_available_document_branches(data_dir)
    )

    for document_branch in document_branches:
        path = os.path.join(
            data_dir,
            "supportedchips%s.html" % document_branch,
        )

        include_legacy_sections = (
            str(document_branch) == str(primary_branch)
        )

        try:
            rows = _catalog_records(
                path,
                document_branch,
                include_legacy_sections=include_legacy_sections,
            )
        except (OSError, ValueError) as exc:
            warnings.append(
                "Could not parse NVIDIA %s document: %s"
                % (document_branch, exc)
            )
            continue

        if not rows:
            warnings.append(
                "No NVIDIA device entries were parsed from %s" % path
            )
            continue

        unnamed_ids = set()

        for target_branch, row in rows:
            device_id = str(
                row.get("device_id", "")
            ).strip().lower()

            if device_id.startswith("0x"):
                device_id = device_id[2:]

            if len(device_id) != 4:
                continue

            # Retain IDs even when the HTML row does not contain a readable
            # product name. Their branch membership is still useful.
            name = " ".join(
                str(row.get("name_text", "")).split()
            )

            catalog[target_branch][device_id]

            if name:
                catalog[target_branch][device_id].add(name)
            else:
                unnamed_ids.add(device_id)

        if unnamed_ids:
            warnings.append(
                "%d device ID(s) in %s have no parsed product name"
                % (len(unnamed_ids), path)
            )

    normalized_catalog = {}

    for branch in sorted(
        catalog,
        key=_branch_sort_key,
        reverse=True,
    ):
        normalized_catalog[branch] = {
            device_id: sorted(names, key=str.casefold)
            for device_id, names in catalog[branch].items()
        }

    return normalized_catalog, warnings


def _primary_document_branch(data_dir=None):
    return (
        supported_chips.get_primary_document_branch(data_dir)
        or "620"
    )


def _branch_for_ids_file(branch, data_dir=None):
    if branch == "latest":
        return _primary_document_branch(data_dir)
    return str(branch)


def _build_device_index(catalog):
    """Return per-ID names and every documented compatible branch."""
    index = {}

    for branch, devices in catalog.items():
        for device_id, names in devices.items():
            entry = index.setdefault(
                device_id,
                {"names": set(), "documented_branches": set()},
            )
            entry["names"].update(names)
            entry["documented_branches"].add(branch)

    return index


def build_report_data(reports, ids_dir=None, data_dir=None):
    """Add device names and cross-branch classification to audit results."""
    catalog, catalog_warnings = build_document_catalog(data_dir)
    device_index = _build_device_index(catalog)

    enriched_reports = []

    for original in reports:
        report = dict(original)
        branch = str(report.get("branch", ""))

        document_branch = _branch_for_ids_file(
            branch,
            data_dir,
        )
        branch_devices = catalog.get(document_branch, {})

        missing_devices = []

        for device_id in report.get("missing_ids", []):
            names = branch_devices.get(device_id, [])
            index_entry = device_index.get(device_id, {})

            missing_devices.append(
                {
                    "device_id": device_id,
                    "names": list(names),
                    "documented_branches": sorted(
                        index_entry.get("documented_branches", ()),
                        key=_branch_sort_key,
                        reverse=True,
                    ),
                }
            )

        misplaced_devices = []
        unknown_ids = []

        for device_id in report.get("undocumented_ids", []):
            index_entry = device_index.get(device_id)

            if index_entry:
                branches = sorted(
                    index_entry["documented_branches"],
                    key=_branch_sort_key,
                    reverse=True,
                )

                misplaced_devices.append(
                    {
                        "device_id": device_id,
                        "names": sorted(
                            index_entry["names"],
                            key=str.casefold,
                        ),
                        "documented_branches": branches,
                    }
                )

            else:
                unknown_ids.append(device_id)

        report.update(
            {
                "document_branch": document_branch,
                "missing_devices": missing_devices,
                "misplaced_devices": misplaced_devices,
                "unknown_ids": unknown_ids,
            }
        )

        enriched_reports.append(report)

    summary = {
        "files_checked": len(enriched_reports),
        "files_with_errors": sum(
            1 for report in enriched_reports if "error" in report
        ),
        "files_matching": sum(
            1 for report in enriched_reports
            if "error" not in report and report.get("matches", False)
        ),
        "missing_ids": sum(
            len(report.get("missing_ids", []))
            for report in enriched_reports
        ),
        "misplaced_ids": sum(
            len(report.get("misplaced_devices", []))
            for report in enriched_reports
        ),
        "unknown_ids": sum(
            len(report.get("unknown_ids", []))
            for report in enriched_reports
        ),
        "duplicate_ids": sum(
            len(report.get("duplicate_ids", []))
            for report in enriched_reports
        ),
        "invalid_tokens": sum(
            len(report.get("invalid_tokens", []))
            for report in enriched_reports
        ),
    }

    return {
        "schema_version": _REPORT_SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        ),
        "ids_directory": os.path.abspath(
            os.path.expanduser(ids_dir or "/var/lib/mhwd/ids/pci")
        ),
        "summary": summary,
        "catalog_warnings": catalog_warnings,
        "reports": enriched_reports,
    }


def _escape(value):
    return html.escape(str(value), quote=True)


def _format_names(names):
    if not names:
        return "Name unavailable in parsed NVIDIA HTML"
    return ", ".join(names)


def _format_branches(branches):
    return ", ".join(branches) if branches else "Not found"


def _render_device_table(items, columns):
    if not items:
        return '<p class="empty">None</p>'

    headings = "".join(
        "<th>%s</th>" % _escape(heading)
        for heading, _ in columns
    )

    rows = []

    for item in items:
        cells = []

        for _, key in columns:
            value = item.get(key, "")

            if key == "names":
                value = _format_names(value)

            elif key == "documented_branches":
                value = _format_branches(value)

            cells.append("<td>%s</td>" % _escape(value))

        rows.append("<tr>%s</tr>" % "".join(cells))

    return (
        '<div class="table-wrap"><table><thead><tr>%s</tr></thead>'
        "<tbody>%s</tbody></table></div>"
        % (headings, "".join(rows))
    )


def render_html_report(data):
    """Render a self-contained HTML report; source-derived text is escaped."""
    summary = data["summary"]

    summary_labels = (
        ("Files checked", "files_checked"),
        ("Matching files", "files_matching"),
        ("Files with errors", "files_with_errors"),
        ("Missing IDs", "missing_ids"),
        ("IDs in another branch", "misplaced_ids"),
        ("Undocumented IDs", "unknown_ids"),
        ("Duplicates", "duplicate_ids"),
        ("Invalid entries", "invalid_tokens"),
    )

    summary_cards = "".join(
        '<div class="metric"><span>%s</span><strong>%s</strong></div>'
        % (_escape(label), _escape(summary[key]))
        for label, key in summary_labels
    )

    sections = []
    overview_rows = []

    for report in data["reports"]:
        branch = str(report.get("branch", "unknown"))
        document_branch = str(report.get("document_branch", "unknown"))

        if branch == "latest":
            branch_label = (
                "Latest production branch (%s)" % document_branch
            )
        else:
            branch_label = "NVIDIA %s branch" % branch

        if "error" in report:
            status = "ERROR"
            status_class = "error"

        elif report.get("matches"):
            status = "MATCH"
            status_class = "ok"

        else:
            status = "REVIEW"
            status_class = "review"

        overview_rows.append(
            "<tr><td>%s</td><td>%s</td>"
            "<td><span class=\"pill %s\">%s</span></td>"
            "<td>%s</td><td>%s</td><td>%s</td></tr>"
            % (
                _escape(report.get("filename", "")),
                _escape(branch_label),
                status_class,
                status,
                _escape(report.get("listed_count", "—")),
                _escape(report.get("documented_count", "—")),
                _escape(report.get("error", "")),
            )
        )

        detail_parts = [
            '<section class="file-card">',
            "<h2>%s <small>%s</small></h2>"
            % (
                _escape(report.get("filename", "")),
                _escape(branch_label),
            ),
        ]

        if "error" in report:
            detail_parts.append(
                '<p class="alert error-text">%s</p>'
                % _escape(report["error"])
            )

        else:
            detail_parts.append(
                '<p class="meta">%s listed IDs · %s documented IDs</p>'
                % (
                    _escape(report.get("listed_count", 0)),
                    _escape(report.get("documented_count", 0)),
                )
            )

            detail_parts.extend(
                [
                    "<h3>Documented devices missing from this .ids file</h3>",
                    _render_device_table(
                        report.get("missing_devices", []),
                        (
                            ("PCI Device ID", "device_id"),
                            ("NVIDIA device name", "names"),
                            ("Documented branch(es)", "documented_branches"),
                        ),
                    ),
                    "<h3>IDs present here but documented under another branch</h3>",
                    _render_device_table(
                        report.get("misplaced_devices", []),
                        (
                            ("PCI Device ID", "device_id"),
                            ("NVIDIA device name", "names"),
                            ("Documented branch(es)", "documented_branches"),
                        ),
                    ),
                    "<h3>IDs not found in any available NVIDIA document</h3>",
                ]
            )

            unknown_ids = report.get("unknown_ids", [])

            if unknown_ids:
                detail_parts.append(
                    '<p class="id-list">%s</p>'
                    % _escape(", ".join(unknown_ids))
                )
            else:
                detail_parts.append(
                    '<p class="empty">None</p>'
                )

            detail_parts.append("<h3>Duplicate IDs</h3>")
            detail_parts.append(
                '<p class="id-list">%s</p>'
                % _escape(
                    ", ".join(report.get("duplicate_ids", [])) or "None"
                )
            )

            detail_parts.append("<h3>Unrecognized entries</h3>")
            detail_parts.append(
                '<p class="id-list">%s</p>'
                % _escape(
                    ", ".join(report.get("invalid_tokens", [])) or "None"
                )
            )

        detail_parts.append("</section>")
        sections.append("".join(detail_parts))

    if overview_rows:
        overview = (
            '<div class="table-wrap"><table><thead><tr>'
            "<th>.ids file</th><th>Document branch</th><th>Status</th>"
            "<th>Listed</th><th>Documented</th><th>Error</th>"
            "</tr></thead><tbody>%s</tbody></table></div>"
            % "".join(overview_rows)
        )

    else:
        overview = (
            '<p class="empty">No NVIDIA .ids files were checked.</p>'
        )

    warnings = ""

    if data.get("catalog_warnings"):
        warnings = (
            '<section class="warning"><h2>Documentation parsing warnings</h2>'
            "<ul>%s</ul></section>"
            % "".join(
                "<li>%s</li>" % _escape(warning)
                for warning in data["catalog_warnings"]
            )
        )

    return """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MHWD NVIDIA .ids audit</title>
<style>
:root { color-scheme: light dark; font-family: system-ui, sans-serif; }
body { margin: 0; padding: 2rem; background: Canvas; color: CanvasText; }
main { max-width: 1200px; margin: 0 auto; }
h1 { margin-bottom: .35rem; }
.meta, .subtitle, small { color: GrayText; }
.subtitle { margin-top: 0; }
.metrics { display: grid; grid-template-columns: repeat(auto-fit,minmax(130px,1fr)); gap: .75rem; margin: 1.5rem 0; }
.metric, .file-card, .warning { border: 1px solid color-mix(in srgb, CanvasText 18%%, transparent); border-radius: .7rem; padding: 1rem; }
.metric span, .metric strong { display: block; }
.metric span { color: GrayText; font-size: .85rem; }
.metric strong { font-size: 1.7rem; margin-top: .2rem; }
.table-wrap { overflow-x: auto; margin: .75rem 0 1.25rem; }
table { width: 100%%; border-collapse: collapse; font-size: .92rem; }
th, td { padding: .65rem .75rem; border-bottom: 1px solid color-mix(in srgb, CanvasText 14%%, transparent); text-align: left; vertical-align: top; }
th { background: color-mix(in srgb, CanvasText 7%%, Canvas); }
.file-card { margin: 1.25rem 0; }
.file-card h2 { margin-top: 0; }
.file-card h2 small { font-size: .8rem; font-weight: normal; }
h3 { margin: 1.25rem 0 .4rem; font-size: 1rem; }
.pill { display: inline-block; border-radius: 999px; padding: .18rem .55rem; font-size: .76rem; font-weight: 700; }
.ok { background: #d7f3df; color: #155c2b; }
.review { background: #fff0c2; color: #704b00; }
.error { background: #ffdddd; color: #8e1717; }
.error-text { color: #b42318; }
.alert, .warning { padding: .8rem 1rem; border-radius: .5rem; }
.warning { margin: 1rem 0; }
.id-list { overflow-wrap: anywhere; font-family: ui-monospace, monospace; }
.empty { color: GrayText; font-style: italic; }
footer { margin-top: 2rem; color: GrayText; font-size: .85rem; }
@media (max-width: 600px) { body { padding: 1rem; } }
</style>
</head>
<body><main>
<h1>MHWD NVIDIA .ids audit</h1>
<p class="subtitle">Read-only comparison against the packaged NVIDIA supportedchips HTML documents.</p>
<p class="meta">Generated: %s · IDs directory: %s</p>
<div class="metrics">%s</div>
<h2>Overview</h2>
%s
%s
<h2>Per-file diagnostics</h2>
%s
<footer>This report does not modify any MHWD .ids file or NVIDIA source document.</footer>
</main></body></html>
""" % (
        _escape(data.get("generated_at", "")),
        _escape(data.get("ids_directory", "")),
        summary_cards,
        overview,
        warnings,
        "".join(sections),
    )


def _resolve_output_paths(html_path):
    if not html_path:
        raise ValueError("An HTML report path is required")

    path = os.path.abspath(os.path.expanduser(str(html_path)))
    _, extension = os.path.splitext(path)

    if not extension:
        path = path + ".html"

    elif extension.lower() != ".html":
        raise ValueError("--report must name an .html file")

    json_path = os.path.splitext(path)[0] + ".json"

    return path, json_path


def write_check_report(reports, ids_dir=None, html_path=None, data_dir=None):
    """Write the enriched HTML report and its adjacent machine-readable JSON."""
    html_path, json_path = _resolve_output_paths(html_path)

    report_data = build_report_data(
        reports,
        ids_dir=ids_dir,
        data_dir=data_dir,
    )

    output_dir = os.path.dirname(html_path)
    os.makedirs(output_dir, exist_ok=True)

    with open(html_path, "w", encoding="utf-8") as stream:
        stream.write(render_html_report(report_data))
        stream.write("\n")

    with open(json_path, "w", encoding="utf-8") as stream:
        json.dump(
            report_data,
            stream,
            ensure_ascii=False,
            indent=2,
        )
        stream.write("\n")

    return html_path, json_path
