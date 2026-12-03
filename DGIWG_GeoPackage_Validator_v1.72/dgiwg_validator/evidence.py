# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026 Eui Soo SON
"""Integrity-bound external conformance evidence for validator v1.72.

The validator cannot execute the official OGC CITE, DGIWG DMF, or OGC
17-066r2 test suites itself. Schema version 2 therefore accepts only a named
suite, a reviewer-attested result, and a local immutable result artifact whose
SHA-256 is verified. Evidence is also bound to the exact GeoPackage. It can
never override a native FAIL or ERROR.

v1.70 (audit B-2): v1.69 hashed the artifact but never read it, so a free-text
file was enough to reach the top CONFORMANT verdict.  The artifact is now
inspected:

  * OGC_GPKG_1_4 and OGC_17_066R2 artifacts must be an OGC TEAM Engine result,
    either TestNG XML (``<testng-results ...>``) or W3C EARL RDF/XML.  Anything
    else is rejected.  A PASS entry is rejected when the artifact records any
    failed test, or no passed test at all.  Such an entry is "machine-checked".
  * DGIWG_DMF has no single published result format, so its artifact cannot
    be machine-checked.  It is still accepted, but marked "attested".

Machine-checking confirms that the artifact is a well-formed suite result with
zero failures.  It is not a digital signature: a deliberately forged XML file
is not detected.  The verdict therefore says "ATTESTED" whenever any applied
row rests on an artifact that could not be machine-checked.
"""
import fnmatch
import hashlib
import json
import os
from pathlib import Path
from xml.etree import ElementTree as ET

SCHEMA_ID = "dgiwg-evidence/2"
_VALID_RESULTS = {"PASS", "FAIL"}
SUITES = {
    "OGC_GPKG_1_4": frozenset({1, 2}),
    "DGIWG_DMF": frozenset({18}),
    "OGC_17_066R2": frozenset({33}),
}
# (v1.70) suites whose artifact must be a TEAM Engine TestNG / EARL result
MACHINE_CHECKED_SUITES = frozenset({"OGC_GPKG_1_4", "OGC_17_066R2"})
EVIDENCE_REQS = frozenset().union(*SUITES.values())
_CLOSABLE_REASONS = {"EXTERNAL_EVIDENCE", "EVIDENCE_MISSING"}
_MAX_ARTIFACT_BYTES = 200 * 1024 * 1024
_EARL_NS = "http://www.w3.org/ns/earl#"
_RDF_RESOURCE = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}resource"


class EvidenceError(ValueError):
    """Raised when an evidence manifest is invalid or cannot be trusted."""


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _require_sha256(value, label):
    digest = str(value or "").strip().lower()
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise EvidenceError(f"{label} must be a 64-character SHA-256 hex digest")
    return digest


def _local(tag):
    return str(tag).rsplit("}", 1)[-1]


def _int_attr(element, name):
    try:
        return int(str(element.get(name, "")).strip())
    except ValueError:
        return None


def inspect_artifact(path):
    """(v1.70) Parse a TEAM Engine result artifact.

    Returns a dict ``{"format", "passed", "failed", "skipped", "total"}`` for a
    recognised TestNG or EARL document, or ``None`` when the file is not one.
    The parser refuses DTDs and entity declarations, so a hostile artifact
    cannot expand entities.
    """
    try:
        if os.path.getsize(path) > _MAX_ARTIFACT_BYTES:
            return None
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError:
        return None
    head = raw[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in raw.lower():
        return None
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return None

    if _local(root.tag) == "testng-results":
        total = _int_attr(root, "total")
        passed = _int_attr(root, "passed")
        failed = _int_attr(root, "failed")
        skipped = _int_attr(root, "skipped") or 0
        # Fall back to counting <test-method status="..."> when the root
        # attributes are absent (older TestNG reporters).
        if None in (passed, failed):
            statuses = [str(el.get("status", "")).upper() for el in root.iter()
                        if _local(el.tag) == "test-method"
                        and str(el.get("is-config", "false")).lower() != "true"]
            passed = statuses.count("PASS")
            failed = statuses.count("FAIL")
            skipped = statuses.count("SKIP")
            total = len(statuses)
        if total is None:
            total = passed + failed + skipped
        return {"format": "TestNG", "passed": passed, "failed": failed,
                "skipped": skipped, "total": total}

    if _local(root.tag) == "RDF":
        passed = failed = skipped = 0
        for el in root.iter():
            if _local(el.tag) != "outcome":
                continue
            value = el.get(_RDF_RESOURCE) or (el.text or "")
            value = value.strip()
            name = value[len(_EARL_NS):] if value.startswith(_EARL_NS) else value.rsplit("#", 1)[-1]
            name = name.lower()
            if name == "passed":
                passed += 1
            elif name == "failed":
                failed += 1
            elif name in ("untested", "inapplicable", "cantell", "skipped"):
                skipped += 1
        if passed or failed or skipped:
            return {"format": "EARL", "passed": passed, "failed": failed,
                    "skipped": skipped, "total": passed + failed + skipped}
    return None


def load_manifest(path):
    """Parse, integrity-check, inspect, and normalize an evidence manifest."""
    manifest_path = Path(path).resolve()
    try:
        with manifest_path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise EvidenceError(f"cannot read evidence manifest '{path}': {exc}") from exc
    if not isinstance(data, dict) or data.get("schema") != SCHEMA_ID:
        raise EvidenceError(f'evidence manifest must contain "schema": "{SCHEMA_ID}"')
    raw = data.get("evidence")
    if not isinstance(raw, list) or not raw:
        raise EvidenceError('evidence manifest has no "evidence" list')

    out = []
    for index, entry in enumerate(raw, 1):
        if not isinstance(entry, dict):
            raise EvidenceError(f"evidence entry {index} is not an object")
        suite = str(entry.get("suite", "")).strip().upper()
        if suite not in SUITES:
            raise EvidenceError(
                f"evidence entry {index}: suite must be one of {sorted(SUITES)}"
            )
        reqs = entry.get("req")
        if isinstance(reqs, int) and not isinstance(reqs, bool):
            reqs = [reqs]
        if (not isinstance(reqs, list) or not reqs
                or not all(isinstance(req, int) and not isinstance(req, bool) for req in reqs)):
            raise EvidenceError(f"evidence entry {index}: req must be an integer or integer list")
        reqs = sorted(set(reqs))
        if not set(reqs).issubset(SUITES[suite]):
            raise EvidenceError(
                f"evidence entry {index}: suite {suite} may close only Req "
                f"{sorted(SUITES[suite])}, not {reqs}"
            )
        result = str(entry.get("result", "")).strip().upper()
        if result not in _VALID_RESULTS:
            raise EvidenceError(f"evidence entry {index}: result must be PASS or FAIL")
        reviewer = str(entry.get("reviewer", "")).strip()
        date = str(entry.get("date", "")).strip()
        if not reviewer:
            raise EvidenceError(f"evidence entry {index}: reviewer is required")
        if not date:
            raise EvidenceError(f"evidence entry {index}: date is required")

        gpkg_sha = _require_sha256(entry.get("sha256"), f"evidence entry {index}: sha256")
        artifact_value = str(entry.get("artifact", "")).strip()
        if not artifact_value:
            raise EvidenceError(f"evidence entry {index}: artifact is required")
        artifact_path = Path(artifact_value)
        if not artifact_path.is_absolute():
            artifact_path = manifest_path.parent / artifact_path
        artifact_path = artifact_path.resolve()
        if not artifact_path.is_file():
            raise EvidenceError(f"evidence entry {index}: artifact not found: {artifact_path}")
        artifact_sha = _require_sha256(
            entry.get("artifact_sha256"), f"evidence entry {index}: artifact_sha256"
        )
        actual_artifact_sha = _sha256(artifact_path)
        if actual_artifact_sha != artifact_sha:
            raise EvidenceError(
                f"evidence entry {index}: artifact_sha256 mismatch for {artifact_path.name}"
            )

        # (v1.70, audit B-2) read the artifact, do not just hash it.
        summary = inspect_artifact(str(artifact_path))
        if suite in MACHINE_CHECKED_SUITES:
            if summary is None:
                raise EvidenceError(
                    f"evidence entry {index}: artifact {artifact_path.name} is not an OGC "
                    f"TEAM Engine TestNG or EARL result; suite {suite} requires one "
                    f"(export testng-results.xml or earl-results.rdf from TEAM Engine)"
                )
            if result == "PASS" and (summary["failed"] or not summary["passed"]):
                raise EvidenceError(
                    f"evidence entry {index}: result PASS contradicts the artifact "
                    f"{artifact_path.name} ({summary['format']}: {summary['passed']} passed, "
                    f"{summary['failed']} failed, {summary['skipped']} skipped)"
                )
            verification = "machine-checked"
        else:
            verification = "attested"

        out.append({
            "entry": index,
            "req": reqs,
            "result": result,
            "suite": suite,
            "reviewer": reviewer,
            "date": date,
            "reference": str(entry.get("reference", "")).strip(),
            "file": str(entry.get("file", "")).strip(),
            "sha256": gpkg_sha,
            "artifact": str(artifact_path),
            "artifact_sha256": artifact_sha,
            "verification": verification,
            "artifact_summary": summary,
        })
    return out


def _describe(entry):
    parts = [
        f"suite: {entry['suite']}",
        f"artifact: {os.path.basename(entry['artifact'])}",
        "artifact sha256 verified",
    ]
    summary = entry.get("artifact_summary")
    if entry.get("verification") == "machine-checked" and summary:
        parts.append(
            f"artifact content machine-checked ({summary['format']}: "
            f"{summary['passed']} passed, {summary['failed']} failed, "
            f"{summary['skipped']} skipped)"
        )
    else:
        parts.append("artifact content NOT machine-checked (reviewer attestation only)")
    parts += [
        f"reviewer: {entry['reviewer']}",
        f"date: {entry['date']}",
        "GeoPackage sha256 verified",
    ]
    if entry["reference"]:
        parts.append(f"ref: {entry['reference']}")
    return "; ".join(parts)


def apply_evidence(results, gpkg_path, entries):
    """Apply validated evidence entries to one file's results in place."""
    if not entries:
        return []
    base = os.path.basename(gpkg_path)
    digest = None
    log = []
    for entry in entries:
        if entry["file"] and not fnmatch.fnmatch(base, entry["file"]):
            continue
        if digest is None:
            digest = _sha256(gpkg_path)
        if digest != entry["sha256"]:
            log.append(
                f"evidence entry {entry['entry']} ignored for {base}: sha256 mismatch"
            )
            for req in entry["req"]:
                row = results.get(req)
                if isinstance(row, dict):
                    row["detail"] = (row.get("detail") or "") + (
                        f"\n\nEXTERNAL EVIDENCE IGNORED (entry {entry['entry']}): "
                        f"GeoPackage SHA-256 mismatch — {_describe(entry)}"
                    )
            continue
        for req in entry["req"]:
            row = results.get(req)
            if not isinstance(row, dict):
                continue
            status = row.get("status")
            note = None
            record = dict(
                entry,
                applied=False,
                prior_status=status,
                prior_reason=row.get("reason"),
            )
            tag = ("MACHINE-CHECKED" if entry.get("verification") == "machine-checked"
                   else "ATTESTED")
            if status in ("FAIL", "ERROR"):
                note = (f"EXTERNAL EVIDENCE NOT APPLIED: native result is {status}; "
                        f"evidence cannot override it — {_describe(entry)}")
            elif entry["result"] == "FAIL":
                row["status"], row["reason"] = "FAIL", None
                record["applied"] = True
                note = f"EXTERNAL EVIDENCE — FAIL: {_describe(entry)}"
            elif status == "PASS*" and row.get("reason") in _CLOSABLE_REASONS:
                row["status"], row["reason"] = "PASS", None
                record["applied"] = True
                note = f"EXTERNAL EVIDENCE — {tag} PASS: {_describe(entry)}"
            elif status in ("PASS*", "SKIPPED"):
                note = (f"External evidence recorded but not used to close this row "
                        f"(status {status}, reason {row.get('reason')}): {_describe(entry)}")
            else:
                note = f"External evidence recorded (native result already {status}): {_describe(entry)}"
            row["evidence"] = record
            row["detail"] = (row.get("detail") or "") + "\n\n" + note
            log.append(f"Req {req}: {note}")
    return log
