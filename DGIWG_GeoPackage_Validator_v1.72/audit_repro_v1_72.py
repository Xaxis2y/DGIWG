# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026 Eui Soo SON
"""Audit reproduction harness for DGIWG GeoPackage Validator v1.72.   (audit_repro v0.13)

v0.13 re-runs the 11 cases found in the v1.67 audit against v1.72.  (v0.13: a case
or the --exe comparison that could not run is reported as NOT RUN and makes the
script exit 1, instead of being silently counted as "not reproduced".)  The expected result for
v1.72 is "0 of 11 audit cases still reproduce".  Run it against v1.67 to see 11 of 11.

Purpose
-------
Re-creates, with small synthetic GeoPackages, every defect found in the v1.67
release audit, runs the validator on each one, and writes a detailed step-by-step
log.  Each case prints either

    BUG REPRODUCED   - the validator still behaves as the audit describes
    FIXED / NOT SEEN - the validator behaves correctly (use this after a fix)

The script only READS the validator source; it never modifies it.

How to run (Anaconda Prompt, dedicated environment - never "base"):

    conda activate dgiwg
    cd /d <folder that contains run_local_tests.py and the dgiwg_validator package>
    python audit_repro_v1_72.py
    python audit_repro_v1_72.py --src "C:\\...\\DGIWG_GeoPackage_Validator_v1.72"
    python audit_repro_v1_72.py --exe "C:\\...\\dist\\DGIWG_Validator_v1_72.exe"

--exe adds a .py-versus-.exe consistency test (audit item M-7): the same file is
validated by the frozen executable and by the Python source, and every requirement
status is compared.  A difference means the executable is missing a bundled
resource (the PyInstaller build log warned that the pyproj data directory was not
found).

Send the log file named at the end of the run back for analysis.
"""
import argparse
import contextlib
import datetime
import glob
import io
import json
import math
import os
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import zlib

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

LOG_FH = None
LOG_PATH = None


def log(msg):
    line = "[%s] %s" % (datetime.datetime.now().strftime("%H:%M:%S"), msg)
    print(line)
    if LOG_FH:
        LOG_FH.write(line + "\n")
        LOG_FH.flush()


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def png_gray(w, h, depth):
    row = b"\x00" + (b"\x00" * (w * (2 if depth == 16 else 1)))
    raw = row * h

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


COMPOUND_WKT2 = (
    'COMPOUNDCRS["WGS 84 + EGM2008 height",'
    'GEOGCRS["WGS 84",DATUM["World Geodetic System 1984",'
    'ELLIPSOID["WGS 84",6378137,298.257223563]],PRIMEM["Greenwich",0],'
    'CS[ellipsoidal,2],AXIS["latitude",north],AXIS["longitude",east],'
    'ANGLEUNIT["degree",0.0174532925199433]],'
    'VERTCRS["EGM2008 height",VDATUM["EGM2008 geoid"],CS[vertical,1],'
    'AXIS["gravity-related height (H)",up],LENGTHUNIT["metre",1]]]')


class Ctx:
    """Everything the cases need: the validator modules and a work folder."""

    def __init__(self, src, work):
        self.src = src
        self.work = work
        sys.path.insert(0, src)
        import run_local_tests as T            # fixture builders shipped with the validator
        from dgiwg_validator import main as M, config as C
        from dgiwg_validator.utils import score_results
        from dgiwg_validator.evidence import load_manifest
        self.T, self.M, self.C = T, M, C
        self.score_results = score_results
        self.load_manifest = load_manifest
        self.reports = os.path.join(work, "reports")
        os.makedirs(self.reports, exist_ok=True)
        C.OFFLINE = True
        C.QUIET = True

    def path(self, name):
        p = os.path.join(self.work, name + ".gpkg")
        for suffix in ("", "-wal", "-shm", "-journal"):
            if os.path.exists(p + suffix):
                os.remove(p + suffix)
        return p

    def good_tiles(self, name):
        p = self.path(name)
        self.T.make_good_tiles(p)
        return p

    def run(self, p, evidence=None, full_scan=False):
        """Validate one file in-process. Returns dict with verdict/statuses/details."""
        C = self.C
        C.FULL_SCAN = full_scan
        C.EVIDENCE = None
        C.EVIDENCE_PATH = None
        if evidence is not None:
            mf = os.path.join(self.work, "evidence_%d.json" % int(time.time() * 1000))
            with open(mf, "w", encoding="utf-8") as fh:
                json.dump(evidence, fh)
            try:
                C.EVIDENCE = self.load_manifest(mf)
            except Exception as exc:        # v1.69 rejects unsigned / out-of-scope evidence
                return {"evidence_rejected": "%s: %s" % (type(exc).__name__, exc), "secs": 0.0}
            C.EVIDENCE_PATH = mf
        buf = io.StringIO()
        t0 = time.time()
        try:
            with contextlib.redirect_stdout(buf):
                out = self.M.process_file(p, reports_dir=self.reports)
        except BaseException as exc:                       # a crash is itself a finding
            return {"crash": "%s: %s" % (type(exc).__name__, exc), "secs": time.time() - t0}
        finally:
            C.EVIDENCE = None
            C.EVIDENCE_PATH = None
        if out is None:
            return {"no_report": True, "console": buf.getvalue().strip(), "secs": time.time() - t0}
        name, res, report = out
        counts, _total, verdict, _c = self.score_results(res)
        return {
            "verdict": verdict,
            "counts": {k: v for k, v in counts.items() if v},
            "status": {k: v["status"] for k, v in res.items() if isinstance(k, int)},
            "detail": {k: (v.get("detail") or "") for k, v in res.items() if isinstance(k, int)},
            "report": os.path.join(self.reports, report),
            "secs": time.time() - t0,
        }


def describe(r, reqs=()):
    if "crash" in r:
        return "CRASH %s" % r["crash"]
    if "evidence_rejected" in r:
        return "EVIDENCE REJECTED: %s" % r["evidence_rejected"]
    if r.get("no_report"):
        return "NO REPORT WRITTEN (file skipped). Console: %s" % r["console"].replace("\n", " | ")[:200]
    s = "verdict=%s counts=%s" % (r["verdict"], r["counts"])
    for q in reqs:
        s += "\n        Req %d = %s : %s" % (q, r["status"].get(q), r["detail"].get(q, "")[:220].replace("\n", " | "))
    return s


# --------------------------------------------------------------------------- #
# cases.  Each returns (reproduced: bool, evidence_text: str)
# --------------------------------------------------------------------------- #
def case_b1_unrecognised_data_type(ctx):
    """B-1: unrecognised gpkg_contents.data_type makes 25 of 37 requirements N/A."""
    p = ctx.good_tiles("b1_typo")
    db = sqlite3.connect(p)
    db.execute("UPDATE gpkg_contents SET data_type='tile'")      # typo for 'tiles'
    db.commit()
    db.close()
    r = ctx.run(p)
    na = r["counts"].get("N/A", 0) if "counts" in r else -1
    bad = ("verdict" in r and r["verdict"] not in ("NON-CONFORMANT (automated checks)", "VALIDATION ERROR"))
    return bad and na >= 20, describe(r, (1, 3, 5, 7))


def case_b1b_same_file_with_evidence(ctx):
    """B-1b: the same file reaches the CONFORMANT tier once Req 1/2/18 evidence is supplied."""
    import hashlib
    p = ctx.good_tiles("b1b_typo_evidence")
    db = sqlite3.connect(p)
    db.execute("UPDATE gpkg_contents SET data_type='tile'")
    db.commit()
    db.close()
    sha = hashlib.sha256(open(p, "rb").read()).hexdigest()
    artifact = os.path.join(ctx.work, "b1b_external_result.txt")
    with open(artifact, "w", encoding="utf-8") as fh:
        fh.write("Synthetic audit regression artifact; not official evidence.\n")
    artifact_sha = hashlib.sha256(open(artifact, "rb").read()).hexdigest()
    common = {
        "result": "PASS", "reviewer": "v1.69 audit regression",
        "date": "2026-11-09", "artifact": artifact,
        "artifact_sha256": artifact_sha, "file": os.path.basename(p), "sha256": sha,
    }
    ev = {"schema": "dgiwg-evidence/2", "evidence": [
        dict(common, suite="OGC_GPKG_1_4", req=[1, 2]),
        dict(common, suite="DGIWG_DMF", req=18),
    ]}
    r = ctx.run(p, evidence=ev)
    return ("verdict" in r and r["verdict"].startswith("CONFORMANT")), describe(r)


def _gridded(ctx, name, srs_id, put_compound_in_definition):
    p = ctx.path(name)
    db = sqlite3.connect(p)
    c = ctx.T.base_schema(db)
    c.execute("ALTER TABLE gpkg_spatial_ref_sys ADD COLUMN definition_12_063 TEXT NOT NULL DEFAULT 'undefined'")
    c.execute("INSERT INTO gpkg_spatial_ref_sys (srs_name,srs_id,organization,organization_coordsys_id,"
              "definition,description,definition_12_063) VALUES ('WGS 84',4326,'EPSG',4326,?,'x',?)",
              (ctx.T.WKT2_4326, ctx.T.WKT2_4326))
    c.execute("INSERT INTO gpkg_spatial_ref_sys (srs_name,srs_id,organization,organization_coordsys_id,"
              "definition,description,definition_12_063) VALUES ('DGIWG compound',?,'NONE',?,?,'x',?)",
              (srs_id, srs_id, COMPOUND_WKT2 if put_compound_in_definition else "undefined", COMPOUND_WKT2))
    c.executescript("""
    CREATE TABLE gpkg_tile_matrix_set (table_name TEXT PRIMARY KEY, srs_id INTEGER NOT NULL,
      min_x DOUBLE NOT NULL, min_y DOUBLE NOT NULL, max_x DOUBLE NOT NULL, max_y DOUBLE NOT NULL);
    CREATE TABLE gpkg_tile_matrix (table_name TEXT NOT NULL, zoom_level INTEGER NOT NULL,
      matrix_width INTEGER NOT NULL, matrix_height INTEGER NOT NULL, tile_width INTEGER NOT NULL,
      tile_height INTEGER NOT NULL, pixel_x_size DOUBLE NOT NULL, pixel_y_size DOUBLE NOT NULL,
      CONSTRAINT pk_ttm PRIMARY KEY (table_name, zoom_level));
    CREATE TABLE dem (id INTEGER PRIMARY KEY AUTOINCREMENT, zoom_level INTEGER NOT NULL,
      tile_column INTEGER NOT NULL, tile_row INTEGER NOT NULL, tile_data BLOB NOT NULL,
      UNIQUE (zoom_level, tile_column, tile_row));
    CREATE TABLE gpkg_extensions (table_name TEXT, column_name TEXT, extension_name TEXT NOT NULL,
      definition TEXT NOT NULL, scope TEXT NOT NULL);
    CREATE TABLE gpkg_2d_gridded_coverage_ancillary (id INTEGER PRIMARY KEY AUTOINCREMENT,
      tile_matrix_set_name TEXT NOT NULL UNIQUE, datatype TEXT NOT NULL DEFAULT 'integer',
      scale REAL NOT NULL DEFAULT 1.0, offset REAL NOT NULL DEFAULT 0.0, precision REAL DEFAULT 1.0,
      data_null REAL, grid_cell_encoding TEXT DEFAULT 'grid-value-is-center', uom TEXT,
      field_name TEXT DEFAULT 'Height', quantity_definition TEXT DEFAULT 'Height');
    CREATE TABLE gpkg_2d_gridded_tile_ancillary (id INTEGER PRIMARY KEY AUTOINCREMENT,
      tpudt_name TEXT NOT NULL, tpudt_id INTEGER NOT NULL, scale REAL NOT NULL DEFAULT 1.0,
      offset REAL NOT NULL DEFAULT 0.0, min REAL, max REAL, mean REAL, std_dev REAL);
    """)
    c.execute("INSERT INTO gpkg_contents (table_name,data_type,identifier,min_x,min_y,max_x,max_y,srs_id,last_change)"
              " VALUES ('dem','2d-gridded-coverage','dem',-180,-90,180,90,?,'2026-08-01T00:00:00.000Z')", (srs_id,))
    c.execute("INSERT INTO gpkg_tile_matrix_set VALUES ('dem',?,-180,-90,180,90)", (srs_id,))
    c.execute("INSERT INTO gpkg_tile_matrix VALUES ('dem',0,2,1,256,256,0.703125,0.703125)")
    for col in (0, 1):
        c.execute("INSERT INTO dem (zoom_level,tile_column,tile_row,tile_data) VALUES (0,?,0,?)",
                  (col, png_gray(256, 256, 16)))
        c.execute("INSERT INTO gpkg_2d_gridded_tile_ancillary (tpudt_name,tpudt_id) VALUES ('dem',?)", (col + 1,))
    c.execute("INSERT INTO gpkg_2d_gridded_coverage_ancillary (tile_matrix_set_name,data_null,uom) "
              "VALUES ('dem',-32768,'m')")
    for t, cn in (("gpkg_2d_gridded_coverage_ancillary", None), ("gpkg_2d_gridded_tile_ancillary", None),
                  ("dem", "tile_data")):
        c.execute("INSERT INTO gpkg_extensions VALUES (?,?,'gpkg_2d_gridded_coverage',"
                  "'http://docs.opengeospatial.org/is/17-066r1/17-066r1.html','read-write')", (t, cn))
    db.commit()
    db.close()
    return p


def case_b2_gridded_3d_routing(ctx):
    """B-2: 3D gridded coverage whose compound CRS is only in definition_12_063 is routed as 2D."""
    p = _gridded(ctx, "b2_grid_100100_063only", 100100, put_compound_in_definition=False)
    r = ctx.run(p)
    ok = r.get("status", {}).get(11) == "FAIL" and r.get("status", {}).get(12) == "N/A"
    return ok, describe(r, (11, 12, 13, 16))


def case_b3_gridded_3d_allowlist(ctx):
    """B-3: Req 13 hard-fails srs_id 100100, although Req 12/16 treat 100100-100399 as approved."""
    p = _gridded(ctx, "b3_grid_100100_both", 100100, put_compound_in_definition=True)
    r = ctx.run(p)
    ok = r.get("status", {}).get(12) == "PASS" and r.get("status", {}).get(13) == "FAIL"
    return ok, describe(r, (11, 12, 13))


def case_b4_unsigned_evidence(ctx):
    """B-4: one unsigned JSON entry closes local-gap requirements (13, 20, 23, 31)."""
    p = ctx.good_tiles("b4_unsigned_evidence")
    before = ctx.run(p)
    ev = {"schema": "dgiwg-evidence/1",
          "evidence": [{"req": [1, 2, 13, 18, 20, 23, 31], "result": "PASS", "source": "trust me"}]}
    after = ctx.run(p, evidence=ev)
    if "evidence_rejected" in after:
        return False, "evidence manifest rejected (v1.69 behaviour): %s" % after["evidence_rejected"][:220]
    ok = ("verdict" in after and after["verdict"].startswith("CONFORMANT")
          and before.get("verdict", "").startswith("AUTOMATED"))
    return ok, "without evidence: %s\n        with unsigned evidence: %s" % (
        before.get("verdict"), after.get("verdict"))


def case_m1_no_report_for_broken_files(ctx):
    """M-1: corrupt / non-GeoPackage / missing-core-table files produce no FAIL report."""
    good = ctx.good_tiles("m1_source")
    data = open(good, "rb").read()
    results = []
    p = ctx.path("m1_zero"); open(p, "wb").close(); results.append(("zero-byte", ctx.run(p)))
    p = ctx.path("m1_text"); open(p, "w").write("not a database"); results.append(("text file", ctx.run(p)))
    p = ctx.path("m1_trunc"); open(p, "wb").write(data[: len(data) // 2]); results.append(("truncated", ctx.run(p)))
    p = ctx.path("m1_nocontents")
    shutil.copy(good, p)
    db = sqlite3.connect(p); db.execute("DROP TABLE gpkg_contents"); db.commit(); db.close()
    results.append(("gpkg_contents dropped", ctx.run(p)))
    text = "; ".join("%s -> %s" % (n, "no report" if r.get("no_report") else r.get("crash") or r.get("verdict"))
                     for n, r in results)
    return all(r.get("no_report") for _n, r in results), text


def case_m2_wal_header(ctx):
    """M-2: a cleanly closed file whose header says WAL fails Req 3 with 'not checkpointed'."""
    p = ctx.good_tiles("m2_wal")
    db = sqlite3.connect(p); db.execute("PRAGMA journal_mode=wal"); db.commit(); db.close()
    sidecars = [s for s in ("-wal", "-shm") if os.path.exists(p + s)]
    r = ctx.run(p)
    ok = r.get("status", {}).get(3) == "FAIL" and not sidecars
    return ok, "sidecar files present: %s\n        %s" % (sidecars or "none", describe(r, (3,)))


def case_m3_unused_srs(ctx):
    """M-3: an SRS row that no data uses fails Req 13 as 'non-standard CRS used'."""
    p = ctx.good_tiles("m3_unused_srs")
    db = sqlite3.connect(p)
    db.execute("INSERT INTO gpkg_spatial_ref_sys (srs_name,srs_id,organization,organization_coordsys_id,"
               "definition,description,definition_12_063) VALUES ('NAD83',4269,'EPSG',4269,"
               "'GEOGCS[\"NAD83\",DATUM[\"North_American_Datum_1983\",SPHEROID[\"GRS 1980\",6378137,298.257222101]],"
               "PRIMEM[\"Greenwich\",0],UNIT[\"degree\",0.0174532925199433]]','unused','undefined')")
    db.commit(); db.close()
    r = ctx.run(p)
    return r.get("status", {}).get(13) == "FAIL", describe(r, (13,))


def case_m4_srs_name(ctx):
    """M-4 revised: a non-prescribed srs_name is incorrectly accepted by Req 9."""
    p = ctx.path("m4_srs_name")
    db = sqlite3.connect(p)
    c = ctx.T.base_schema(db)
    c.execute("INSERT INTO gpkg_spatial_ref_sys VALUES ('WGS 84 geodetic',4326,'EPSG',4326,?,'x')", (ctx.T.WKT2_4326,))
    c.executescript("""
    CREATE TABLE gpkg_geometry_columns (table_name TEXT NOT NULL, column_name TEXT NOT NULL,
      geometry_type_name TEXT NOT NULL, srs_id INTEGER NOT NULL, z TINYINT NOT NULL, m TINYINT NOT NULL,
      CONSTRAINT pk PRIMARY KEY (table_name, column_name));
    CREATE TABLE parcels (fid INTEGER PRIMARY KEY AUTOINCREMENT, geom BLOB);""")
    c.execute("INSERT INTO gpkg_geometry_columns VALUES ('parcels','geom','POLYGON',4326,0,0)")
    c.execute("INSERT INTO gpkg_contents (table_name,data_type,identifier,min_x,min_y,max_x,max_y,srs_id,last_change)"
              " VALUES ('parcels','features','parcels',0,0,1,1,4326,'2026-08-01T00:00:00.000Z')")
    wkb = ctx.T.wkb_polygon([[(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)]])
    c.execute("INSERT INTO parcels (geom) VALUES (?)", (ctx.T.gpkg_geom_blob(wkb, 4326),))
    db.commit(); db.close()
    r = ctx.run(p)
    return r.get("status", {}).get(9) != "FAIL", describe(r, (9,))


def case_m5_unbounded_report(ctx):
    """M-5: every failing row is listed, so the HTML report grows without bound."""
    p = ctx.path("m5_many_bad_rows")
    db = sqlite3.connect(p)
    c = ctx.T.base_schema(db)
    c.execute("INSERT INTO gpkg_spatial_ref_sys VALUES ('http://www.opengis.net/def/crs/EPSG/0/4326',4326,'EPSG',4326,?,'x')", (ctx.T.WKT2_4326,))
    c.executescript("""
    CREATE TABLE gpkg_geometry_columns (table_name TEXT NOT NULL, column_name TEXT NOT NULL,
      geometry_type_name TEXT NOT NULL, srs_id INTEGER NOT NULL, z TINYINT NOT NULL, m TINYINT NOT NULL,
      CONSTRAINT pk PRIMARY KEY (table_name, column_name));
    CREATE TABLE parcels (fid INTEGER PRIMARY KEY AUTOINCREMENT, geom BLOB);""")
    c.execute("INSERT INTO gpkg_geometry_columns VALUES ('parcels','geom','POLYGON',4326,0,0)")
    c.execute("INSERT INTO gpkg_contents (table_name,data_type,identifier,min_x,min_y,max_x,max_y,srs_id,last_change)"
              " VALUES ('parcels','features','parcels',0,0,1,1,4326,'2026-08-01T00:00:00.000Z')")
    wkb = ctx.T.wkb_polygon([[(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)]])
    blob = ctx.T.gpkg_geom_blob(wkb, 3857)                     # srs_id in the blob disagrees
    c.executemany("INSERT INTO parcels (geom) VALUES (?)", [(blob,)] * 100000)
    db.commit(); db.close()
    r = ctx.run(p)
    size = os.path.getsize(r["report"]) if "report" in r else 0
    return size > 8 * 1024 * 1024, "100,000 bad rows -> HTML report %.1f MB" % (size / 1e6)


def case_m6_overflow(ctx):
    """M-6: an absurd zoom_level makes Req 7 raise OverflowError (reported as ERROR, not FAIL)."""
    p = ctx.good_tiles("m6_zoom5000")
    db = sqlite3.connect(p)
    db.execute("INSERT INTO gpkg_tile_matrix VALUES ('osm_tiles',5000,4294967296,4294967296,256,256,1e-9,1e-9)")
    db.commit(); db.close()
    r = ctx.run(p)
    return r.get("status", {}).get(7) == "ERROR", describe(r, (7,))


CASES = [
    ("B-1 ", case_b1_unrecognised_data_type),
    ("B-1b", case_b1b_same_file_with_evidence),
    ("B-2 ", case_b2_gridded_3d_routing),
    ("B-3 ", case_b3_gridded_3d_allowlist),
    ("B-4 ", case_b4_unsigned_evidence),
    ("M-1 ", case_m1_no_report_for_broken_files),
    ("M-2 ", case_m2_wal_header),
    ("M-3 ", case_m3_unused_srs),
    ("M-4 ", case_m4_srs_name),
    ("M-5 ", case_m5_unbounded_report),
    ("M-6 ", case_m6_overflow),
]


# --------------------------------------------------------------------------- #
# .py versus .exe consistency (M-7)
# --------------------------------------------------------------------------- #
def exe_consistency(ctx, exe):
    log("STEP: M-7 .py versus .exe consistency using %s" % exe)
    p = ctx.good_tiles("m7_consistency")
    py = ctx.run(p)
    out_dir = os.path.join(ctx.work, "exe_reports")
    os.makedirs(out_dir, exist_ok=True)
    cmd = [exe, "--offline", "--no-install", "--quiet", "--output-dir", out_dir, p]
    log("  | " + " ".join(cmd))
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    log("  | exit code %s" % proc.returncode)
    for line in (proc.stdout + proc.stderr).splitlines()[-12:]:
        log("  | " + line)
    jsons = sorted(glob.glob(os.path.join(out_dir, "m7_consistency*_DGIWG_Report.json")))
    if not jsons:
        log("  RESULT: no JSON report from the exe - the exe failed to validate the file.")
        return "NOT RUN"
    ex = json.load(open(jsons[-1], encoding="utf-8"))
    diffs = []
    for k, row in ex["requirements"].items():
        a, b = py["status"].get(int(k)), row["status"]
        if a != b:
            diffs.append("Req %s: .py=%s  .exe=%s" % (k, a, b))
    log("  .py verdict : %s" % py["verdict"])
    log("  .exe verdict: %s" % ex["verdict"])
    pyproj_note = [k for k, row in ex["requirements"].items() if "pyproj" in (row.get("detail") or "").lower()
                   and "failed" in (row.get("detail") or "").lower()]
    if pyproj_note:
        log("  NOTE: the exe's JSON mentions a pyproj failure in Req %s - the PROJ database is probably not bundled."
            % ", ".join(pyproj_note))
    if diffs or ex["verdict"] != py["verdict"]:
        log("  M-7 BUG REPRODUCED - the executable behaves differently from the source:")
        for d in diffs:
            log("    " + d)
        return "REPRODUCED"
    log("  M-7 NOT SEEN - identical statuses and verdict.")
    return "NOT SEEN"


# --------------------------------------------------------------------------- #
def main():
    global LOG_FH, LOG_PATH
    ap = argparse.ArgumentParser(description="Re-run the v1.67 audit cases against v1.72")
    ap.add_argument("--src", default=os.path.dirname(os.path.abspath(__file__)),
                    help="folder containing run_local_tests.py and dgiwg_validator/")
    ap.add_argument("--exe", default=None, help="optional: path to DGIWG_Validator_v1_72.exe")
    ap.add_argument("--out", default=None, help="folder for the log (default: next to this script)")
    args = ap.parse_args()

    out_dir = args.out or os.path.dirname(os.path.abspath(__file__))
    LOG_PATH = os.path.join(out_dir, "audit_repro_log_%s.txt" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
    LOG_FH = open(LOG_PATH, "w", encoding="utf-8")
    log("audit_repro v0.13 | python %s | platform %s" % (sys.version.split()[0], sys.platform))
    log("validator source: %s" % args.src)
    if not os.path.isfile(os.path.join(args.src, "run_local_tests.py")):
        log("ERROR: run_local_tests.py not found in --src")
        sys.exit(2)

    work = tempfile.mkdtemp(prefix="dgiwg_audit_")
    log("work folder: %s" % work)
    ctx = Ctx(args.src, work)
    try:
        import dgiwg_validator
        log("validator version under test: %s" % dgiwg_validator.__version__)
        for lib in ("pyproj", "shapely", "PIL", "lxml"):
            try:
                __import__(lib)
                log("optional library %-8s available" % lib)
            except Exception as exc:
                log("optional library %-8s MISSING (%s) - results will differ from a full environment" % (lib, exc))
    except Exception as exc:
        log("cannot import validator: %s" % exc)
        sys.exit(2)

    reproduced = 0
    not_run = []
    for cid, fn in CASES:
        log("STEP: %s %s" % (cid, (fn.__doc__ or "").strip()))
        try:
            hit, text = fn(ctx)
        except Exception as exc:
            import traceback
            log("  HARNESS ERROR: %s: %s" % (type(exc).__name__, exc))
            log(traceback.format_exc())
            log("  -> NOT RUN")
            not_run.append(cid)
            continue
        log("  %s" % text.replace("\n", "\n  "))
        log("  -> %s" % ("BUG REPRODUCED" if hit else "FIXED / NOT SEEN"))
        reproduced += 1 if hit else 0

    m7 = None
    if args.exe:
        exe_path = os.path.abspath(args.exe)
        if not os.path.isfile(exe_path):
            log("STEP: M-7 .py versus .exe consistency using %s" % args.exe)
            log("  M-7 NOT RUN - executable not found: %s" % exe_path)
            log("  (build it first with build_v1_72.py; it is written to dist\\)")
            m7 = "NOT RUN"
        else:
            try:
                m7 = exe_consistency(ctx, exe_path)
            except Exception as exc:
                log("  M-7 harness error: %s: %s" % (type(exc).__name__, exc))
                m7 = "NOT RUN"
        if m7 == "NOT RUN":
            not_run.append("M-7")

    log("=" * 70)
    log("SUMMARY: %d of %d audit cases still reproduce" % (reproduced, len(CASES)))
    if m7 is not None:
        log("M-7 (.py versus .exe): %s" % m7)
    if not_run:
        log("NOT RUN: %s - the result above is INCOMPLETE" % ", ".join(not_run))
    log("Work folder (safe to delete): %s" % work)
    log("Log file: %s" % LOG_PATH)
    log("Send this log file back for analysis.")
    LOG_FH.close()
    if reproduced or not_run or m7 == "REPRODUCED":
        sys.exit(1)


if __name__ == "__main__":
    main()
