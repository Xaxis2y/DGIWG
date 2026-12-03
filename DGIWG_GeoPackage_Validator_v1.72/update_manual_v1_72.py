# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026 Eui Soo SON
"""Update the DOCX user manual from the v1.71 layout to v1.72.   (update_manual v0.4)

Maintainer-only tool (python-docx). Run once on the v1.71 manual after it has
been copied and renamed to DGIWG_GeoPackage_Validator_User_Manual_v1.72.docx.
Paragraphs are located by their text, so the script stops with an error
instead of overwriting the wrong paragraph if the layout changes.
"""
from pathlib import Path

from docx import Document


ROOT = Path(__file__).resolve().parent
DOCX = ROOT / "DGIWG_GeoPackage_Validator_User_Manual_v1.72.docx"

# Historical v1.70 statements (the v1.69 audit fixes) keep their version; only
# the current-version wording changes.
REPLACEMENTS = (
    ("Version 1.71", "Version 1.72"),
    ("version 1.71", "version 1.72"),
    ("v1_71", "v1_72"),
    ("Validator_v1.71", "Validator_v1.72"),
    ("Manual_v1.71", "Manual_v1.72"),
    ("v1.71 is a production-hardening", "v1.72 is a production-hardening"),
    ("v1.71 evaluates the 37 requirement areas", "v1.72 evaluates the 37 requirement areas"),
    ("operational boundary for v1.71", "operational boundary for v1.72"),
    ("v1.71 is suitable for controlled", "v1.72 is suitable for controlled"),
    ("8. v1.71 release-candidate changes", "8. v1.72 release-candidate changes"),
    ("12. v1.71 verification status", "12. v1.72 verification status"),
    ("Automated v1.71 scope", "Automated v1.72 scope"),
    ("What v1.71 checks", "What v1.72 checks"),
    ("How v1.71 uses it", "How v1.72 uses it"),
)


def replace_in_paragraph(paragraph, replacements):
    for run in paragraph.runs:
        for old, new in replacements:
            if old in run.text:
                run.text = run.text.replace(old, new)


def all_paragraphs(document):
    for paragraph in document.paragraphs:
        yield paragraph
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    yield paragraph
    for section in document.sections:
        for part in (section.header, section.first_page_header,
                     section.even_page_header, section.footer,
                     section.first_page_footer, section.even_page_footer):
            for paragraph in part.paragraphs:
                yield paragraph
            for table in part.tables:
                for row in table.rows:
                    for cell in row.cells:
                        for paragraph in cell.paragraphs:
                            yield paragraph


def find_paragraph(document, startswith):
    hits = [p for p in document.paragraphs if p.text.strip().startswith(startswith)]
    if len(hits) != 1:
        raise SystemExit(f"layout changed: {len(hits)} paragraph(s) start with {startswith!r}")
    return hits[0]


def main():
    document = Document(DOCX)
    for paragraph in all_paragraphs(document):
        replace_in_paragraph(paragraph, REPLACEMENTS)

    find_paragraph(document, "v1.72 is a production-hardening release candidate").text = (
        "v1.72 is a production-hardening release candidate, not a certification. It carries "
        "the v1.70 validation logic unchanged (the fixes for the v1.69 cold audit). v1.71 fixed "
        "two test-harness defects; v1.72 makes the build wait for, and retry, the EXE smoke test "
        "when OneDrive or antivirus still locks the freshly built EXE. Production release remains "
        "NO-GO until the build record says PASS and the P1 external and real-data gates pass.")

    find_paragraph(document, "On Windows (Python 3.11.18, dedicated dgiwg environment)").text = (
        "On Windows (Python 3.11.18, dedicated dgiwg environment) v1.71 passed 186/186 source "
        "assertions, 0 of 6 v1.69 and 0 of 11 v1.67 audit cases, and .py/.exe parity (M-7 NOT "
        "SEEN). Its build record failed only at the EXE --version smoke test because the freshly "
        "written EXE was still locked in the OneDrive folder. Before the v1.72 release candidate "
        "is accepted: build_v1_72.py ends with status PASS and a ZIP containing the EXE, and "
        "audit_repro_v1_72.py with --exe reports 0 of 11 and M-7 NOT SEEN with no NOT RUN line. "
        "The production decision remains NO-GO pending real QGIS/GDAL/ArcGIS/DGIWG product "
        "corpora, official OGC/DGIWG ATS artifacts, and large-scale performance and security runs.")

    changes = document.tables[25]
    row = changes.add_row()
    row.cells[0].text = "Build (v1.72)"
    row.cells[1].text = ("EXE smoke tests wait for a stable, readable EXE and retry only the "
                         "PyInstaller 'failed to open archive file' error (up to 5 attempts, "
                         "logged). No validation-logic change.")
    document.tables[26].rows[0].cells[0].text = (
        "The v1.71 source tree remains unchanged. v1.72 is maintained in a separate "
        "release-candidate folder and ZIP so the audit trail is preserved.")

    document.core_properties.title = "DGIWG GeoPackage Validator v1.72 User Manual"
    document.core_properties.subject = "Production-hardening release candidate"
    document.core_properties.comments = (
        "SPDX-License-Identifier: GPL-2.0-or-later; Copyright (c) 2026 Eui Soo SON"
    )
    document.save(DOCX)
    print(f"updated {DOCX.name}")


if __name__ == "__main__":
    main()
