# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026 Eui Soo SON
"""Native subset of the OGC GeoPackage 1.4 Base and Options ATS (introduced in v1.66).

DGIWG STD-DP-19-005 Req 1 and Req 2 require compliance with every OGC
GeoPackage requirement in the Base and Options conformance classes.  The
formal evidence is an OGC CITE TEAM Engine run.  Until v1.65 the validator
returned SKIPPED for both requirements without looking at the file at all.

This module checks the parts of those conformance classes that can be
decided deterministically from the SQLite file itself.  A violation found
here is a real non-conformance (FAIL).  A clean result is reported as
PASS* / EXTERNAL_EVIDENCE: the native subset passed, and the requirement is
closed by supplying the TEAM Engine result with --evidence.

Every function returns (fails, passes) — two lists of short strings.
"""
import os
import re

from .utils import table_exists, column_exists, _quote_ident
from .constants import GPKG_CORE_GEOMETRY_TYPES, GPKG_EXTENDED_GEOMETRY_TYPES

GPKG_APPLICATION_ID = 0x47504B47          # 'GPKG'
_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,9})?Z$")
_EXT_NAME_RE = re.compile(r"^[A-Za-z0-9]+_[A-Za-z0-9_]+$")

_COLS_SRS = ("srs_name", "srs_id", "organization", "organization_coordsys_id",
             "definition", "description")
_COLS_CONTENTS = ("table_name", "data_type", "identifier", "description",
                  "last_change", "min_x", "min_y", "max_x", "max_y", "srs_id")
_COLS_GEOM = ("table_name", "column_name", "geometry_type_name", "srs_id", "z", "m")
_COLS_TMS = ("table_name", "srs_id", "min_x", "min_y", "max_x", "max_y")
_COLS_TM = ("table_name", "zoom_level", "matrix_width", "matrix_height",
            "tile_width", "tile_height", "pixel_x_size", "pixel_y_size")
_COLS_TILE = ("id", "zoom_level", "tile_column", "tile_row", "tile_data")
_COLS_EXT = ("table_name", "column_name", "extension_name", "definition", "scope")
_COLS_MD = ("id", "md_scope", "md_standard_uri", "mime_type", "metadata")
_COLS_MDR = ("reference_scope", "table_name", "column_name", "row_id_value",
             "timestamp", "md_file_id", "md_parent_id")
_MD_SCOPES = {"undefined", "fieldSession", "collectionSession", "series",
              "dataset", "featureType", "feature", "attributeType", "attribute",
              "tile", "model", "catalog", "catalogue", "schema", "taxonomy", "software",
              "service", "collectionHardware", "nonGeographicDataset",
              "dimensionGroup", "style"}
_REF_SCOPES = {"geopackage", "table", "column", "row", "row/col"}
_CORE_DATA_TYPES = {"features", "tiles", "attributes", "2d-gridded-coverage"}

MAX_LISTED = 5


def _missing_cols(cursor, table, cols):
    return [c for c in cols if not column_exists(cursor, table, c)]


def _db_file(cursor):
    try:
        for row in cursor.execute("PRAGMA database_list").fetchall():
            if row[1] == "main":
                return row[2] or None
    except Exception:
        pass
    return None


def _objects(cursor):
    cursor.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")
    return {r[0] for r in cursor.fetchall()}


def _is_table(cursor, name):
    return table_exists(cursor, name)


def _has_integer_pk(cursor, name):
    """True when `name` is a view (not evaluated) or has exactly one INTEGER
    PRIMARY KEY column."""
    if not _is_table(cursor, name):
        return True
    pk = [r for r in cursor.execute(f"PRAGMA table_info({_quote_ident(name)})").fetchall()
          if r[5]]
    return len(pk) == 1 and (pk[0][2] or "").upper() == "INTEGER"


def _short(items):
    items = list(items)
    s = ", ".join(str(i) for i in items[:MAX_LISTED])
    return s + (f" (+{len(items) - MAX_LISTED} more)" if len(items) > MAX_LISTED else "")


# ──────────────────────────────────────────────────────────────────────────────
# BASE CONFORMANCE CLASS
# ──────────────────────────────────────────────────────────────────────────────

def base_subset(cursor):
    fails, passes = [], []

    # File format, name and identification (OGC 12-128r19 Req 1-3)
    path = _db_file(cursor)
    if path and os.path.isfile(path):
        try:
            with open(path, "rb") as fh:
                head = fh.read(16)
            if head == b"SQLite format 3\x00":
                passes.append("SQLite 3 file header ✓")
            else:
                fails.append("file header is not 'SQLite format 3\\0'")
        except OSError as exc:
            passes.append(f"file header not readable ({exc}) — header check skipped")
        if path.lower().endswith(".gpkg"):
            passes.append("file extension .gpkg ✓")
        else:
            fails.append(f"file extension is not .gpkg ({os.path.basename(path)})")
    else:
        passes.append("database file path not available — header/extension checks skipped")

    app_id = cursor.execute("PRAGMA application_id").fetchone()[0]
    user_ver = cursor.execute("PRAGMA user_version").fetchone()[0]
    if app_id == GPKG_APPLICATION_ID:
        passes.append("application_id = 'GPKG' ✓")
    else:
        fails.append(f"application_id = 0x{app_id & 0xFFFFFFFF:08X} (expected 0x47504B47 'GPKG')")
    if 10200 <= user_ver < 20000:
        passes.append(f"user_version = {user_ver} ✓")
    else:
        fails.append(f"user_version = {user_ver} (expected a GeoPackage 1.2+ value, e.g. 10400)")

    # Integrity (Req 6 / 7 of the OGC ATS)
    ic = [r[0] for r in cursor.execute("PRAGMA integrity_check").fetchall()]
    if ic == ["ok"]:
        passes.append("PRAGMA integrity_check = ok ✓")
    else:
        fails.append("PRAGMA integrity_check reported: " + _short(ic))
    fk = cursor.execute("PRAGMA foreign_key_check").fetchall()
    if not fk:
        passes.append("PRAGMA foreign_key_check: no violations ✓")
    else:
        fails.append(f"PRAGMA foreign_key_check: {len(fk)} violation(s), e.g. "
                     + _short(f"{r[0]}→{r[2]}" for r in fk))

    objs = _objects(cursor)

    # gpkg_spatial_ref_sys
    if "gpkg_spatial_ref_sys" not in objs:
        fails.append("gpkg_spatial_ref_sys table missing")
        srs_ids = set()
    else:
        miss = _missing_cols(cursor, "gpkg_spatial_ref_sys", _COLS_SRS)
        if miss:
            fails.append(f"gpkg_spatial_ref_sys missing column(s): {', '.join(miss)}")
            srs_ids = set()
        else:
            passes.append("gpkg_spatial_ref_sys columns ✓")
            rows = cursor.execute(
                "SELECT srs_id, organization, organization_coordsys_id, definition "
                "FROM gpkg_spatial_ref_sys").fetchall()
            srs_ids = {r[0] for r in rows}
            by_id = {r[0]: r for r in rows}
            for need in (4326, -1, 0):
                if need not in by_id:
                    fails.append(f"gpkg_spatial_ref_sys has no row for srs_id {need}")
            if 4326 in by_id:
                org, code = by_id[4326][1], by_id[4326][2]
                if (org or "").upper() != "EPSG" or code != 4326:
                    fails.append(f"srs_id 4326 row is not EPSG:4326 (organization={org!r}, code={code})")
            empty = [r[0] for r in rows if r[0] not in (-1, 0)
                     and not (r[3] or "").strip()]
            if empty:
                fails.append("empty CRS definition for srs_id " + _short(empty))
            if not any(f.startswith("gpkg_spatial_ref_sys has no row")
                       or f.startswith("srs_id 4326") or f.startswith("empty CRS")
                       for f in fails):
                passes.append("required srs_id rows 4326 / -1 / 0 present, definitions populated ✓")

    # gpkg_contents
    if "gpkg_contents" not in objs:
        fails.append("gpkg_contents table missing")
        return fails, passes
    miss = _missing_cols(cursor, "gpkg_contents", _COLS_CONTENTS)
    if miss:
        fails.append(f"gpkg_contents missing column(s): {', '.join(miss)}")
        return fails, passes
    passes.append("gpkg_contents columns ✓")
    rows = cursor.execute(
        "SELECT table_name, data_type, last_change, srs_id FROM gpkg_contents").fetchall()
    dangling = [r[0] for r in rows if r[0] not in objs]
    if dangling:
        fails.append("gpkg_contents.table_name not a table/view: " + _short(dangling))
    # (v1.69, audit B-1) data_type must be 'features', 'tiles', 'attributes' or an
    # extension-defined value registered in gpkg_extensions.  v1.67 skipped this
    # check, so a typo such as 'tile' silently removed the table from every
    # data-category check.  Values are case-sensitive.
    ext_names = set()
    if "gpkg_extensions" in objs and not _missing_cols(cursor, "gpkg_extensions", _COLS_EXT):
        ext_names = {r[0] for r in cursor.execute(
            "SELECT extension_name FROM gpkg_extensions").fetchall()}
    bad_types = []
    for tname, dtype, _lc, _sid in rows:
        if dtype in _CORE_DATA_TYPES:
            continue
        if isinstance(dtype, str) and dtype.lower() in _CORE_DATA_TYPES:
            bad_types.append(f"{tname}: data_type {dtype!r} differs from the required "
                             f"lower-case value {dtype.lower()!r}")
        elif isinstance(dtype, str) and _EXT_NAME_RE.match(dtype) and dtype in ext_names:
            continue                                    # registered extension-defined type
        else:
            bad_types.append(f"{tname}: data_type {dtype!r} is not features / tiles / "
                             "attributes / 2d-gridded-coverage and is not a registered "
                             "extension-defined value")
    if bad_types:
        fails.append("gpkg_contents.data_type invalid for: " + _short(bad_types))
    bad_ts = [r[0] for r in rows if r[2] is not None and not _TS_RE.match(str(r[2]))]
    if bad_ts:
        fails.append("gpkg_contents.last_change not in ISO 8601 'YYYY-MM-DDTHH:MM:SS(.SSS)Z' "
                     "form for: " + _short(bad_ts))
    if srs_ids:
        bad_srs = [r[0] for r in rows if r[3] is not None and r[3] not in srs_ids]
        if bad_srs:
            fails.append("gpkg_contents.srs_id not in gpkg_spatial_ref_sys for: " + _short(bad_srs))
    if not (dangling or bad_ts or bad_types):
        passes.append(f"{len(rows)} gpkg_contents row(s): table references, data_type values and "
                      "last_change format ✓")
    return fails, passes


# ──────────────────────────────────────────────────────────────────────────────
# OPTIONS CONFORMANCE CLASS
# ──────────────────────────────────────────────────────────────────────────────

def _features(cursor, objs, contents, srs_ids, fails, passes):
    feats = [t for t, dt in contents if dt == "features"]
    if not feats and "gpkg_geometry_columns" not in objs:
        return
    if "gpkg_geometry_columns" not in objs:
        fails.append("features present but gpkg_geometry_columns table missing")
        return
    miss = _missing_cols(cursor, "gpkg_geometry_columns", _COLS_GEOM)
    if miss:
        fails.append(f"gpkg_geometry_columns missing column(s): {', '.join(miss)}")
        return
    rows = cursor.execute(
        "SELECT table_name, column_name, geometry_type_name, srs_id, z, m "
        "FROM gpkg_geometry_columns").fetchall()
    gc_tables = {r[0] for r in rows}
    ftypes = {t for t, dt in contents if dt == "features"}
    no_gc = [t for t in feats if t not in gc_tables]
    if no_gc:
        fails.append("feature table(s) without a gpkg_geometry_columns row: " + _short(no_gc))
    not_feat = [r[0] for r in rows if r[0] not in ftypes]
    if not_feat:
        fails.append("gpkg_geometry_columns rows for tables not registered as 'features': "
                     + _short(not_feat))
    issues = []
    for t, col, gtype, srs, z, m in rows:
        if t in objs and not column_exists(cursor, t, col):
            issues.append(f"{t}.{col} column missing")
        if (gtype or "").upper() not in GPKG_CORE_GEOMETRY_TYPES | GPKG_EXTENDED_GEOMETRY_TYPES:
            issues.append(f"{t}: geometry_type_name {gtype!r} invalid")
        if z not in (0, 1, 2) or m not in (0, 1, 2):
            issues.append(f"{t}: z={z} m={m} (allowed 0,1,2)")
        if srs_ids and srs not in srs_ids:
            issues.append(f"{t}: srs_id {srs} not in gpkg_spatial_ref_sys")
        if t in objs and not _has_integer_pk(cursor, t):
            issues.append(f"{t}: no single INTEGER PRIMARY KEY column")
    if issues:
        fails.append("feature definition issue(s): " + _short(issues))
    if not (no_gc or not_feat or issues):
        passes.append(f"features: {len(rows)} geometry column(s) — definitions, types, z/m, "
                      "srs references and primary keys ✓")


def _tiles(cursor, objs, contents, srs_ids, fails, passes):
    tile_like = [t for t, dt in contents if dt in ("tiles", "2d-gridded-coverage")]
    if not tile_like:
        return
    for tbl, cols in (("gpkg_tile_matrix_set", _COLS_TMS), ("gpkg_tile_matrix", _COLS_TM)):
        if tbl not in objs:
            fails.append(f"tile data present but {tbl} table missing")
            return
        miss = _missing_cols(cursor, tbl, cols)
        if miss:
            fails.append(f"{tbl} missing column(s): {', '.join(miss)}")
            return
    tms = {r[0]: r[1] for r in cursor.execute(
        "SELECT table_name, srs_id FROM gpkg_tile_matrix_set").fetchall()}
    issues = []
    for t in tile_like:
        if t not in tms:
            issues.append(f"{t}: no gpkg_tile_matrix_set row")
        elif srs_ids and tms[t] not in srs_ids:
            issues.append(f"{t}: tile matrix set srs_id {tms[t]} not in gpkg_spatial_ref_sys")
    bad_tm = cursor.execute(
        "SELECT table_name, zoom_level FROM gpkg_tile_matrix WHERE zoom_level < 0 "
        "OR matrix_width < 1 OR matrix_height < 1 OR tile_width < 1 OR tile_height < 1 "
        "OR pixel_x_size <= 0 OR pixel_y_size <= 0").fetchall()
    for t, z in bad_tm[:MAX_LISTED]:
        issues.append(f"{t} zoom {z}: gpkg_tile_matrix value out of range")
    tile_total = 0
    for t in tile_like:
        if t not in objs:
            continue
        miss = _missing_cols(cursor, t, _COLS_TILE)
        if miss:
            issues.append(f"{t}: tile table missing column(s) {', '.join(miss)}")
            continue
        q = _quote_ident(t)
        tile_total += cursor.execute(f"SELECT COUNT(*) FROM {q}").fetchone()[0]
        orphan = cursor.execute(
            f"SELECT COUNT(*) FROM {q} u LEFT JOIN gpkg_tile_matrix m "
            f"ON m.table_name=? AND m.zoom_level=u.zoom_level WHERE m.zoom_level IS NULL",
            (t,)).fetchone()[0]
        if orphan:
            issues.append(f"{t}: {orphan} tile(s) at a zoom_level not in gpkg_tile_matrix")
        oob = cursor.execute(
            f"SELECT COUNT(*) FROM {q} u JOIN gpkg_tile_matrix m "
            f"ON m.table_name=? AND m.zoom_level=u.zoom_level "
            f"WHERE u.tile_column < 0 OR u.tile_column >= m.matrix_width "
            f"OR u.tile_row < 0 OR u.tile_row >= m.matrix_height", (t,)).fetchone()[0]
        if oob:
            issues.append(f"{t}: {oob} tile(s) with tile_column/tile_row outside the matrix")
        dup = cursor.execute(
            f"SELECT COUNT(*) FROM (SELECT 1 FROM {q} GROUP BY zoom_level, tile_column, "
            f"tile_row HAVING COUNT(*) > 1)").fetchone()[0]
        if dup:
            issues.append(f"{t}: {dup} duplicated (zoom_level, tile_column, tile_row) key(s)")
    if issues:
        fails.append("tile definition issue(s): " + _short(issues))
    else:
        passes.append(f"tiles: {len(tile_like)} pyramid table(s), {tile_total} tile row(s) — "
                      "matrix set/matrix definitions, zoom references, column/row bounds, "
                      "unique tile keys ✓")


def _extensions(cursor, objs, fails, passes):
    if "gpkg_extensions" not in objs:
        return
    miss = _missing_cols(cursor, "gpkg_extensions", _COLS_EXT)
    if miss:
        fails.append(f"gpkg_extensions missing column(s): {', '.join(miss)}")
        return
    rows = cursor.execute(
        "SELECT table_name, column_name, extension_name, definition, scope "
        "FROM gpkg_extensions").fetchall()
    issues = []
    for t, col, name, defn, scope in rows:
        if scope not in ("read-write", "write-only"):
            issues.append(f"{name}: scope {scope!r}")
        if not name or not _EXT_NAME_RE.match(name):
            issues.append(f"extension_name {name!r} not '<author>_<extension>'")
        if not (defn or "").strip():
            issues.append(f"{name}: empty definition")
        if t is not None and t not in objs:
            issues.append(f"{name}: table_name {t!r} does not exist")
        elif t is not None and col is not None and not column_exists(cursor, t, col):
            issues.append(f"{name}: column {t}.{col} does not exist")
        if t is None and col is not None:
            issues.append(f"{name}: column_name set while table_name is NULL")
    if issues:
        fails.append("gpkg_extensions issue(s): " + _short(issues))
    else:
        passes.append(f"extensions: {len(rows)} row(s) — names, scopes, definitions, "
                      "table/column references ✓")


def _metadata(cursor, objs, fails, passes):
    has_md, has_ref = "gpkg_metadata" in objs, "gpkg_metadata_reference" in objs
    if not has_md and not has_ref:
        return
    if has_ref and not has_md:
        fails.append("gpkg_metadata_reference present without gpkg_metadata")
        return
    miss = _missing_cols(cursor, "gpkg_metadata", _COLS_MD)
    if miss:
        fails.append(f"gpkg_metadata missing column(s): {', '.join(miss)}")
        return
    issues = []
    md = cursor.execute("SELECT id, md_scope FROM gpkg_metadata").fetchall()
    ids = {r[0] for r in md}
    bad_scope = [f"id={r[0]}:{r[1]!r}" for r in md if r[1] not in _MD_SCOPES]
    if bad_scope:
        issues.append("md_scope not in the GeoPackage scope list: " + _short(bad_scope))
    nref = 0
    if has_ref:
        miss = _missing_cols(cursor, "gpkg_metadata_reference", _COLS_MDR)
        if miss:
            fails.append(f"gpkg_metadata_reference missing column(s): {', '.join(miss)}")
            return
        refs = cursor.execute(
            "SELECT reference_scope, table_name, column_name, row_id_value, timestamp, "
            "md_file_id, md_parent_id FROM gpkg_metadata_reference").fetchall()
        nref = len(refs)
        for sc, t, col, rid, ts, fid, pid in refs:
            if sc not in _REF_SCOPES:
                issues.append(f"reference_scope {sc!r}")
            if sc == "geopackage" and t is not None:
                issues.append("geopackage-scope reference with table_name set")
            if sc != "geopackage" and t is not None and t not in objs:
                issues.append(f"reference to missing table {t!r}")
            if sc in ("column", "row/col") and not col:
                issues.append(f"{sc}-scope reference without column_name")
            if sc in ("table", "geopackage", "row") and col is not None:
                issues.append(f"{sc}-scope reference with column_name set")
            if sc in ("row", "row/col") and rid is None:
                issues.append(f"{sc}-scope reference without row_id_value")
            if ts is not None and not _TS_RE.match(str(ts)):
                issues.append(f"timestamp {ts!r} not ISO 8601 UTC")
            if fid not in ids:
                issues.append(f"md_file_id {fid} not in gpkg_metadata")
            if pid is not None and pid not in ids:
                issues.append(f"md_parent_id {pid} not in gpkg_metadata")
    if issues:
        fails.append("metadata issue(s): " + _short(issues))
    else:
        passes.append(f"metadata: {len(md)} document(s), {nref} reference(s) — scopes, "
                      "references and timestamps ✓")


def options_subset(cursor):
    fails, passes = [], []
    objs = _objects(cursor)
    if "gpkg_contents" not in objs:
        return ["gpkg_contents table missing"], passes
    contents = [(r[0], (r[1] or "").strip()) for r in cursor.execute(
        "SELECT table_name, data_type FROM gpkg_contents").fetchall()]
    srs_ids = set()
    if "gpkg_spatial_ref_sys" in objs:
        srs_ids = {r[0] for r in cursor.execute(
            "SELECT srs_id FROM gpkg_spatial_ref_sys").fetchall()}
    other = sorted({dt for _, dt in contents if dt not in _CORE_DATA_TYPES})
    if other:
        passes.append("extension-defined data_type value(s) present: " + _short(other)
                      + " (not evaluated by the core Options subset)")
    attr = [t for t, dt in contents if dt == "attributes" and t in objs]
    for t in attr:
        if not _has_integer_pk(cursor, t):
            fails.append(f"attributes table {t}: no single INTEGER PRIMARY KEY column")
    _features(cursor, objs, contents, srs_ids, fails, passes)
    _tiles(cursor, objs, contents, srs_ids, fails, passes)
    _extensions(cursor, objs, fails, passes)
    _metadata(cursor, objs, fails, passes)
    if not passes and not fails:
        passes.append("no Options-class tables present")
    return fails, passes
