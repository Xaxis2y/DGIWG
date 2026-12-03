# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026 Eui Soo SON
"""
DGIWG Validator v1.72 — Local Self-Test Harness (Anaconda Prompt)
=================================================================

Run this from the project folder (the folder containing dgiwg_validator/).

RECOMMENDED SETUP (Anaconda Prompt) — always use a dedicated environment,
NEVER install packages into the base environment.  Installing into `base`
is the single most common cause of dependency conflicts and unexplained
runtime failures on these machines:

    conda create -n dgiwg_test python=3.11 -y
    conda activate dgiwg_test
    pip install shapely Pillow pyproj lxml
    cd <your folder>\\DGIWG_GeoPackage_Validator_v1.72
    python run_local_tests.py

The script:
  1. Generates 3 synthetic GeoPackages using ONLY the Python stdlib
     (embedded base64 PNG/WEBP tiles, hand-built WKB geometry — no GDAL,
     no shapely, no Pillow required for generation).
       good_tiles.gpkg — well-formed EPSG:3857 pyramid + DMF metadata
       bad_mixed.gpkg  — 10+ deliberate violations
       features.gpkg   — EPSG:4326 features, valid + bowtie polygon,
                         no rtree, no extensions/metadata tables
  2. Runs the validator on them in --offline mode.
  3. Compares every produced requirement status against an expectation
     table (adjusted automatically for missing optional libraries).
  4. Checks --fail-fast exit code and invalid-file skip handling.
  5. Regression tests carried over from v1.59:
       • version stamp is consistent in package, VERSION.txt, launcher, and JSON schema
       • Req 4 returns PASS (not PASS*) when no optional extensions exist
       • --quiet emits no report-written chatter
       • every manual-check entry is a uniform 4-tuple
       • the conformance-scope banner is present in per-file and rollup HTML
       • Req 18 always states whether XSD validation ran
       • lxml is probed and reported as an optional library
       • current QUICKSTART, manual, packager, cache, and launcher exist
  6. NEW IN v1.60 — regression tests for this release's fixes:
       • _decode_gpkg_geom_header() derives Z/M from the WKB type code, not
         from the flags byte (the v1.59 decoder fails this test)
       • a 2D feature table written WITH XY envelopes — the case that produced
         the false failure — reports no Req 24 Z/M mismatch end to end
       • Req 33 gives a readable FAIL, not a generic exception, when a gridded
         file has no gpkg_extensions table
       • net._http_get / _http_head refuse to touch the network under --offline
       • rollup.py has no __main__ guard calling an undefined main()
       • package_release.py never bundles a "_superseded_*"/"_to_delete_*"
         housekeeping folder into the staged release or the zip
  7. Writes a detailed step-by-step log:  local_test_log_<timestamp>.txt

Exit code: 0 = all assertions passed, 1 = one or more failures.
Send the generated log file back for review if anything fails.
"""
import os
import io
import re
import sys
import json
import glob
import math
import base64
import sqlite3
import struct
import subprocess
import datetime
import shutil
import uuid
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
# OneDrive/endpoint scanners can hold files in a previous source-tree test
# directory open.  Use a unique system temporary directory for generated test
# GeoPackages and reports so a rerun never depends on deleting that directory.
TEST_ROOT = os.path.join(
    tempfile.gettempdir(),
    f"dgiwg_validator_v169_{os.getpid()}_{datetime.datetime.now():%Y%m%d_%H%M%S}",
)
GPKG_DIR = os.path.join(TEST_ROOT, "test_gpkg")
REPORT_DIR = os.path.join(TEST_ROOT, "reports")
LOG_PATH = os.path.join(
    HERE, f"local_test_log_{datetime.datetime.now():%Y%m%d_%H%M%S}.txt"
)

_LOG_FH = None


def log(msg, echo=True):
    """Append a timestamped line to the log file (and stdout)."""
    global _LOG_FH
    line = f"[{datetime.datetime.now():%H:%M:%S}] {msg}"
    if _LOG_FH is None:
        _LOG_FH = open(LOG_PATH, "w", encoding="utf-8")
    _LOG_FH.write(line + "\n")
    _LOG_FH.flush()
    if echo:
        print(line)


# ──────────────────────────────────────────────────────────────────────────────
# Embedded binary assets (base64) — no image library needed for generation
# ──────────────────────────────────────────────────────────────────────────────
PNG_256 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAQAAAAEAAQMAAABmvDolAAAAA1BMVEUAAACnej3aAAAAH0lEQVR4"
    "nO3BAQ0AAADCoPdPbQ43oAAAAAAAAAAAvg0hAAAB8Wch7gAAAABJRU5ErkJggg=="
)
PNG_512 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAgAAAAIAAQMAAADOtka5AAAAA1BMVEUAAACnej3aAAAANklEQVR4"
    "nO3BAQEAAACCIP+vbkhAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB8G4IAAAHSeInw"
    "AAAAAElFTkSuQmCC"
)
WEBP_512 = base64.b64decode(
    "UklGRggCAABXRUJQVlA4IPwBAABQOgCdASoAAgACPm02mUmkIyKhIAgAgA2JaW7hd2EbQAnsA99s"
    "nIe+2TkPfbJyHvtk5D32ych77ZOQ99snIe+2TkPfbJyHvtk5D32ych77ZOQ99snIe+2TkPfbJyHv"
    "tk5D32ych77ZOQ99snIe+2TkPfbJyHvtk5D32ych77ZOQ99snIe+2TkPfbJyHvtk5D32ych77ZOQ"
    "99snIe+2TkPfbJyHvtk5D32ych77ZOQ99snIe+2TkPfbJyHvtk5D32ych77ZOQ99snIe+2TkPfbJ"
    "yHvtk5D32ych77ZOQ99snIe+2TkPfbJyHvtk5D32ych77ZOQ99snIe+2TkPfbJyHvtk5D32ych77"
    "ZOQ99snIe+2TkPfbJyHvtk5D32ych77ZOQ99snIe+2TkPfbJyHvtk5D32ych77ZOQ99snIe+2TkP"
    "fbJyHvtk5D32ych77ZOQ99snIe+2TkPfbJyHvtk5D32ych77ZOQ99snIe+2TkPfbJyHvtk5D32yc"
    "h77ZOQ99snIe+2TkPfbJyHvtk5D32ych77ZOQ99snIe+2TkPfbJyHvtk5D32ych77ZOQ99snIe+2"
    "TkPfbJyHvtk5D32ych77ZOQ99snIe+2TkPfbJyHvtk5D32ych6wAAP7/54AAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAA"
)

WKT2_3857 = (
    'PROJCRS["WGS 84 / Pseudo-Mercator",BASEGEOGCRS["WGS 84",'
    'ENSEMBLE["World Geodetic System 1984 ensemble",'
    'MEMBER["World Geodetic System 1984 (Transit)"],'
    'MEMBER["World Geodetic System 1984 (G2296)"],'
    'ELLIPSOID["WGS 84",6378137,298.257223563,LENGTHUNIT["metre",1]],'
    'ENSEMBLEACCURACY[2.0]],PRIMEM["Greenwich",0,'
    'ANGLEUNIT["degree",0.0174532925199433]],ID["EPSG",4326]],'
    'CONVERSION["Popular Visualisation Pseudo-Mercator",'
    'METHOD["Popular Visualisation Pseudo Mercator",ID["EPSG",1024]],'
    'PARAMETER["Latitude of natural origin",0,'
    'ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8801]],'
    'PARAMETER["Longitude of natural origin",0,'
    'ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8802]],'
    'PARAMETER["False easting",0,LENGTHUNIT["metre",1],ID["EPSG",8806]],'
    'PARAMETER["False northing",0,LENGTHUNIT["metre",1],ID["EPSG",8807]]],'
    'CS[Cartesian,2],AXIS["easting (X)",east,ORDER[1],'
    'LENGTHUNIT["metre",1]],AXIS["northing (Y)",north,ORDER[2],'
    'LENGTHUNIT["metre",1]],USAGE[SCOPE["Web mapping and visualisation."],'
    'AREA["World between 85.06 S and 85.06 N."],BBOX[-85.06,-180,85.06,180]],'
    'ID["EPSG",3857]]'
)

WKT2_4326 = (
    'GEOGCRS["WGS 84",ENSEMBLE["World Geodetic System 1984 ensemble",'
    'MEMBER["World Geodetic System 1984 (Transit)"],'
    'MEMBER["World Geodetic System 1984 (G2296)"],'
    'ELLIPSOID["WGS 84",6378137,298.257223563,LENGTHUNIT["metre",1]],'
    'ENSEMBLEACCURACY[2.0]],PRIMEM["Greenwich",0,'
    'ANGLEUNIT["degree",0.0174532925199433]],CS[ellipsoidal,2],'
    'AXIS["geodetic latitude (Lat)",north,ORDER[1],'
    'ANGLEUNIT["degree",0.0174532925199433]],'
    'AXIS["geodetic longitude (Lon)",east,ORDER[2],'
    'ANGLEUNIT["degree",0.0174532925199433]],'
    'USAGE[SCOPE["Horizontal component of 3D system."],AREA["World."],'
    'BBOX[-90,-180,90,180]],ID["EPSG",4326]]'
)

WKT1_27700 = (
    'PROJCS["OSGB36 / British National Grid",GEOGCS["OSGB36",'
    'DATUM["Ordnance_Survey_of_Great_Britain_1936",'
    'SPHEROID["Airy 1830",6377563.396,299.3249646]],'
    'PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]],'
    'PROJECTION["Transverse_Mercator"],UNIT["metre",1],'
    'AUTHORITY["EPSG","27700"]]'
)

def _dmf_xml(scope="dataset", title="DGIWG validator test product"):
    """(v1.70) ISO 19139 DMF test record.  Each call gets its own
    fileIdentifier, and hierarchyLevel matches the gpkg_metadata.md_scope the
    record is stored under (audit A-5 / A-6: v1.69 reused one stub record with
    a CharacterString inside identificationInfo for both scopes)."""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<gmd:MD_Metadata xmlns:gmd="http://www.isotc211.org/2005/gmd"
                 xmlns:gco="http://www.isotc211.org/2005/gco">
  <gmd:fileIdentifier><gco:CharacterString>{uuid.uuid4()}</gco:CharacterString></gmd:fileIdentifier>
  <gmd:language><gco:CharacterString>eng</gco:CharacterString></gmd:language>
  <gmd:characterSet>
    <gmd:MD_CharacterSetCode codeList="http://www.isotc211.org/2005/resources/Codelist/gmxCodelists.xml#MD_CharacterSetCode"
                             codeListValue="utf8">utf8</gmd:MD_CharacterSetCode>
  </gmd:characterSet>
  <gmd:hierarchyLevel>
    <gmd:MD_ScopeCode codeList="http://www.isotc211.org/2005/resources/Codelist/gmxCodelists.xml#MD_ScopeCode"
                      codeListValue="{scope}">{scope}</gmd:MD_ScopeCode>
  </gmd:hierarchyLevel>
  <gmd:contact>
    <gmd:CI_ResponsibleParty>
      <gmd:organisationName><gco:CharacterString>Test Org</gco:CharacterString></gmd:organisationName>
      <gmd:role>
        <gmd:CI_RoleCode codeList="http://www.isotc211.org/2005/resources/Codelist/gmxCodelists.xml#CI_RoleCode"
                         codeListValue="pointOfContact">pointOfContact</gmd:CI_RoleCode>
      </gmd:role>
    </gmd:CI_ResponsibleParty>
  </gmd:contact>
  <gmd:dateStamp><gco:Date>2026-08-01</gco:Date></gmd:dateStamp>
  <gmd:identificationInfo>
    <gmd:MD_DataIdentification>
      <gmd:citation>
        <gmd:CI_Citation>
          <gmd:title><gco:CharacterString>{title}</gco:CharacterString></gmd:title>
          <gmd:date>
            <gmd:CI_Date>
              <gmd:date><gco:Date>2026-08-01</gco:Date></gmd:date>
              <gmd:dateType>
                <gmd:CI_DateTypeCode codeList="http://www.isotc211.org/2005/resources/Codelist/gmxCodelists.xml#CI_DateTypeCode"
                                     codeListValue="creation">creation</gmd:CI_DateTypeCode>
              </gmd:dateType>
            </gmd:CI_Date>
          </gmd:date>
        </gmd:CI_Citation>
      </gmd:citation>
      <gmd:abstract><gco:CharacterString>Synthetic regression product.</gco:CharacterString></gmd:abstract>
      <gmd:language><gco:CharacterString>eng</gco:CharacterString></gmd:language>
    </gmd:MD_DataIdentification>
  </gmd:identificationInfo>
</gmd:MD_Metadata>"""


DMF_XML = _dmf_xml("dataset")
DMF_XML_SERIES = _dmf_xml("series", "DGIWG validator test series")


# ──────────────────────────────────────────────────────────────────────────────
# Stdlib-only geometry builders
# ──────────────────────────────────────────────────────────────────────────────
def wkb_polygon(rings):
    """Build little-endian WKB for a POLYGON from [[(x, y), ...], ...]."""
    out = [b"\x01", struct.pack("<I", 3), struct.pack("<I", len(rings))]
    for ring in rings:
        out.append(struct.pack("<I", len(ring)))
        for x, y in ring:
            out.append(struct.pack("<dd", x, y))
    return b"".join(out)


def gpkg_geom_blob(wkb, srs_id):
    """GeoPackage geometry BLOB: GP header (no envelope, LE) + WKB."""
    return b"GP" + bytes([0, 0x01]) + struct.pack("<i", srs_id) + wkb


# ──────────────────────────────────────────────────────────────────────────────
# GeoPackage generators (pure sqlite3)
# ──────────────────────────────────────────────────────────────────────────────
def base_schema(conn, valid_version=True):
    c = conn.cursor()
    c.execute("PRAGMA application_id = %d" % (0x47504B47 if valid_version else 0x47503132))
    c.execute("PRAGMA user_version = %d" % (10400 if valid_version else 10300))
    c.executescript("""
    CREATE TABLE gpkg_spatial_ref_sys (
      srs_name TEXT NOT NULL, srs_id INTEGER PRIMARY KEY,
      organization TEXT NOT NULL, organization_coordsys_id INTEGER NOT NULL,
      definition TEXT NOT NULL, description TEXT);
    CREATE TABLE gpkg_contents (
      table_name TEXT PRIMARY KEY, data_type TEXT NOT NULL,
      identifier TEXT UNIQUE, description TEXT DEFAULT '',
      last_change DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
      min_x DOUBLE, min_y DOUBLE, max_x DOUBLE, max_y DOUBLE,
      srs_id INTEGER);
    """)
    c.execute("""INSERT INTO gpkg_spatial_ref_sys VALUES
      ('Undefined cartesian SRS', -1, 'NONE', -1, 'undefined', 'undefined cartesian'),
      ('Undefined geographic SRS', 0, 'NONE', 0, 'undefined', 'undefined geographic')""")
    return c


def make_good_tiles(path):
    log(f"STEP: generating {os.path.basename(path)} (conformant tile pyramid)")
    if os.path.exists(path):
        os.remove(path)
    conn = sqlite3.connect(path)
    c = base_schema(conn, valid_version=True)
    c.execute("ALTER TABLE gpkg_spatial_ref_sys ADD COLUMN definition_12_063 TEXT NOT NULL DEFAULT 'undefined'")
    c.execute("INSERT INTO gpkg_spatial_ref_sys "
              "(srs_name, srs_id, organization, organization_coordsys_id, definition, description, definition_12_063) "
              "VALUES ('http://www.opengis.net/def/crs/EPSG/0/3857', 3857, 'EPSG', 3857, ?, 'Web Mercator', ?)",
              (WKT2_3857, WKT2_3857))
    # v1.66: OGC GeoPackage Base requires the EPSG:4326 row (Req 1 native subset)
    c.execute("INSERT INTO gpkg_spatial_ref_sys "
              "(srs_name, srs_id, organization, organization_coordsys_id, definition, description, definition_12_063) "
              "VALUES ('http://www.opengis.net/def/crs/EPSG/0/4326', 4326, 'EPSG', 4326, ?, 'World Geodetic System 1984', ?)",
              (WKT2_4326, WKT2_4326))
    c.executescript("""
    CREATE TABLE gpkg_tile_matrix_set (
      table_name TEXT PRIMARY KEY, srs_id INTEGER NOT NULL,
      min_x DOUBLE NOT NULL, min_y DOUBLE NOT NULL,
      max_x DOUBLE NOT NULL, max_y DOUBLE NOT NULL);
    CREATE TABLE gpkg_tile_matrix (
      table_name TEXT NOT NULL, zoom_level INTEGER NOT NULL,
      matrix_width INTEGER NOT NULL, matrix_height INTEGER NOT NULL,
      tile_width INTEGER NOT NULL, tile_height INTEGER NOT NULL,
      pixel_x_size DOUBLE NOT NULL, pixel_y_size DOUBLE NOT NULL,
      CONSTRAINT pk_ttm PRIMARY KEY (table_name, zoom_level));
    CREATE TABLE osm_tiles (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      zoom_level INTEGER NOT NULL, tile_column INTEGER NOT NULL,
      tile_row INTEGER NOT NULL, tile_data BLOB NOT NULL,
      UNIQUE (zoom_level, tile_column, tile_row));
    CREATE TABLE gpkg_extensions (
      table_name TEXT, column_name TEXT, extension_name TEXT NOT NULL,
      definition TEXT NOT NULL, scope TEXT NOT NULL,
      CONSTRAINT ge_tce UNIQUE (table_name, column_name, extension_name));
    CREATE TABLE gpkg_metadata (
      id INTEGER PRIMARY KEY, md_scope TEXT NOT NULL DEFAULT 'dataset',
      md_standard_uri TEXT NOT NULL, mime_type TEXT NOT NULL DEFAULT 'text/xml',
      metadata TEXT NOT NULL DEFAULT '');
    CREATE TABLE gpkg_metadata_reference (
      reference_scope TEXT NOT NULL, table_name TEXT, column_name TEXT,
      row_id_value INTEGER, timestamp DATETIME NOT NULL,
      md_file_id INTEGER NOT NULL, md_parent_id INTEGER);
    """)
    ext = 20037508.342789244
    c.execute("INSERT INTO gpkg_tile_matrix_set VALUES ('osm_tiles', 3857, ?, ?, ?, ?)",
              (-ext, -ext, ext, ext))
    c.execute("INSERT INTO gpkg_contents (table_name, data_type, identifier, min_x, min_y, max_x, max_y, srs_id, last_change) "
              "VALUES ('osm_tiles', 'tiles', 'osm_tiles', ?, ?, ?, ?, 3857, '2026-08-01T00:00:00Z')",
              (-ext, -ext, ext, ext))
    pz0 = 2 * math.pi * 6378137.0 / 256
    for z in range(0, 3):
        n = 2 ** z
        px = pz0 / (2 ** z)
        c.execute("INSERT INTO gpkg_tile_matrix VALUES ('osm_tiles', ?, ?, ?, 256, 256, ?, ?)",
                  (z, n, n, px, px))
        for col in range(n):
            for row in range(n):
                c.execute("INSERT INTO osm_tiles (zoom_level, tile_column, tile_row, tile_data) "
                          "VALUES (?,?,?,?)", (z, col, row, PNG_256))
    c.executescript("""
    INSERT INTO gpkg_extensions VALUES
      ('gpkg_metadata', NULL, 'gpkg_metadata',
       'http://www.geopackage.org/spec121/#extension_metadata', 'read-write'),
      ('gpkg_metadata_reference', NULL, 'gpkg_metadata',
       'http://www.geopackage.org/spec121/#extension_metadata', 'read-write'),
      ('gpkg_spatial_ref_sys', 'definition_12_063', 'gpkg_crs_wkt',
       'http://www.geopackage.org/spec121/#extension_crs_wkt', 'read-write');
    """)
    c.execute("INSERT INTO gpkg_metadata (id, md_scope, md_standard_uri, mime_type, metadata) "
              "VALUES (1, 'dataset', 'https://dgiwg.org/std/dmf/2.0', 'text/xml', ?)", (DMF_XML,))
    c.execute("INSERT INTO gpkg_metadata (id, md_scope, md_standard_uri, mime_type, metadata) "
              "VALUES (2, 'series', 'https://dgiwg.org/std/dmf/2.0', 'text/xml', ?)", (DMF_XML_SERIES,))
    c.execute("INSERT INTO gpkg_metadata_reference VALUES "
              "('geopackage', NULL, NULL, NULL, '2026-08-01T00:00:00Z', 1, NULL)")
    c.execute("INSERT INTO gpkg_metadata_reference VALUES "
              "('table', 'osm_tiles', NULL, NULL, '2026-08-01T00:00:00Z', 2, 1)")
    conn.commit()
    conn.close()
    log(f"  created ({os.path.getsize(path)} bytes)")


def make_bad_mixed(path):
    log(f"STEP: generating {os.path.basename(path)} (deliberate violations)")
    if os.path.exists(path):
        os.remove(path)
    conn = sqlite3.connect(path)
    c = base_schema(conn, valid_version=False)   # violations: legacy GP12 and old user_version
    c.execute("INSERT INTO gpkg_spatial_ref_sys VALUES "
              "('OSGB36 / British National Grid', 27700, 'EPSG', 27700, ?, NULL)",
              (WKT1_27700,))                     # violation: CRS 27700 is not allowed
    c.executescript("""
    CREATE TABLE gpkg_tile_matrix_set (
      table_name TEXT PRIMARY KEY, srs_id INTEGER NOT NULL,
      min_x DOUBLE NOT NULL, min_y DOUBLE NOT NULL,
      max_x DOUBLE NOT NULL, max_y DOUBLE NOT NULL);
    CREATE TABLE gpkg_tile_matrix (
      table_name TEXT NOT NULL, zoom_level INTEGER NOT NULL,
      matrix_width INTEGER NOT NULL, matrix_height INTEGER NOT NULL,
      tile_width INTEGER NOT NULL, tile_height INTEGER NOT NULL,
      pixel_x_size DOUBLE NOT NULL, pixel_y_size DOUBLE NOT NULL,
      CONSTRAINT pk_ttm PRIMARY KEY (table_name, zoom_level));
    CREATE TABLE uk_tiles (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      zoom_level INTEGER NOT NULL, tile_column INTEGER NOT NULL,
      tile_row INTEGER NOT NULL, tile_data BLOB NOT NULL);
    CREATE TABLE gpkg_extensions (
      table_name TEXT, column_name TEXT, extension_name TEXT NOT NULL,
      definition TEXT NOT NULL, scope TEXT NOT NULL);
    """)
    # violations: disallowed gdal_nw extension + invalid scope value
    c.execute("INSERT INTO gpkg_extensions VALUES "
              "('uk_tiles', NULL, 'gdal_nw', 'GDAL no-write lock', 'bogus-scope')")
    c.execute("INSERT INTO gpkg_tile_matrix_set VALUES ('uk_tiles', 27700, 0, 0, 700000, 1300000)")
    # violation: last_change not ISO 8601
    c.execute("INSERT INTO gpkg_contents (table_name, data_type, identifier, min_x, min_y, max_x, max_y, srs_id, last_change) "
              "VALUES ('uk_tiles', 'tiles', 'uk_tiles', 0, 0, 700000, 1300000, 27700, 'not-a-date')")
    # violations: 512x512 declared+stored, zoom gap 0->2, non-factor-2 pixel sizes
    c.execute("INSERT INTO gpkg_tile_matrix VALUES ('uk_tiles', 0, 1, 1, 512, 512, 2734.375, 2734.375)")
    c.execute("INSERT INTO gpkg_tile_matrix VALUES ('uk_tiles', 2, 4, 4, 512, 512, 911.458333, 911.458333)")
    c.execute("INSERT INTO uk_tiles (zoom_level, tile_column, tile_row, tile_data) VALUES (0,0,0,?)", (PNG_512,))
    # violation: WEBP tile blob
    c.execute("INSERT INTO uk_tiles (zoom_level, tile_column, tile_row, tile_data) VALUES (2,0,0,?)", (WEBP_512,))
    # violation: no gpkg_metadata / gpkg_metadata_reference at all
    conn.commit()
    conn.close()
    log(f"  created ({os.path.getsize(path)} bytes)")


def make_features(path):
    log(f"STEP: generating {os.path.basename(path)} (features, invalid geometry)")
    if os.path.exists(path):
        os.remove(path)
    conn = sqlite3.connect(path)
    c = base_schema(conn, valid_version=True)
    c.execute("INSERT INTO gpkg_spatial_ref_sys VALUES "
              "('http://www.opengis.net/def/crs/EPSG/0/4326', 4326, 'EPSG', 4326, ?, 'World Geodetic System 1984')",
              (WKT2_4326,))
    c.executescript("""
    CREATE TABLE gpkg_geometry_columns (
      table_name TEXT NOT NULL, column_name TEXT NOT NULL,
      geometry_type_name TEXT NOT NULL, srs_id INTEGER NOT NULL,
      z TINYINT NOT NULL, m TINYINT NOT NULL,
      CONSTRAINT pk_geom_cols PRIMARY KEY (table_name, column_name));
    CREATE TABLE parcels (
      fid INTEGER PRIMARY KEY AUTOINCREMENT,
      geom BLOB, name TEXT, status TEXT);
    """)
    c.execute("INSERT INTO gpkg_geometry_columns VALUES ('parcels','geom','POLYGON',4326,0,0)")
    c.execute("INSERT INTO gpkg_contents (table_name, data_type, identifier, min_x, min_y, max_x, max_y, srs_id, last_change) "
              "VALUES ('parcels','features','parcels',0,0,2,2,4326,'2026-08-01T00:00:00Z')")
    valid = wkb_polygon([[(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)]])
    bowtie = wkb_polygon([[(0, 0), (2, 2), (2, 0), (0, 2), (0, 0)]])  # self-intersecting
    for wkb, name in ((valid, "ok"), (bowtie, "bowtie")):
        c.execute("INSERT INTO parcels (geom, name) VALUES (?, ?)",
                  (gpkg_geom_blob(wkb, 4326), name))
    # violations: no rtree, no gpkg_extensions, no metadata tables,
    #             'status' column 100% NULL
    conn.commit()
    conn.close()
    log(f"  created ({os.path.getsize(path)} bytes)")


# ──────────────────────────────────────────────────────────────────────────────
# Test driver
# ──────────────────────────────────────────────────────────────────────────────
def have(mod):
    try:
        __import__(mod)
        return True
    except Exception:
        return False


def run_validator(args):
    cmd = [sys.executable, "-m", "dgiwg_validator"] + args
    log(f"STEP: running {' '.join(cmd)}")
    env = dict(os.environ)
    env["PYTHONPATH"] = HERE + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    # The validator emits UTF-8 status icons and diagnostic punctuation.  Do
    # not let the Windows console code page (for example cp949) terminate the
    # reader thread before the test harness can inspect the exit code.
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        cwd=HERE,
    )
    for line in ((proc.stdout or "") + (proc.stderr or "")).splitlines():
        log(f"  | {line}", echo=False)
    log(f"  exit code = {proc.returncode}")
    return proc


def main():
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass
    failures = []
    checks = 0

    log("=" * 70)
    log("DGIWG Validator local self-test")
    log(f"Python     : {sys.version.split()[0]}  ({sys.executable})")
    log(f"Project dir: {HERE}")
    sys.path.insert(0, HERE)
    try:
        import dgiwg_validator
        log(f"Validator  : v{dgiwg_validator.__version__}")
    except Exception as exc:
        log(f"FATAL: cannot import dgiwg_validator package: {exc}")
        sys.exit(1)

    EXPECTED_VERSION = "1.72"
    libs = {m: have(m) for m in ("shapely", "PIL", "pyproj", "lxml")}
    log(f"Optional libs: " + ", ".join(f"{k}={'OK' if v else 'MISSING'}"
                                        for k, v in libs.items()))
    if not all(libs.values()):
        log("NOTE: missing libs reduce check depth. In your dedicated conda env run:")
        log("      pip install shapely Pillow pyproj lxml")

    # 1. Generate test data ---------------------------------------------------
    if os.path.isdir(TEST_ROOT):
        shutil.rmtree(TEST_ROOT)
    os.makedirs(GPKG_DIR)
    make_good_tiles(os.path.join(GPKG_DIR, "good_tiles.gpkg"))
    make_bad_mixed(os.path.join(GPKG_DIR, "bad_mixed.gpkg"))
    make_features(os.path.join(GPKG_DIR, "features.gpkg"))
    with open(os.path.join(GPKG_DIR, "junk.gpkg"), "w") as fh:
        fh.write("this is not a sqlite database")   # must be skipped gracefully

    # 2. Batch run ------------------------------------------------------------
    proc = run_validator(["--offline", "--no-install", "--quiet",
                          "--output-dir", REPORT_DIR, GPKG_DIR])
    checks += 1
    # v1.69 (audit M-1): an invalid file is now reported as NON-CONFORMANT (Req 1 FAIL,
    # exit 1) with its own report, instead of being skipped (exit 2, no report).
    if proc.returncode != 1:
        failures.append(f"batch run exit code {proc.returncode} (expected 1 because junk.gpkg is reported NON-CONFORMANT)")
    checks += 1
    if "not a valid" not in (proc.stdout + proc.stderr):
        failures.append("junk.gpkg was not reported as invalid")

    # 3. Load JSON reports ----------------------------------------------------
    reports = {}
    for jf in glob.glob(os.path.join(REPORT_DIR, "*_DGIWG_Report*.json")):
        data = json.load(open(jf, encoding="utf-8"))
        reports[data["file"]] = data
        log(f"  report loaded: {os.path.basename(jf)}  verdict={data['verdict']}")
    checks += 1
    if len(reports) != 4:
        failures.append(f"expected 4 JSON reports (3 files + junk.gpkg), found {len(reports)}")

    # 4. Expectation tables ---------------------------------------------------
    # v1.59 semantic changes reflected here:
    #   Req 4  — PASS when no optional extension is registered (was always PASS*)
    #   Req 18 — PASS only when lxml is present so the XSD stage actually ran;
    #            PASS* otherwise, because field checks alone are a partial result
    # v1.61 semantic changes (reason-coded PASS*; see RELEASE_NOTES_v1.61.md):
    #   Req 9, 10, 12, 28, 29, 33 — exhaustive checks now return PASS (not PASS*)
    #     on clean data; still FAIL on a genuine violation (see positive-control
    #     tests in the v1.61 section below).
    #   Req 14 — PASS when checked and clean; SKIPPED (not PASS*) when the file
    #     has no vector geometry columns AND no compound CRS in the SRS table —
    #     good_tiles.gpkg is tiles-only, so this now reads SKIPPED.
    #   Req 5  — the WEBP tile-format scan now honours --sample-size and
    #     returns bare PASS once the scan has covered every stored tile BLOB
    #     (not just a fixed first-10 sample); features.gpkg has no tile tables
    #     at all, so its scan trivially covers "everything" (zero to scan) and
    #     reads PASS, not PASS*.
    # v1.66 semantic changes (see RELEASE_NOTES_v1.66.md):
    #   Req 1/2 — native OGC Base/Options subset: PASS*/EXTERNAL_EVIDENCE when
    #             clean, FAIL on a violation (bad_mixed: GP12 id, no 4326 row,
    #             bad last_change, bad extension scope).
    #   Req 5/26 — every stored tile header is inspected by default -> PASS.
    #   Req 6   — automated (Table 8 has no Conditional entry) -> PASS.
    #   Req 8   — good_tiles is exactly OGC WebMercatorQuad -> PASS.
    #   N/A     — requirements that do not apply now read N/A, not SKIPPED.
    exp_good = {1: "PASS*", 2: "PASS*", 3: "PASS", 4: "PASS", 5: "PASS", 6: "PASS",
                7: "PASS", 8: "PASS", 13: "PASS*",
                18: "PASS*",
                19: "PASS", 21: "PASS", 22: "PASS", 25: "PASS", 26: "PASS", 27: "PASS",
                30: "PASS", 24: "PASS" if libs["shapely"] else "PASS*",
                28: "PASS",
                9: "N/A", 10: "N/A", 12: "N/A", 14: "N/A", 29: "N/A", 33: "N/A"}
    exp_bad = {1: "FAIL", 2: "FAIL", 3: "FAIL", 5: "FAIL", 7: "FAIL", 8: "FAIL", 13: "FAIL",
               18: "FAIL", 19: "FAIL", 25: "FAIL", 26: "FAIL", 27: "FAIL"}
    exp_feat = {1: "PASS*", 2: "PASS*", 3: "FAIL", 4: "PASS", 5: "PASS", 6: "PASS", 9: "PASS",
                24: "FAIL" if libs["shapely"] else "PASS*",
                18: "FAIL", 19: "FAIL", 26: "N/A"}
    tables = {"good_tiles.gpkg": exp_good,
              "bad_mixed.gpkg": exp_bad,
              "features.gpkg": exp_feat}

    for fname, expect in tables.items():
        data = reports.get(fname)
        if not data:
            failures.append(f"{fname}: report missing")
            continue
        for req, want in expect.items():
            checks += 1
            got = data["requirements"].get(str(req), {}).get("status", "ABSENT")
            if got == want:
                log(f"  OK   {fname} Req {req}: {got}")
            else:
                failures.append(f"{fname} Req {req}: got {got}, expected {want}")
                log(f"  FAIL {fname} Req {req}: got {got}, expected {want}")
                log(f"       detail: {data['requirements'].get(str(req), {}).get('detail','')[:300]}",
                    echo=False)

    # verdict-level assertions
    checks += 3
    if reports.get("good_tiles.gpkg", {}).get("counts", {}).get("FAIL", 1) != 0:
        failures.append("good_tiles.gpkg has FAILs — should have none")
    if reports.get("bad_mixed.gpkg", {}).get("verdict") != "NON-CONFORMANT (automated checks)":
        failures.append("bad_mixed.gpkg verdict is not NON-CONFORMANT")
    if reports.get("features.gpkg", {}).get("verdict") != "NON-CONFORMANT (automated checks)":
        failures.append("features.gpkg verdict is not NON-CONFORMANT")

    # cascade root-cause note must fire for features.gpkg
    checks += 1
    if not reports.get("features.gpkg", {}).get("cascade_root_cause"):
        failures.append("features.gpkg: cascade_root_cause note missing")

    # 5. Rollup outputs -------------------------------------------------------
    for out in ("DGIWG_GPKG_FINAL_REPORT.html", "DGIWG_GPKG_FINAL_REPORT.csv"):
        checks += 1
        if not os.path.isfile(os.path.join(REPORT_DIR, out)):
            failures.append(f"rollup output missing: {out}")

    # 6. fail-fast exit code --------------------------------------------------
    proc_ff = run_validator(["--offline", "--no-install", "--quiet", "--fail-fast",
                             "--output-dir", os.path.join(TEST_ROOT, "ff"),
                             os.path.join(GPKG_DIR, "bad_mixed.gpkg")])
    checks += 1
    if proc_ff.returncode != 1:
        failures.append(f"--fail-fast exit code {proc_ff.returncode} (expected 1)")

    # ─────────────────────────────────────────────────────────────────────────
    # v1.59 REGRESSION TESTS
    # ─────────────────────────────────────────────────────────────────────────

    # 7. Version stamp consistency -------------------------------------------
    log("STEP: v1.59 — version stamp consistency")
    checks += 1
    if dgiwg_validator.__version__ != EXPECTED_VERSION:
        failures.append(f"package __version__ is {dgiwg_validator.__version__}, "
                        f"expected {EXPECTED_VERSION}")
    else:
        log(f"  OK   package __version__ = {EXPECTED_VERSION}")

    checks += 1
    _launcher = os.path.join(HERE, f"DGIWG_Validator_v{EXPECTED_VERSION.replace('.', '_')}.py")
    if not os.path.isfile(_launcher):
        failures.append(f"launcher missing: {os.path.basename(_launcher)}")
    else:
        log(f"  OK   launcher present: {os.path.basename(_launcher)}")

    checks += 1
    _vtxt = os.path.join(HERE, "VERSION.txt")
    if not os.path.isfile(_vtxt):
        failures.append("VERSION.txt missing")
    else:
        _vraw = open(_vtxt, encoding="utf-8").read()
        if EXPECTED_VERSION not in _vraw:
            failures.append(f"VERSION.txt does not mention {EXPECTED_VERSION}")
        else:
            log(f"  OK   VERSION.txt states {EXPECTED_VERSION}")

    checks += 1
    _schema_versions = {d.get("schema_version") for d in reports.values()}
    if _schema_versions != {EXPECTED_VERSION}:
        failures.append(f"JSON schema_version = {_schema_versions}, "
                        f"expected {{'{EXPECTED_VERSION}'}}")
    else:
        log(f"  OK   JSON schema_version = {EXPECTED_VERSION} in all reports")

    checks += 1
    _pv = run_validator(["--version"])
    if EXPECTED_VERSION not in (_pv.stdout + _pv.stderr):
        failures.append(f"--version did not report {EXPECTED_VERSION}")
    else:
        log(f"  OK   --version reports {EXPECTED_VERSION}")

    # 8. --quiet is actually quiet -------------------------------------------
    # v1.58 printed "HTML report written:" / "Rollup HTML written:" /
    # "Rollup CSV  written:" regardless of --quiet.  The step-2 batch run above
    # used --quiet, so its captured output is the evidence.
    log("STEP: v1.59 — --quiet suppresses report-written chatter")
    _quiet_out = proc.stdout + proc.stderr
    for _noisy in ("HTML report written:", "Rollup HTML written:", "Rollup CSV  written:"):
        checks += 1
        if _noisy in _quiet_out:
            failures.append(f"--quiet still printed: {_noisy!r}")
            log(f"  FAIL --quiet still printed {_noisy!r}")
        else:
            log(f"  OK   --quiet suppressed {_noisy!r}")

    # --quiet must still print the one-line-per-file summary
    checks += 1
    if "good_tiles.gpkg" not in _quiet_out:
        failures.append("--quiet suppressed the per-file summary line as well")
    else:
        log("  OK   --quiet still prints the per-file summary line")

    # 9. Manual-check tuples are uniform 4-tuples -----------------------------
    # v1.58 mixed 3-tuples (success paths) with 4-tuples (error paths), so any
    # downstream `a, b, c = manual` unpack was a latent ValueError.
    log("STEP: v1.59 — _manual_checks() returns uniform 4-tuples")
    try:
        from dgiwg_validator.checks import _manual_checks
        from dgiwg_validator.utils import open_gpkg
        _shapes = {}
        for _gp in ("good_tiles.gpkg", "bad_mixed.gpkg", "features.gpkg"):
            _conn = open_gpkg(os.path.join(GPKG_DIR, _gp))
            try:
                _mc = _manual_checks(_conn.cursor())
            finally:
                _conn.close()
            for _k, _v in _mc.items():
                if isinstance(_k, int):
                    _shapes.setdefault(len(_v) if isinstance(_v, tuple) else -1,
                                       []).append(f"{_gp}:Req{_k}")
        checks += 1
        if set(_shapes) == {4}:
            log(f"  OK   all {sum(len(v) for v in _shapes.values())} manual entries are 4-tuples")
        else:
            _bad = {k: v[:5] for k, v in _shapes.items() if k != 4}
            failures.append(f"_manual_checks returned non-4-tuples: {_bad}")
            log(f"  FAIL non-4-tuple manual entries: {_bad}")
        # a real unpack must not raise
        checks += 1
        try:
            for _k, _v in _mc.items():
                if isinstance(_k, int):
                    _c, _t, _n, _u = _v
            log("  OK   4-way unpack of every manual entry succeeds")
        except ValueError as _ue:
            failures.append(f"manual entry unpack failed: {_ue}")
    except Exception as _mce:
        checks += 2
        failures.append(f"manual-tuple shape test could not run: {_mce}")

    # 10. Conformance-scope banner present -----------------------------------
    log("STEP: v1.59 — conformance-scope banner in HTML outputs")
    _per_file_html = sorted(glob.glob(os.path.join(REPORT_DIR, "*_DGIWG_Report*.html")))
    checks += 1
    if not _per_file_html:
        failures.append("no per-file HTML reports found for scope-banner check")
    else:
        _missing_banner = [
            os.path.basename(h) for h in _per_file_html
            if "Scope of this verdict" not in open(h, encoding="utf-8").read()
        ]
        if _missing_banner:
            failures.append(f"scope banner missing from: {_missing_banner}")
            log(f"  FAIL scope banner missing from {_missing_banner}")
        else:
            log(f"  OK   scope banner present in all {len(_per_file_html)} per-file reports")

    checks += 1
    _rollup_html = os.path.join(REPORT_DIR, "DGIWG_GPKG_FINAL_REPORT.html")
    if not os.path.isfile(_rollup_html):
        failures.append("rollup HTML missing for scope-banner check")
    elif "Scope of these verdicts" not in open(_rollup_html, encoding="utf-8").read():
        failures.append("scope banner missing from rollup HTML")
    else:
        log("  OK   scope banner present in rollup HTML")

    # 11. Req 18 always states the XSD outcome -------------------------------
    log("STEP: v1.59 — Req 18 reports XSD validation status")
    checks += 1
    _r18_detail = reports.get("good_tiles.gpkg", {}) \
                         .get("requirements", {}).get("18", {}).get("detail", "")
    if "XSD structural validation" not in _r18_detail:
        failures.append("Req 18 detail does not state the XSD validation status")
        log(f"  FAIL Req 18 detail: {_r18_detail[:200]}")
    else:
        _expect_word = "ENABLED" if libs["lxml"] else "SKIPPED"
        checks += 1
        if _expect_word not in _r18_detail:
            failures.append(f"Req 18 XSD status should say {_expect_word} "
                            f"(lxml {'present' if libs['lxml'] else 'absent'})")
        else:
            log(f"  OK   Req 18 XSD status = {_expect_word} (lxml "
                f"{'present' if libs['lxml'] else 'absent'})")

    # 12. lxml is probed as an optional library ------------------------------
    log("STEP: v1.59 — lxml included in the optional-library probe")
    checks += 1
    try:
        from dgiwg_validator.utils import _probe_optional_libraries, LIBRARY_STATUS
        _probe_optional_libraries(interactive_mode=False, skip_install=True)
        if "lxml" not in LIBRARY_STATUS:
            failures.append("LIBRARY_STATUS has no 'lxml' entry — probe not wired up")
        else:
            log(f"  OK   LIBRARY_STATUS['lxml'] = {LIBRARY_STATUS['lxml']}")
    except Exception as _pe:
        failures.append(f"optional-library probe test could not run: {_pe}")

    # 13. Release assets present ---------------------------------------------
    log("STEP: v1.59 — release assets present")
    _assets = [
        "QUICKSTART.html",
        f"DGIWG_GeoPackage_Validator_User_Manual_v{EXPECTED_VERSION}.docx",
        "package_release.py",
        "dgiwg_epsg_cache.json",
    ]
    for _a in _assets:
        checks += 1
        if not os.path.isfile(os.path.join(HERE, _a)):
            failures.append(f"release asset missing: {_a}")
            log(f"  FAIL missing asset: {_a}")
        else:
            log(f"  OK   asset present: {_a}")

    checks += 1
    _qs = os.path.join(HERE, "QUICKSTART.html")
    if os.path.isfile(_qs):
        _qs_raw = open(_qs, encoding="utf-8").read()
        if EXPECTED_VERSION not in _qs_raw:
            failures.append(f"QUICKSTART.html does not mention v{EXPECTED_VERSION}")
        else:
            log(f"  OK   QUICKSTART.html mentions v{EXPECTED_VERSION}")
    else:
        failures.append("QUICKSTART.html missing — cannot check its version stamp")

    # 14. package_release.py never bundles workspace housekeeping folders ----
    # Regression test for a real bug: a folder used to park files an update
    # superseded (this machine's device bridge cannot delete outright, so
    # such folders get named "_superseded_<old-version>" or "_to_delete...")
    # was not in package_release.py's exclude list because the list only
    # matched exact names, and the parking folder's name changes every
    # release. It was copied straight into the staged release and zipped in
    # — including any old release zip sitting inside it — roughly doubling
    # the archive size without anything in the build output calling it out.
    # This builds into a throwaway location so it never touches dist\ from a
    # real release, plants a fake parking folder (with a decoy zip inside, to
    # mimic exactly what happened), runs the packager, and asserts neither
    # the staged folder nor the archive contains a "_superseded"/"_to_delete"
    # entry.
    log("STEP: v1.59 — packager excludes _superseded_*/_to_delete_* folders")

    def _rmtree_quiet(path):
        """(v1.71) Best-effort removal of a test scratch folder.  On Windows,
        OneDrive / antivirus / read-only attributes can make a delete fail with
        WinError 5; that must never fail the release gate (v1.70 Windows run:
        185/186 for exactly this reason)."""
        import stat as _stat

        def _onerror(func, p, _exc):
            try:
                os.chmod(p, _stat.S_IWRITE)
                func(p)
            except Exception:
                pass
        try:
            shutil.rmtree(path, onerror=_onerror)
        except Exception:
            pass
        if os.path.isdir(path):
            log(f"  NOTE could not fully remove scratch folder {path} (safe to delete by hand)")

    try:
        import subprocess as _sp
        import tempfile as _tempfile
        # (v1.71) unique scratch folder per run: v1.70 reused a fixed
        # %TEMP%\dgiwg_pkg_test and failed when a stale copy from an earlier
        # run could not be deleted.
        _pkg_test_dir = os.path.join(_tempfile.mkdtemp(prefix="dgiwg_pkg_test_"), "project")
        shutil.copytree(
            HERE, _pkg_test_dir,
            ignore=shutil.ignore_patterns(
                "dist", "build", "build_logs", "local_test", "__pycache__", ".git",
                "local_test_log_*.txt", "*_log_*.txt", "*.log",
            ),
        )
        _decoy_dir = os.path.join(_pkg_test_dir, "_superseded_v0")
        os.makedirs(_decoy_dir, exist_ok=True)
        with open(os.path.join(_decoy_dir, "old_release.zip"), "wb") as _df:
            _df.write(b"decoy bytes standing in for a stale release zip")
        # v1.70 (audit M-4): run logs left in the project root must not ship
        _decoy_logs = ("audit_repro_log_20261110_152234.txt",
                       "audit_findings_log_20261111_122443.txt",
                       "field_test_log_20261111_000000.txt",
                       "build_run_20261110_1519.log")
        for _dl in _decoy_logs:
            with open(os.path.join(_pkg_test_dir, _dl), "w", encoding="utf-8") as _df:
                _df.write("decoy run log\n")
        _pkg_proc = _sp.run(
            [sys.executable, "package_release.py"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=_pkg_test_dir,
        )
        checks += 1
        if _pkg_proc.returncode != 0:
            failures.append(
                f"package_release.py exited {_pkg_proc.returncode} in the "
                f"housekeeping-exclusion test: {_pkg_proc.stdout[-400:]} "
                f"{_pkg_proc.stderr[-400:]}"
            )
        else:
            _test_dist = os.path.join(_pkg_test_dir, "dist")
            _leaked_staged = []
            _leaked_zip = []
            for _root, _dirs, _files in os.walk(_test_dist):
                if any(d.startswith(("_superseded", "_to_delete")) for d in _dirs):
                    _leaked_staged.append(_root)
            _built_zips = glob.glob(os.path.join(_test_dist, "*.zip"))
            for _zp in _built_zips:
                with __import__("zipfile").ZipFile(_zp) as _zf:
                    _leaked_zip.extend(
                        n for n in _zf.namelist()
                        if "_superseded" in n or "_to_delete" in n
                        or os.path.basename(n) in _decoy_logs
                    )
            if _leaked_staged or _leaked_zip:
                failures.append(
                    "package_release.py bundled a housekeeping folder into the "
                    f"release — staged: {_leaked_staged}, in zip: {_leaked_zip}"
                )
                log(f"  FAIL housekeeping folder leaked — staged: {_leaked_staged}, "
                    f"in zip: {_leaked_zip}")
            elif not _built_zips:
                failures.append("housekeeping-exclusion test: no zip was built to check")
            else:
                log("  OK   _superseded_v0/ and run logs excluded from both the staged folder "
                    f"and {os.path.basename(_built_zips[0])}")
        _rmtree_quiet(os.path.dirname(_pkg_test_dir))
    except Exception as _pkge:
        checks += 1
        failures.append(f"housekeeping-exclusion test could not run: {_pkge}")

    # 15. v1.60 — geometry header Z/M decode (unit-level regression) ------------
    log("STEP: v1.60 — Z/M derived from WKB type code, not the flags byte")
    try:
        from dgiwg_validator.utils import _decode_gpkg_geom_header

        def _mk_blob(env_code, wkb):
            """GeoPackage geometry BLOB with the given envelope code + WKB payload."""
            _env_len = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}[env_code]
            _flags = (env_code << 1) | 0x01           # little-endian header
            return (b"GP" + bytes([0, _flags])
                    + struct.pack("<i", 4326)
                    + b"\x00" * _env_len + wkb)

        _wkb_xy   = struct.pack("<BI", 1, 1) + struct.pack("<dd", 1.0, 2.0)
        _wkb_xyz  = struct.pack("<BI", 1, 1001) + struct.pack("<ddd", 1.0, 2.0, 3.0)
        _wkb_xym  = struct.pack("<BI", 1, 2001) + struct.pack("<ddd", 1.0, 2.0, 3.0)
        _wkb_xyzm = struct.pack("<BI", 1, 3001) + struct.pack("<dddd", 1.0, 2.0, 3.0, 4.0)

        # (label, envelope_code, wkb, expected_has_z, expected_has_m)
        _zm_cases = [
            ("2D geom + XY envelope (GDAL/QGIS default)", 1, _wkb_xy,   False, False),
            ("2D geom, no envelope",                      0, _wkb_xy,   False, False),
            ("3D geom, no envelope",                      0, _wkb_xyz,  True,  False),
            ("3D geom + XYZ envelope",                    2, _wkb_xyz,  True,  False),
            ("XYM geom + XYM envelope",                   3, _wkb_xym,  False, True),
            ("XYZM geom + XYZM envelope",                 4, _wkb_xyzm, True,  True),
        ]
        for _label, _env, _wkb, _exp_z, _exp_m in _zm_cases:
            checks += 1
            _h = _decode_gpkg_geom_header(_mk_blob(_env, _wkb))
            if _h is None:
                failures.append(f"Z/M decode: {_label} — header returned None")
                log(f"  FAIL {_label}: header is None")
            elif _h["has_z"] != _exp_z or _h["has_m"] != _exp_m:
                failures.append(
                    f"Z/M decode: {_label} — got has_z={_h['has_z']}, "
                    f"has_m={_h['has_m']}, expected {_exp_z}/{_exp_m}"
                )
                log(f"  FAIL {_label}: has_z={_h['has_z']} has_m={_h['has_m']} "
                    f"(expected {_exp_z}/{_exp_m})")
            else:
                log(f"  OK   {_label}: has_z={_exp_z} has_m={_exp_m}")

        # header_size must follow the envelope indicator, not a guess
        checks += 1
        _hs = {c: _decode_gpkg_geom_header(_mk_blob(c, _wkb_xy))["header_size"]
               for c in (0, 1, 2, 3, 4)}
        if _hs != {0: 8, 1: 40, 2: 56, 3: 56, 4: 72}:
            failures.append(f"envelope header_size table wrong: {_hs}")
            log(f"  FAIL header_size per envelope code: {_hs}")
        else:
            log("  OK   header_size matches the envelope indicator for codes 0-4")

        # reserved envelope indicator (5-7) must be reported, not silently used
        checks += 1
        _bad_env = b"GP" + bytes([0, (5 << 1) | 0x01]) + struct.pack("<i", 4326) + _wkb_xy
        _hbad = _decode_gpkg_geom_header(_bad_env)
        if _hbad is None or _hbad["envelope_valid"] is not False:
            failures.append("reserved envelope indicator 5 was not flagged invalid")
            log("  FAIL reserved envelope indicator 5 not flagged")
        else:
            log("  OK   reserved envelope indicator 5 reported as invalid")

        # non-GeoPackage payload must be flagged, not parsed
        checks += 1
        _nomagic = b"XX" + bytes([0, 0x01]) + struct.pack("<i", 4326) + _wkb_xy
        _hnm = _decode_gpkg_geom_header(_nomagic)
        if _hnm is None or _hnm["magic_ok"] is not False:
            failures.append("missing 'GP' magic marker was not flagged")
            log("  FAIL missing 'GP' magic not flagged")
        else:
            log("  OK   missing 'GP' magic marker reported")
    except Exception as _zme:
        checks += 1
        failures.append(f"Z/M decode regression test could not run: {_zme}")
        log(f"  FAIL Z/M decode test errored: {_zme}")

    # 16. v1.60 — end-to-end: envelopes must not trigger a Req 24 Z/M failure ---
    log("STEP: v1.60 — 2D features with XY envelopes produce no Req 24 Z/M mismatch")
    try:
        _env_dir = os.path.join(TEST_ROOT, "envelopes")
        os.makedirs(_env_dir, exist_ok=True)
        _env_gpkg = os.path.join(_env_dir, "env2d.gpkg")
        if os.path.exists(_env_gpkg):
            os.remove(_env_gpkg)
        _ec = sqlite3.connect(_env_gpkg)
        _ecc = base_schema(_ec, valid_version=True)
        _ecc.execute("INSERT INTO gpkg_spatial_ref_sys VALUES "
                     "('http://www.opengis.net/def/crs/EPSG/0/4326', 4326, 'EPSG', 4326, ?, 'World Geodetic System 1984')",
                     (WKT2_4326,))
        _ecc.executescript("""
        CREATE TABLE gpkg_geometry_columns (
          table_name TEXT NOT NULL, column_name TEXT NOT NULL,
          geometry_type_name TEXT NOT NULL, srs_id INTEGER NOT NULL,
          z TINYINT NOT NULL, m TINYINT NOT NULL,
          CONSTRAINT pk_geom_cols PRIMARY KEY (table_name, column_name));
        CREATE TABLE env_poly (
          fid INTEGER PRIMARY KEY AUTOINCREMENT, geom BLOB, name TEXT);
        """)
        # z=0, m=0 — the declaration that the v1.59 decoder contradicted for
        # every geometry carrying an envelope.
        _ecc.execute("INSERT INTO gpkg_geometry_columns VALUES "
                     "('env_poly','geom','POLYGON',4326,0,0)")
        _ecc.execute(
            "INSERT INTO gpkg_contents (table_name,data_type,identifier,"
            "min_x,min_y,max_x,max_y,srs_id,last_change) VALUES "
            "('env_poly','features','env_poly',0,0,1,1,4326,'2026-08-01T00:00:00Z')"
        )
        # Polygon WKB + a real XY envelope — envelope code 1, flags bit 1 set.
        # Under the v1.59 decoder every one of these read as "header Z-flag=1".
        for _n in range(4):
            _ring = [(0.0, 0.0), (0.0, 1.0), (1.0, 1.0), (1.0, 0.0), (0.0, 0.0)]
            _wkb = wkb_polygon([_ring])
            _env = struct.pack("<dddd", 0.0, 1.0, 0.0, 1.0)   # minx,maxx,miny,maxy
            _blob = (b"GP" + bytes([0, (1 << 1) | 0x01])
                     + struct.pack("<i", 4326) + _env + _wkb)
            _ecc.execute("INSERT INTO env_poly (geom,name) VALUES (?,?)",
                         (_blob, f"poly{_n}"))
        _ec.commit()
        _ec.close()

        _env_reports = os.path.join(_env_dir, "reports")
        run_validator(["--offline", "--no-install", "--quiet",
                                   "--output-dir", _env_reports, _env_gpkg])
        _env_json = glob.glob(os.path.join(_env_reports, "*_DGIWG_Report*.json"))
        checks += 1
        if not _env_json:
            failures.append("envelope test: no JSON report was produced")
            log("  FAIL envelope test produced no report")
        else:
            _r24 = json.load(open(_env_json[0], encoding="utf-8"))["requirements"].get("24", {})
            _det = _r24.get("detail", "")
            if "Z/M consistency" in _det:
                failures.append(
                    "Req 24 still reports a Z/M mismatch for 2D geometries "
                    f"carrying an XY envelope: {_det[:300]}"
                )
                log(f"  FAIL Req 24 Z/M mismatch on enveloped 2D geometry: {_det[:200]}")
            else:
                log("  OK   no Req 24 Z/M mismatch for 2D geometries with XY envelopes")
    except Exception as _enve:
        checks += 1
        failures.append(f"envelope end-to-end test could not run: {_enve}")
        log(f"  FAIL envelope end-to-end test errored: {_enve}")

    # 17. v1.60 — Req 33 must not crash when gpkg_extensions is absent ----------
    log("STEP: v1.60 — Req 33 readable FAIL when gpkg_extensions is absent")
    try:
        from dgiwg_validator.checks import _r33
        _g33 = os.path.join(TEST_ROOT, "r33_noext.gpkg")
        if os.path.exists(_g33):
            os.remove(_g33)
        _c33 = sqlite3.connect(_g33)
        _c33.execute(
            "CREATE TABLE gpkg_2d_gridded_coverage_ancillary ("
            "id INTEGER PRIMARY KEY, tile_matrix_set_name TEXT, datatype TEXT, "
            "scale REAL, offset REAL, precision REAL, data_null REAL, "
            "grid_cell_encoding TEXT, uom TEXT, field_name TEXT, "
            "quantity_definition TEXT)"
        )
        _c33.commit()
        _st33, _dt33 = _r33(_c33.cursor())
        _c33.close()
        checks += 1
        if "Exception during check" in _dt33 or "no such table" in _dt33.lower():
            failures.append(f"Req 33 still crashes without gpkg_extensions: {_dt33[:200]}")
            log(f"  FAIL Req 33 raw exception: {_dt33[:160]}")
        elif _st33 != "FAIL" or "gpkg_extensions" not in _dt33:
            failures.append(
                f"Req 33 without gpkg_extensions returned {_st33}: {_dt33[:200]}"
            )
            log(f"  FAIL Req 33 unexpected result {_st33}: {_dt33[:160]}")
        else:
            log("  OK   Req 33 reports the missing gpkg_extensions table in plain text")
    except Exception as _r33e:
        checks += 1
        failures.append(f"Req 33 no-extensions test could not run: {_r33e}")
        log(f"  FAIL Req 33 no-extensions test errored: {_r33e}")

    # 18. v1.60 — every HTTP helper honours --offline ---------------------------
    log("STEP: v1.60 — net._http_get / _http_head are gated by --offline")
    try:
        from dgiwg_validator import config as _cfg
        from dgiwg_validator import net as _net
        _prev_offline = _cfg.OFFLINE
        _cfg.OFFLINE = True
        try:
            _og, _rg = _net._http_get("http://example.invalid/should-never-be-fetched")
            _oh, _rh = _net._http_head("http://example.invalid/should-never-be-fetched")
        finally:
            _cfg.OFFLINE = _prev_offline
        checks += 1
        if _og is not False or "OFFLINE" not in str(_rg).upper():
            failures.append(f"_http_get ignored --offline: {(_og, _rg)}")
            log(f"  FAIL _http_get under --offline returned {(_og, _rg)}")
        else:
            log("  OK   _http_get refuses to run under --offline")
        checks += 1
        if _oh is not False or "OFFLINE" not in str(_rh).upper():
            failures.append(f"_http_head ignored --offline: {(_oh, _rh)}")
            log(f"  FAIL _http_head under --offline returned {(_oh, _rh)}")
        else:
            log("  OK   _http_head refuses to run under --offline")
    except Exception as _offe:
        checks += 1
        failures.append(f"--offline gate test could not run: {_offe}")
        log(f"  FAIL --offline gate test errored: {_offe}")

    # 19. v1.60 — rollup.py has no __main__ guard calling an undefined name -----
    log("STEP: v1.60 — rollup.py __main__ guard removed")
    try:
        _rollup_src = open(os.path.join(HERE, "dgiwg_validator", "rollup.py"),
                           encoding="utf-8").read()
        checks += 1
        # Match an actual guard statement, not the comment that explains its
        # removal: a line starting with `if __name__` at column 0.
        _guard = re.search(r'^if\s+__name__\s*==', _rollup_src, re.MULTILINE)
        if _guard:
            failures.append("rollup.py still calls an undefined main() in a __main__ guard")
            log("  FAIL rollup.py __main__ guard still present")
        else:
            log("  OK   rollup.py has no __main__ guard calling an undefined main()")
    except Exception as _rue:
        checks += 1
        failures.append(f"rollup __main__ test could not run: {_rue}")

    # 20. v1.65 standards and error-semantics regressions ----------------------
    log("STEP: v1.65 - DGIWG 1.1.1 baseline, NA extensions, WKT1, ERROR, and coverage semantics")
    from dgiwg_validator.checks import (
        _CHECK_DISPATCH, _compound_wkt_components, _r3, _r4, _r9, _r33, check_req,
    )
    from dgiwg_validator.constants import PASSSTAR_EVIDENCE_MISSING
    from dgiwg_validator.utils import score_results

    _gp12_path = os.path.join(TEST_ROOT, "legacy_gp12.gpkg")
    shutil.copy2(os.path.join(GPKG_DIR, "good_tiles.gpkg"), _gp12_path)
    with sqlite3.connect(_gp12_path) as _db:
        _db.execute("PRAGMA application_id = 1196437809")  # 0x47503131 is replaced below
        _db.execute("PRAGMA application_id = 1196437810")  # 0x47503132, legacy GP12
        _db.execute("PRAGMA user_version = 10400")
        _status, _detail = _r3(_db.cursor())
    checks += 1
    if _status != "FAIL" or "expected 0x47504B47" not in _detail:
        failures.append(f"legacy GP12 application_id was not rejected: {_status} {_detail[:160]}")

    _oldver_path = os.path.join(TEST_ROOT, "old_user_version.gpkg")
    shutil.copy2(os.path.join(GPKG_DIR, "good_tiles.gpkg"), _oldver_path)
    with sqlite3.connect(_oldver_path) as _db:
        _db.execute("PRAGMA application_id = 1196444487")  # 0x47504B47, GPKG
        _db.execute("PRAGMA user_version = 10300")
        _status, _detail = _r3(_db.cursor())
    checks += 1
    if _status != "FAIL" or "not GeoPackage 1.4.x" not in _detail:
        failures.append(f"old user_version was not rejected: {_status} {_detail[:160]}")

    _wkt1_compound = (
        'COMPD_CS["WGS 84 + test height",'
        'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]],'
        'PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433],'
        'AXIS["Latitude",NORTH],AXIS["Longitude",EAST]],'
        'VERT_CS["Test height",VERT_DATUM["Test datum",2005],UNIT["metre",1],'
        'AXIS["Gravity-related height",UP]]]'
    )
    _syntax, _horiz, _vert, _datum, _issues = _compound_wkt_components(_wkt1_compound)
    checks += 1
    if (_syntax, _horiz, _vert, _datum, _issues) != ("WKT1", "GEOGCS", "VERT_CS", True, []):
        failures.append(f"valid WKT1 compound CRS was not accepted: {_issues}")

    _original = _CHECK_DISPATCH[3]
    try:
        def _raise_for_test(_cursor):
            raise RuntimeError("forced test exception")
        _CHECK_DISPATCH[3] = _raise_for_test
        _status, _detail, _reason = check_req(None, 3)
    finally:
        _CHECK_DISPATCH[3] = _original
    checks += 1
    if _status != "ERROR" or "forced test exception" not in _detail:
        failures.append(f"internal exception did not become ERROR: {_status} {_detail}")

    _counts, _total, _verdict, _colour = score_results({
        1: {"status": "ERROR", "detail": "forced"},
        2: {"status": "FAIL", "detail": "data failure"},
    })
    checks += 1
    if _verdict != "VALIDATION ERROR" or _counts.get("ERROR") != 1:
        failures.append(f"ERROR verdict precedence is wrong: {_verdict} {_counts}")

    # v1.66: Req 1, 2 and 18 stay open only for external evidence on a clean file
    for _req in (1, 2, 18):
        _row = reports.get("good_tiles.gpkg", {}).get("requirements", {}).get(str(_req), {})
        checks += 1
        if _row.get("status") != "PASS*" or _row.get("reason") != "EXTERNAL_EVIDENCE":
            failures.append(f"Req {_req} must be PASS*/EXTERNAL_EVIDENCE on good_tiles: {_row}")

    _header_path = os.path.join(TEST_ROOT, "bad_header_srs.gpkg")
    shutil.copy2(os.path.join(GPKG_DIR, "features.gpkg"), _header_path)
    with sqlite3.connect(_header_path) as _db:
        _blob = _db.execute("SELECT geom FROM parcels ORDER BY fid LIMIT 1").fetchone()[0]
        _bad_blob = _blob[:4] + struct.pack("<i", 3857) + _blob[8:]
        _db.execute("UPDATE parcels SET geom=? WHERE fid=1", (_bad_blob,))
        _db.commit()
        _status, _detail = _r9(_db.cursor())
    checks += 1
    if _status != "FAIL" or "does not match gpkg_geometry_columns.srs_id" not in _detail:
        failures.append(f"Req 9 missed a binary-header srs_id mismatch: {_status} {_detail[:200]}")

    # 21. v1.65 — Req 4 must reject an extension marked NA for the data type --
    log("STEP: v1.65 - Req 4 rejects a registered NA extension")
    try:
        _na_db = sqlite3.connect(":memory:")
        _na_db.execute("CREATE TABLE gpkg_contents (table_name TEXT, data_type TEXT)")
        _na_db.execute("CREATE TABLE gpkg_extensions (extension_name TEXT, table_name TEXT)")
        _na_db.execute("INSERT INTO gpkg_contents VALUES ('tiles_a', 'tiles')")
        _na_db.execute("INSERT INTO gpkg_extensions VALUES ('gpkg_rtree_index', 'tiles_a')")
        _na_status, _na_detail = _r4(_na_db.cursor())
        _na_db.close()
        checks += 1
        if _na_status != "FAIL" or "NOT APPLICABLE" not in _na_detail:
            failures.append(f"Req 4 did not reject registered NA extension: {_na_status} {_na_detail}")
            log(f"  FAIL Req 4 NA extension result {_na_status}: {_na_detail[:220]}")
        else:
            log("  OK   Req 4 rejects gpkg_rtree_index registered for tiles")
    except Exception as _nae:
        checks += 1
        failures.append(f"Req 4 NA extension test could not run: {_nae}")
        log(f"  FAIL Req 4 NA extension test errored: {_nae}")

    # ─────────────────────────────────────────────────────────────────────────
    # v1.66 REGRESSION TESTS
    # ─────────────────────────────────────────────────────────────────────────
    import zlib as _zlib
    import hashlib as _hashlib

    def _expect(cond, ok_msg, fail_msg):
        nonlocal_checks[0] += 1
        if cond:
            log(f"  OK   {ok_msg}")
        else:
            failures.append(fail_msg)
            log(f"  FAIL {fail_msg}")

    nonlocal_checks = [0]

    def _json_report(out_dir, stem):
        hits = glob.glob(os.path.join(out_dir, f"{stem}_*DGIWG_Report*.json"))
        return json.load(open(hits[0], encoding="utf-8")) if hits else {}

    # 22. Verdict ladder and N/A semantics ------------------------------------
    log("STEP: v1.66 - verdict ladder: N/A separated, top tier reachable")
    _g = reports.get("good_tiles.gpkg", {})
    _expect(_g.get("verdict") == "AUTOMATED CHECKS PASSED — EXTERNAL EVIDENCE REQUIRED",
            "good_tiles verdict = AUTOMATED CHECKS PASSED — EXTERNAL EVIDENCE REQUIRED",
            f"good_tiles verdict unexpected: {_g.get('verdict')}")
    _cov = _g.get("coverage", {})
    _expect(_cov.get("local_gaps") == [] and _cov.get("external_gaps") == [1, 2, 18],
            "good_tiles: no local gaps; external gaps = Req 1, 2, 18",
            f"good_tiles coverage block unexpected: {_cov}")
    _expect(_g.get("counts", {}).get("SKIPPED") == 0 and _g.get("counts", {}).get("N/A", 0) > 0,
            "good_tiles: SKIPPED=0, not-applicable requirements counted as N/A",
            f"good_tiles counts unexpected: {_g.get('counts')}")

    # 23. --sample-size opts into sampling for Req 5 / 26 ----------------------
    log("STEP: v1.66 - Req 5/26 full scan by default, --sample-size opts into sampling")
    _ss_dir = os.path.join(TEST_ROOT, "sample2")
    run_validator(["--offline", "--no-install", "--quiet", "--sample-size", "2",
                   "--output-dir", _ss_dir, os.path.join(GPKG_DIR, "good_tiles.gpkg")])
    _ss = _json_report(_ss_dir, "good_tiles")
    for _rq in ("5", "26"):
        _row = _ss.get("requirements", {}).get(_rq, {})
        _expect(_row.get("status") == "PASS*" and _row.get("reason") == "SAMPLED",
                f"--sample-size 2: Req {_rq} = PASS*/SAMPLED",
                f"--sample-size 2: Req {_rq} unexpected {_row.get('status')}/{_row.get('reason')}")
    _expect(_ss.get("verdict") == "PRE-VALIDATION PASSED — REDUCED COVERAGE",
            "--sample-size 2: verdict = REDUCED COVERAGE",
            f"--sample-size 2 verdict unexpected: {_ss.get('verdict')}")

    # 24. --evidence manifest ------------------------------------------------
    log("STEP: v1.66 - --evidence closes external requirements and reaches CONFORMANT")
    _good = os.path.join(GPKG_DIR, "good_tiles.gpkg")
    _sha = _hashlib.sha256(open(_good, "rb").read()).hexdigest()
    _artifact = os.path.join(TEST_ROOT, "external_suite_result.txt")
    with open(_artifact, "w", encoding="utf-8") as _fh:
        _fh.write("Synthetic regression artifact only; not official conformance evidence.\n")
    _artifact_sha = _hashlib.sha256(open(_artifact, "rb").read()).hexdigest()
    # v1.70 (audit B-2): OGC suites need a TEAM Engine TestNG/EARL artifact
    _testng = os.path.join(TEST_ROOT, "testng-results.xml")
    with open(_testng, "w", encoding="utf-8") as _fh:
        _fh.write('<?xml version="1.0" encoding="UTF-8"?>\n'
                  '<testng-results skipped="2" failed="0" ignored="0" total="40" passed="38">'
                  '<suite name="gpkg12" duration-ms="1"/></testng-results>\n')
    _testng_sha = _hashlib.sha256(open(_testng, "rb").read()).hexdigest()

    def _manifest(name, entries):
        _p = os.path.join(TEST_ROOT, name)
        with open(_p, "w", encoding="utf-8") as _fh:
            json.dump({"schema": "dgiwg-evidence/2", "evidence": entries}, _fh)
        return _p

    def _evidence_entry(suite, req, result, gpkg_sha, **extra):
        _is_ogc = suite in ("OGC_GPKG_1_4", "OGC_17_066R2")
        entry = {
            "suite": suite,
            "req": req,
            "result": result,
            "reviewer": "v1.70 automated regression test",
            "date": "2026-11-11",
            "artifact": _testng if _is_ogc else _artifact,
            "artifact_sha256": _testng_sha if _is_ogc else _artifact_sha,
            "sha256": gpkg_sha,
        }
        entry.update(extra)
        return entry

    _ev_ok = _manifest("ev_ok.json", [
        _evidence_entry("OGC_GPKG_1_4", [1, 2], "PASS", _sha, file="good_tiles.gpkg"),
        _evidence_entry("DGIWG_DMF", 18, "PASS", _sha, file="good_tiles.gpkg"),
    ])
    _ev_dir = os.path.join(TEST_ROOT, "ev_ok")
    _p_ev = run_validator(["--offline", "--no-install", "--quiet", "--evidence", _ev_ok,
                           "--output-dir", _ev_dir, _good])
    _ev = _json_report(_ev_dir, "good_tiles")
    _expect(_p_ev.returncode == 0 and
            _ev.get("verdict") == "CONFORMANT — EXTERNAL EVIDENCE ATTESTED (not machine-checked)",
            "v1.70: evidence with an attested DMF artifact -> verdict CONFORMANT — EXTERNAL EVIDENCE ATTESTED",
            f"evidence run unexpected: exit={_p_ev.returncode} verdict={_ev.get('verdict')}")
    _expect(_ev.get("coverage", {}).get("closed_by_attested_evidence") == [18]
            and _ev.get("requirements", {}).get("1", {}).get("evidence", {}).get("verification")
            == "machine-checked",
            "v1.70: Req 1/2 machine-checked from TestNG, Req 18 attested",
            f"v1.70 evidence verification unexpected: {_ev.get('coverage')}")
    _expect(_ev.get("coverage", {}).get("closed_by_evidence") == [1, 2, 18]
            and _ev.get("requirements", {}).get("1", {}).get("evidence", {}).get("applied") is True,
            "evidence recorded per requirement in JSON (closed_by_evidence = 1, 2, 18)",
            f"evidence JSON block unexpected: {_ev.get('coverage')}")

    _ev_stale = _manifest("ev_stale.json", [
        _evidence_entry("OGC_GPKG_1_4", [1, 2], "PASS", "0" * 64),
        _evidence_entry("DGIWG_DMF", 18, "PASS", "0" * 64),
    ])
    _st_dir = os.path.join(TEST_ROOT, "ev_stale")
    run_validator(["--offline", "--no-install", "--quiet", "--evidence", _ev_stale,
                   "--output-dir", _st_dir, _good])
    _st = _json_report(_st_dir, "good_tiles")
    _expect(_st.get("verdict") == "AUTOMATED CHECKS PASSED — EXTERNAL EVIDENCE REQUIRED",
            "evidence with a mismatched sha256 is ignored",
            f"stale evidence was applied: {_st.get('verdict')}")

    _bad_path = os.path.join(GPKG_DIR, "bad_mixed.gpkg")
    _sha_bad = _hashlib.sha256(open(_bad_path, "rb").read()).hexdigest()
    _ev_fail = _manifest("ev_fail.json", [
        _evidence_entry("OGC_GPKG_1_4", 1, "FAIL", _sha),
        _evidence_entry("OGC_GPKG_1_4", [1, 2], "PASS", _sha_bad),
        _evidence_entry("DGIWG_DMF", 18, "PASS", _sha_bad),
    ])
    _fl_dir = os.path.join(TEST_ROOT, "ev_fail")
    run_validator(["--offline", "--no-install", "--quiet", "--evidence", _ev_fail,
                   "--output-dir", _fl_dir, _good, _bad_path])
    _fl_good = _json_report(_fl_dir, "good_tiles")
    _fl_bad = _json_report(_fl_dir, "bad_mixed")
    _expect(_fl_good.get("requirements", {}).get("1", {}).get("status") == "FAIL",
            "FAIL evidence turns Req 1 into FAIL",
            f"FAIL evidence not applied: {_fl_good.get('requirements', {}).get('1')}")
    _expect(all(_fl_bad.get("requirements", {}).get(str(r), {}).get("status") == "FAIL"
                for r in (1, 2, 18)),
            "PASS evidence never overrides an automated FAIL (Req 1, 2, 18 stay FAIL)",
            "PASS evidence overrode an automated FAIL")

    # v1.69 (audit B-4) regression: evidence is limited to Req 1/2/18/33 and needs sha256
    _ev_r3 = _manifest("ev_req3.json", [
        _evidence_entry("OGC_GPKG_1_4", 3, "PASS", _sha)
    ])
    _p_r3 = run_validator(["--offline", "--no-install", "--quiet", "--evidence", _ev_r3, _good])
    _expect(_p_r3.returncode == 2, "v1.69: evidence naming Req 3 is rejected (exit 2)",
            f"Req 3 evidence exit code {_p_r3.returncode}")
    _no_sha_entry = _evidence_entry("OGC_GPKG_1_4", [1, 2], "PASS", _sha)
    del _no_sha_entry["sha256"]
    _ev_nosha = _manifest("ev_nosha.json", [_no_sha_entry])
    _p_ns = run_validator(["--offline", "--no-install", "--quiet", "--evidence", _ev_nosha, _good])
    _expect(_p_ns.returncode == 2, "v1.69: evidence without sha256 is rejected (exit 2)",
            f"no-sha256 evidence exit code {_p_ns.returncode}")

    _ev_bad = os.path.join(TEST_ROOT, "ev_bad.json")
    with open(_ev_bad, "w", encoding="utf-8") as _fh:
        _fh.write('{"schema": "wrong"}')
    _p_bad = run_validator(["--offline", "--no-install", "--quiet", "--evidence", _ev_bad, _good])
    _expect(_p_bad.returncode == 2, "invalid evidence manifest rejected (exit 2)",
            f"invalid manifest exit code {_p_bad.returncode}")

    _p_fs = run_validator(["--offline", "--no-install", "--quiet", "--full-scan", "--sample-size", "2", _good])
    _expect(_p_fs.returncode == 2, "--full-scan with --sample-size rejected (exit 2)",
            f"--full-scan + --sample-size exit code {_p_fs.returncode}")
    _fs_dir = os.path.join(TEST_ROOT, "fullscan")
    _p_fs = run_validator(["--offline", "--no-install", "--quiet", "--full-scan",
                           "--output-dir", _fs_dir, _good])
    _expect(_p_fs.returncode == 0 and _json_report(_fs_dir, "good_tiles").get("coverage", {}).get("local_gaps") == [],
            "--full-scan run: exit 0, no local coverage gaps",
            f"--full-scan run unexpected: exit {_p_fs.returncode}")

    # 25. Req 33 — native OGC 17-066r2 structural subset -----------------------
    log("STEP: v1.66 - Req 33 gridded coverage structural subset")
    from dgiwg_validator.checks import _r5, _r6, _r8, _r26, _r33, _r1

    def _png_gray(w, h, depth):
        _row = b"\x00" + (b"\x00" * (w * (2 if depth == 16 else 1)))
        _raw = _row * h

        def _chunk(tag, data):
            return (struct.pack(">I", len(data)) + tag + data
                    + struct.pack(">I", _zlib.crc32(tag + data) & 0xFFFFFFFF))
        return (b"\x89PNG\r\n\x1a\n"
                + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, 0, 0, 0, 0))
                + _chunk(b"IDAT", _zlib.compress(_raw)) + _chunk(b"IEND", b""))

    def _gridded_db(path, tile_blob, datatype="integer", scale=1.0, offset=0.0,
                    register_tile_data=True):
        if os.path.exists(path):
            os.remove(path)
        _db = sqlite3.connect(path)
        _c = base_schema(_db, valid_version=True)
        _c.execute("INSERT INTO gpkg_spatial_ref_sys VALUES "
                   "('http://www.opengis.net/def/crs/EPSG/0/4326', 4326, 'EPSG', 4326, ?, NULL)", (WKT2_4326,))
        _c.executescript("""
        CREATE TABLE gpkg_tile_matrix_set (table_name TEXT PRIMARY KEY, srs_id INTEGER NOT NULL,
          min_x DOUBLE NOT NULL, min_y DOUBLE NOT NULL, max_x DOUBLE NOT NULL, max_y DOUBLE NOT NULL);
        CREATE TABLE gpkg_tile_matrix (table_name TEXT NOT NULL, zoom_level INTEGER NOT NULL,
          matrix_width INTEGER NOT NULL, matrix_height INTEGER NOT NULL,
          tile_width INTEGER NOT NULL, tile_height INTEGER NOT NULL,
          pixel_x_size DOUBLE NOT NULL, pixel_y_size DOUBLE NOT NULL,
          CONSTRAINT pk_ttm PRIMARY KEY (table_name, zoom_level));
        CREATE TABLE dem (id INTEGER PRIMARY KEY AUTOINCREMENT, zoom_level INTEGER NOT NULL,
          tile_column INTEGER NOT NULL, tile_row INTEGER NOT NULL, tile_data BLOB NOT NULL,
          UNIQUE (zoom_level, tile_column, tile_row));
        CREATE TABLE gpkg_extensions (table_name TEXT, column_name TEXT, extension_name TEXT NOT NULL,
          definition TEXT NOT NULL, scope TEXT NOT NULL);
        CREATE TABLE gpkg_2d_gridded_coverage_ancillary (id INTEGER PRIMARY KEY AUTOINCREMENT,
          tile_matrix_set_name TEXT NOT NULL UNIQUE, datatype TEXT NOT NULL DEFAULT 'integer',
          scale REAL NOT NULL DEFAULT 1.0, offset REAL NOT NULL DEFAULT 0.0,
          precision REAL DEFAULT 1.0, data_null REAL, grid_cell_encoding TEXT DEFAULT 'grid-value-is-center',
          uom TEXT, field_name TEXT DEFAULT 'Height', quantity_definition TEXT DEFAULT 'Height');
        CREATE TABLE gpkg_2d_gridded_tile_ancillary (id INTEGER PRIMARY KEY AUTOINCREMENT,
          tpudt_name TEXT NOT NULL, tpudt_id INTEGER NOT NULL, scale REAL NOT NULL DEFAULT 1.0,
          offset REAL NOT NULL DEFAULT 0.0, min REAL DEFAULT NULL, max REAL DEFAULT NULL,
          mean REAL DEFAULT NULL, std_dev REAL DEFAULT NULL);
        """)
        _c.execute("INSERT INTO gpkg_contents (table_name, data_type, identifier, min_x, min_y, max_x, max_y, srs_id, last_change) "
                   "VALUES ('dem','2d-gridded-coverage','dem',-180,-90,180,90,4326,'2026-08-01T00:00:00Z')")
        _c.execute("INSERT INTO gpkg_tile_matrix_set VALUES ('dem', 4326, -180, -90, 180, 90)")
        _c.execute("INSERT INTO gpkg_tile_matrix VALUES ('dem', 0, 2, 1, 256, 256, 0.703125, 0.703125)")
        for _col in (0, 1):
            _c.execute("INSERT INTO dem (zoom_level, tile_column, tile_row, tile_data) VALUES (0,?,0,?)",
                       (_col, tile_blob))
            _c.execute("INSERT INTO gpkg_2d_gridded_tile_ancillary (tpudt_name, tpudt_id, scale, offset) "
                       "VALUES ('dem', ?, ?, ?)", (_col + 1, scale, offset))
        _c.execute("INSERT INTO gpkg_2d_gridded_coverage_ancillary "
                   "(tile_matrix_set_name, datatype, scale, offset, data_null, uom) "
                   "VALUES ('dem', ?, ?, ?, -32768, 'm')", (datatype, scale, offset))
        _ext = "http://docs.opengeospatial.org/is/17-066r1/17-066r1.html"
        _rows = [("gpkg_2d_gridded_coverage_ancillary", None), ("gpkg_2d_gridded_tile_ancillary", None)]
        if register_tile_data:
            _rows.append(("dem", "tile_data"))
        for _t, _cn in _rows:
            _c.execute("INSERT INTO gpkg_extensions VALUES (?, ?, 'gpkg_2d_gridded_coverage', ?, 'read-write')",
                       (_t, _cn, _ext))
        _db.commit()
        return _db

    _png16 = _png_gray(256, 256, 16)
    _png8 = _png_gray(256, 256, 8)
    _gp = os.path.join(TEST_ROOT, "grid_ok.gpkg")
    # v1.66 fix: `with sqlite3.connect()` commits but does NOT close; Windows
    # then refuses to delete/reuse the file (WinError 32).  Close explicitly.
    _db = _gridded_db(_gp, _png16)
    try:
        _s33 = check_req(_db.cursor(), 33)
        _s26 = check_req(_db.cursor(), 26)
    finally:
        _db.close()
    _expect(_s33[0] == "PASS*" and _s33[2] == "EXTERNAL_EVIDENCE",
            "clean integer gridded coverage: Req 33 = PASS*/EXTERNAL_EVIDENCE",
            f"clean gridded Req 33 unexpected: {_s33[0]}/{_s33[2]} {_s33[1][:200]}")
    _expect(_s26[0] == "N/A", "gridded coverage: raster-only Req 26 = N/A",
            f"gridded Req 26 unexpected: {_s26[0]} {_s26[1][:200]}")
    for _idx, (_name, _kw, _needle) in enumerate((
            ("8-bit PNG tiles", {"tile_blob": _png8}, "16-bit single-channel PNG"),
            ("missing tile_data extension row", {"tile_blob": _png16, "register_tile_data": False},
             "dem.tile_data"),
            ("float coverage with scale 2", {"tile_blob": _png16, "datatype": "float", "scale": 2.0},
             "scale=1.0 and offset=0.0"))):
        _bp = os.path.join(TEST_ROOT, f"grid_bad_{_idx}.gpkg")
        _blob = _kw.pop("tile_blob")
        _db = _gridded_db(_bp, _blob, **_kw)
        try:
            _sb = check_req(_db.cursor(), 33)
        finally:
            _db.close()
        _expect(_sb[0] == "FAIL" and _needle in _sb[1],
                f"gridded negative control ({_name}): Req 33 FAIL",
                f"gridded negative control ({_name}) not detected: {_sb[0]} {_sb[1][:220]}")

    # 26. Req 8 — well-known / custom / inconsistent TMS ----------------------
    log("STEP: v1.66 - Req 8 OGC 17-083r2 TMS identity and consistency")

    def _tms_db(srs, bbox, mw, mh, px, py):
        _db = sqlite3.connect(":memory:")
        _db.executescript("""
        CREATE TABLE gpkg_contents (table_name TEXT, data_type TEXT);
        CREATE TABLE gpkg_tile_matrix_set (table_name TEXT, srs_id INTEGER,
          min_x DOUBLE, min_y DOUBLE, max_x DOUBLE, max_y DOUBLE);
        CREATE TABLE gpkg_tile_matrix (table_name TEXT, zoom_level INTEGER, matrix_width INTEGER,
          matrix_height INTEGER, tile_width INTEGER, tile_height INTEGER,
          pixel_x_size DOUBLE, pixel_y_size DOUBLE);
        INSERT INTO gpkg_contents VALUES ('t', 'tiles');
        """)
        _db.execute("INSERT INTO gpkg_tile_matrix_set VALUES ('t', ?, ?, ?, ?, ?)", (srs, *bbox))
        _db.execute("INSERT INTO gpkg_tile_matrix VALUES ('t', 0, ?, ?, 256, 256, ?, ?)", (mw, mh, px, py))
        return _db

    _utm = _tms_db(32633, (166021.44, 0.0, 166021.44 + 256 * 1000.0, 256 * 1000.0), 1, 1, 1000.0, 1000.0)
    _r = _r8(_utm.cursor())
    _expect(_r[0] == "PASS*" and _r[2] == "EXTERNAL_EVIDENCE", "UTM TMS without local oracle: Req 8 = PASS*/EXTERNAL_EVIDENCE",
            f"UTM custom TMS unexpected: {_r[0]} {_r[1][:200]}")
    _bad = _tms_db(32633, (0.0, 0.0, 100000.0, 100000.0), 1, 1, 1000.0, 1000.0)
    _r = _r8(_bad.cursor())
    _expect(_r[0] == "FAIL" and "bbox width" in _r[1], "matrix/bbox inconsistency: Req 8 = FAIL",
            f"matrix/bbox inconsistency not detected: {_r[0]} {_r[1][:200]}")
    _wq = _tms_db(4326, (-180.0, -90.0, 180.0, 90.0), 2, 1, 0.703125, 0.703125)
    _r = _r8(_wq.cursor())
    _expect(_r[0] == "PASS" and "WorldCRS84Quad" in _r[1], "EPSG:4326 2×1 pyramid: Req 8 = PASS (WorldCRS84Quad)",
            f"WorldCRS84Quad not recognised: {_r[0]} {_r[1][:200]}")

    # 27. Req 5 prefix rule, Req 6 automation, Req 1 foreign keys --------------
    log("STEP: v1.66 - Req 5 gpkg_geom_* prefix, Req 6 automated, Req 1 foreign_key_check")
    _fx = sqlite3.connect(":memory:")
    _fx.executescript("""
    CREATE TABLE gpkg_contents (table_name TEXT, data_type TEXT);
    CREATE TABLE gpkg_extensions (table_name TEXT, column_name TEXT, extension_name TEXT,
      definition TEXT, scope TEXT);
    INSERT INTO gpkg_contents VALUES ('roads', 'features');
    INSERT INTO gpkg_extensions VALUES ('roads', 'geom', 'gpkg_geom_CIRCULARSTRING', 'x', 'read-write');
    """)
    _r = _r5(_fx.cursor())
    _expect(_r[0] == "FAIL" and "gpkg_geom_CIRCULARSTRING" in _r[1],
            "Req 5 rejects gpkg_geom_CIRCULARSTRING (non-linear geometry, Table 8 'N')",
            f"Req 5 missed gpkg_geom_ prefix: {_r[0]} {_r[1][:200]}")
    _r = _r6(_fx.cursor())
    _expect(_r[0] == "PASS", "Req 6 automated: PASS (Table 8 has no Conditional entry)",
            f"Req 6 unexpected: {_r}")
    _fk = os.path.join(TEST_ROOT, "fk_violation.gpkg")
    shutil.copy2(_good, _fk)
    _db = sqlite3.connect(_fk)
    try:
        _db.executescript("""
        CREATE TABLE parent (id INTEGER PRIMARY KEY);
        CREATE TABLE child (id INTEGER PRIMARY KEY, pid INTEGER REFERENCES parent(id));
        INSERT INTO child VALUES (1, 99);
        """)
        _db.commit()
        _r = _r1(_db.cursor())
    finally:
        _db.close()
    _expect(_r[0] == "FAIL" and "foreign_key_check" in _r[1],
            "Req 1 native subset detects a foreign-key violation",
            f"Req 1 missed a foreign-key violation: {_r[0]} {_r[1][:200]}")

    # 28. imaging header parser ------------------------------------------------
    log("STEP: v1.66 - stdlib tile header parser")
    from dgiwg_validator.imaging import image_info
    _i = image_info(PNG_256) or {}
    _expect((_i.get("format"), _i.get("width"), _i.get("height")) == ("PNG", 256, 256),
            "PNG header parsed (256×256)", f"PNG header parse wrong: {_i}")
    _i = image_info(WEBP_512) or {}
    _expect(_i.get("format") == "WEBP", "WEBP header recognised", f"WEBP not recognised: {_i}")
    _tif = (b"II*\x00" + struct.pack("<I", 8) + struct.pack("<H", 5)
            + struct.pack("<HHII", 256, 3, 1, 256) + struct.pack("<HHII", 257, 3, 1, 256)
            + struct.pack("<HHII", 258, 3, 1, 32) + struct.pack("<HHII", 277, 3, 1, 1)
            + struct.pack("<HHII", 339, 3, 1, 3) + b"\x00\x00\x00\x00")
    _i = image_info(_tif) or {}
    _expect((_i.get("format"), _i.get("width"), _i.get("bits_per_sample"), _i.get("sample_format"))
            == ("TIFF", 256, 32, 3), "float32 TIFF header parsed", f"TIFF header parse wrong: {_i}")
    _jpg = (b"\xff\xd8" + b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + b"\x00" * 9
            + b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, 256, 256, 1) + b"\x01\x11\x00" + b"\xff\xd9")
    _i = image_info(_jpg) or {}
    _expect((_i.get("format"), _i.get("width"), _i.get("height")) == ("JPEG", 256, 256),
            "JPEG SOF0 header parsed (256×256)", f"JPEG header parse wrong: {_i}")

    # 29. Rollup shows the N/A column ------------------------------------------
    _rollup_txt = open(os.path.join(REPORT_DIR, "DGIWG_GPKG_FINAL_REPORT.html"), encoding="utf-8").read()
    _expect("<th>N/A</th>" in _rollup_txt, "rollup HTML has an N/A column",
            "rollup HTML has no N/A column")

    # ─────────────────────────────────────────────────────────────────────────
    # v1.67 REGRESSION TESTS — launcher-window options (EXE double-click mode)
    # ─────────────────────────────────────────────────────────────────────────
    log("STEP: v1.67 - launcher options apply Full scan / Offline / Evidence")
    from dgiwg_validator import config as _cfg67
    from dgiwg_validator.utils import apply_launcher_options
    _saved67 = (_cfg67.FULL_SCAN, _cfg67.OFFLINE, _cfg67.EVIDENCE, _cfg67.EVIDENCE_PATH,
                _cfg67.SAMPLE_SIZE)
    try:
        _cfg67.reset()
        _cfg67.SAMPLE_SIZE = 7
        _err = apply_launcher_options(True, True, None)
        _expect(_err is None and _cfg67.FULL_SCAN and _cfg67.OFFLINE and _cfg67.SAMPLE_SIZE is None,
                "launcher: Full scan + Offline applied (sample size cleared)",
                f"launcher options not applied: err={_err} full={_cfg67.FULL_SCAN} "
                f"off={_cfg67.OFFLINE} ss={_cfg67.SAMPLE_SIZE}")
        _cfg67.reset()
        _err = apply_launcher_options(False, False, _ev_ok)
        _expect(_err is None and _cfg67.EVIDENCE and _cfg67.EVIDENCE_PATH
                and not _cfg67.FULL_SCAN,
                "launcher: evidence manifest loaded from the Browse field",
                f"launcher evidence not loaded: err={_err}")
        _cfg67.reset()
        _err = apply_launcher_options(True, False, _ev_bad)
        _expect(_err is not None and _cfg67.EVIDENCE is None,
                "launcher: invalid evidence manifest reported, nothing applied",
                f"launcher accepted an invalid manifest: err={_err}")
    finally:
        (_cfg67.FULL_SCAN, _cfg67.OFFLINE, _cfg67.EVIDENCE, _cfg67.EVIDENCE_PATH,
         _cfg67.SAMPLE_SIZE) = _saved67

    # Build the launcher window once (no clicks) to prove the widgets construct.
    try:
        import tkinter as _tk67
        _orig_loop = _tk67.Tk.mainloop
        _tk67.Tk.mainloop = lambda self, n=0: self.update()
        try:
            from dgiwg_validator.utils import pick_files_dialog
            _picked = pick_files_dialog()
            _expect(_picked == [], "launcher window with Options panel builds without error",
                    f"launcher window returned {_picked}")
        finally:
            _tk67.Tk.mainloop = _orig_loop
    except ImportError:
        log("  SKIP launcher window build test — tkinter not available")
    except Exception as _tce:
        if type(_tce).__name__ == "TclError":
            log(f"  SKIP launcher window build test — no display ({_tce})")
        else:
            checks += 1
            failures.append(f"launcher window build raised {type(_tce).__name__}: {_tce}")
            log(f"  FAIL launcher window build raised {type(_tce).__name__}: {_tce}")

    # ─────────────────────────────────────────────────────────────────────────
    # v1.69 REGRESSION TESTS — one per audit finding (see RELEASE_NOTES_v1.69.md)
    # ─────────────────────────────────────────────────────────────────────────
    log("STEP: v1.69 - audit regression tests (B-1..B-4, M-1..M-6)")
    from dgiwg_validator.checks import (
        _r1 as _a1, _r3 as _a3, _r9 as _a9, _r11 as _a11,
        _r12 as _a12, _r13 as _a13, _r14 as _a14, _r15 as _a15,
        _r16 as _a16, _r19 as _a19, _r24 as _a24, _r28 as _a28,
        _r29 as _a29, _r30 as _a30, _r34 as _a34, _r36 as _a36,
        run_all_checks as _a_all,
    )
    from dgiwg_validator.constants import TABLE_36_ALLOWED as _table36
    _d68 = os.path.join(TEST_ROOT, "v168")
    os.makedirs(_d68, exist_ok=True)

    def _copy68(src, name):
        _dst = os.path.join(_d68, name)
        for _sfx in ("", "-wal", "-shm"):
            if os.path.exists(_dst + _sfx):
                os.remove(_dst + _sfx)
        shutil.copy2(src, _dst)
        return _dst

    def _mut68(src, name, sql_list):
        _dst = _copy68(src, name)
        _cn = sqlite3.connect(_dst)
        for _q in sql_list:
            _cn.execute(_q)
        _cn.commit()
        _cn.close()
        return _dst

    def _chk68(path, fn):
        _cn = sqlite3.connect(path)
        try:
            return fn(_cn.cursor())
        finally:
            _cn.close()

    _gt = os.path.join(GPKG_DIR, "good_tiles.gpkg")
    _ft = os.path.join(GPKG_DIR, "features.gpkg")

    # B-1 data_type must be exact
    for _bad_dt in ("tile", "Tiles", "FEATURES", "raster"):
        _p = _mut68(_gt, "b1.gpkg", [f"UPDATE gpkg_contents SET data_type='{_bad_dt}'"])
        _r = _chk68(_p, _a1)
        _expect(_r[0] == "FAIL", f"B-1: data_type {_bad_dt!r} -> Req 1 FAIL",
                f"B-1: data_type {_bad_dt!r} gave Req 1 {_r[0]}")
    _p = _mut68(_gt, "b1.gpkg", ["UPDATE gpkg_contents SET data_type='tile'"])
    _r = _chk68(_p, _a3)
    _expect(_r[0] == "FAIL", "B-1: no recognised data category -> Req 3 FAIL (was N/A)",
            f"B-1: Req 3 returned {_r[0]}")
    _p = _mut68(_gt, "b1.gpkg", ["UPDATE gpkg_contents SET data_type='tile'"])
    _res = _a_all(sqlite3.connect(_p))
    _expect(score_results(_res)[2].startswith("NON-CONFORMANT"),
            "B-1: file with a mistyped data_type can no longer reach a passing verdict",
            f"B-1: verdict {score_results(_res)[2]}")

    # B-2 compound CRS recorded only in definition_12_063 is routed to Req 12
    _gp = os.path.join(_d68, "b2.gpkg")
    _gridded_db(_gp, _png_gray(256, 256, 16))
    _cn = sqlite3.connect(_gp)
    _cn.execute("ALTER TABLE gpkg_spatial_ref_sys ADD COLUMN definition_12_063 TEXT NOT NULL DEFAULT 'undefined'")
    _cn.execute("INSERT INTO gpkg_spatial_ref_sys (srs_name, srs_id, organization, "
                "organization_coordsys_id, definition, description, definition_12_063) "
                "VALUES ('Compound test', 99001, 'EPSG', 99001, 'undefined', NULL, ?)",
                ('COMPOUNDCRS["test",GEOGCRS["WGS 84"],VERTCRS["EGM2008 height"]]',))
    _cn.execute("UPDATE gpkg_tile_matrix_set SET srs_id=99001")
    _cn.execute("UPDATE gpkg_contents SET srs_id=99001")
    _cn.commit()
    _cn.close()
    _r11x, _r12x = _chk68(_gp, _a11), _chk68(_gp, _a12)
    _expect(_r11x[0] == "SKIPPED", "B-2: compound CRS in definition_12_063 is not judged by Req 11 (2D)",
            f"B-2: Req 11 returned {_r11x[0]}")
    _expect(_r12x[0] == "PASS*" and _r12x[2] == "EVIDENCE_MISSING",
            "B-2: Req 12 -> PASS*/EVIDENCE_MISSING for a compound CRS with an unlisted code",
            f"B-2: Req 12 returned {_r12x[0]}")

    # B-3 Req 13 allowlist is the union of Req 7-12 constants; unused rows are a note
    _p = _copy68(_gt, "b3.gpkg")
    _cn = sqlite3.connect(_p)
    _cn.execute("INSERT INTO gpkg_spatial_ref_sys (srs_name, srs_id, organization, "
                "organization_coordsys_id, definition, description, definition_12_063) VALUES "
                "('DE_DHDN / 3-degree Gauss-Kruger zone 2', 31466, 'EPSG', 31466, 'undefined', NULL, ?)",
                (WKT2_4326,))
    _cn.commit()
    _cn.close()
    _r = _chk68(_p, _a13)
    _expect("unused gpkg_spatial_ref_sys row" in _r[1] and "non-standard CRS used by content" not in _r[1],
            "B-3: unapproved but unreferenced SRS row is a note, not a content failure",
            "B-3: unused SRS row was treated as used by content")
    from dgiwg_validator.constants import ALLOWED_GRIDDED_3D_CRS as _g3d
    _expect(100100 in _g3d and 9518 in {9518}, "B-3: 3D gridded code 100100 is in the Req 12 constant",
            "B-3: constant missing")

    # M-1 unreadable / core-table-less files get a real report
    _junk = os.path.join(_d68, "junk.gpkg")
    with open(_junk, "wb") as _fh:
        _fh.write(b"this is not a sqlite database" * 50)
    _stub = os.path.join(_d68, "stub.gpkg")
    sqlite3.connect(_stub).close()
    _m1_dir = os.path.join(_d68, "m1")
    _p_m1 = run_validator(["--offline", "--no-install", "--quiet", "--output-dir", _m1_dir, _junk, _stub])
    for _nm in ("junk", "stub"):
        _j = _json_report(_m1_dir, _nm)
        _expect(_j.get("verdict") == "NON-CONFORMANT (automated checks)"
                and _j.get("requirements", {}).get("1", {}).get("status") == "FAIL",
                f"M-1: {_nm}.gpkg gets a report with Req 1 FAIL / NON-CONFORMANT",
                f"M-1: {_nm}.gpkg report: {_j.get('verdict')}")
    _expect(_p_m1.returncode == 1, "M-1: unreadable files make the run exit 1", f"M-1 exit {_p_m1.returncode}")

    # M-2 WAL: header flag alone is fine; a non-empty -wal sidecar is a FAIL
    _wp = _copy68(_gt, "m2_flag.gpkg")
    _cn = sqlite3.connect(_wp)
    _cn.execute("PRAGMA journal_mode=WAL")
    _cn.commit()
    _cn.close()
    for _sfx in ("-wal", "-shm"):
        if os.path.exists(_wp + _sfx) and os.path.getsize(_wp + _sfx) == 0:
            os.remove(_wp + _sfx)
    _r = _chk68(_wp, _a3)
    _expect("WAL" not in " ".join(l for l in _r[1].splitlines() if "journal_mode=WAL with" in l),
            "M-2: clean file with the WAL header flag but no -wal content does not FAIL on WAL",
            "M-2: WAL flag alone still FAILs")
    _wp2 = _copy68(_gt, "m2_live.gpkg")
    _cn = sqlite3.connect(_wp2)
    _cn.execute("PRAGMA journal_mode=WAL")
    _cn.execute("PRAGMA wal_autocheckpoint=0")
    _cn.execute("UPDATE gpkg_contents SET description='pending wal change'")
    _cn.commit()
    _wp3 = os.path.join(_d68, "m2_live_copy.gpkg")
    for _sfx in ("", "-wal", "-shm"):
        if os.path.exists(_wp3 + _sfx):
            os.remove(_wp3 + _sfx)
    shutil.copy2(_wp2, _wp3)
    if os.path.exists(_wp2 + "-wal"):
        shutil.copy2(_wp2 + "-wal", _wp3 + "-wal")
    _cn.close()
    if os.path.exists(_wp3 + "-wal") and os.path.getsize(_wp3 + "-wal") > 0:
        _cn = sqlite3.connect(f"file:{_wp3}?mode=ro", uri=True)
        _r = _a3(_cn.cursor())
        _cn.close()
        _expect(_r[0] == "FAIL" and "non-empty -wal sidecar" in _r[1],
                "M-2: non-empty -wal sidecar -> Req 3 FAIL",
                f"M-2: live-WAL file gave {_r[0]}")
    else:
        log("  SKIP M-2 live -wal case — SQLite did not leave a -wal file on this platform")

    # M-4 exact DGIWG registered name and organization/code mismatches are FAIL
    _p = _mut68(_ft, "m4a.gpkg", ["UPDATE gpkg_spatial_ref_sys SET srs_name='WGS 84 geodetic' WHERE srs_id=4326"])
    _r = _chk68(_p, _a9)
    _expect(_r[0] == "FAIL" and "does not exactly match DGIWG" in _r[1],
            "M-4: non-prescribed srs_name text -> Req 9 FAIL",
            f"M-4: {_r[0]} / {_r[1][:200]}")
    _p = _mut68(_ft, "m4b.gpkg", ["UPDATE gpkg_spatial_ref_sys SET organization_coordsys_id=3857 WHERE srs_id=4326"])
    _r = _chk68(_p, _a9)
    _expect(_r[0] == "FAIL" and "organization_coordsys_id" in _r[1],
            "M-4: organization_coordsys_id that disagrees with srs_id -> Req 9 FAIL",
            f"M-4: {_r[0]}")

    # M-5 failure lists are capped
    _p = _copy68(_ft, "m5.gpkg")
    _cn = sqlite3.connect(_p)
    for _i in range(300):
        _cn.execute("INSERT INTO parcels (geom, name) VALUES (?, 'junk')", (b"XXXXXXXXXXXX",))
    _cn.commit()
    _cn.close()
    _r = _chk68(_p, _a9)
    _expect(_r[0] == "FAIL" and len(_r[1].splitlines()) <= 30 and "more geometry header" in _r[1],
            "M-5: 300 bad geometry headers produce a capped failure list",
            f"M-5: {len(_r[1].splitlines())} lines")

    # M-6 absurd zoom_level / NULL-zero pixel size never crash or hang the run
    _p = _copy68(_gt, "m6.gpkg")
    _cn = sqlite3.connect(_p)
    _cn.execute("UPDATE gpkg_tile_matrix SET zoom_level=1000000000, pixel_x_size=0 "
                "WHERE rowid=(SELECT MIN(rowid) FROM gpkg_tile_matrix)")
    _cn.commit()
    _cn.close()
    import time as _t68
    _t0 = _t68.time()
    _res = _a_all(sqlite3.connect(_p))
    _expect(_t68.time() - _t0 < 60 and score_results(_res)[2].startswith("NON-CONFORMANT"),
            "M-6: absurd zoom_level / zero pixel size finishes quickly with a non-passing verdict",
            f"M-6: verdict {score_results(_res)[2]} in {_t68.time() - _t0:.1f}s")
    _errs = [k for k, v in _res.items() if isinstance(k, int) and v["status"] == "ERROR"]
    _expect(not _errs, "M-6: no check raised an exception on the malformed tile matrix",
            f"M-6: ERROR rows {_errs}")

    # v1.69 production-hardening regressions derived from normative tables.
    log("STEP: v1.69 - normative production-hardening regression tests")
    _expect(
        _table36 == {
            "geopackage": frozenset({"dataset"}),
            "table": frozenset({"series", "featureType", "model"}),
            "row": frozenset({"feature"}),
            "column": frozenset({"attributeType"}),
            "row/col": frozenset({"tile", "attribute"}),
        },
        "Table 36 exact reference_scope/md_scope mapping is encoded",
        f"Table 36 mapping unexpected: {_table36}",
    )

    _p = _mut68(_gt, "v169_bad_scope.gpkg", [
        "UPDATE gpkg_metadata SET md_scope='series' WHERE id=1"
    ])
    _r = _chk68(_p, _a19)
    _expect(_r[0] == "FAIL" and "Table 36" in _r[1],
            "Req 19 rejects series/geopackage metadata pairing",
            f"Req 19 scope pairing unexpected: {_r[0]} {_r[1][:200]}")

    _p = _mut68(_gt, "v169_table37.gpkg", [
        "UPDATE gpkg_spatial_ref_sys SET organization='OTHER' WHERE srs_id=3857"
    ])
    _r = _chk68(_p, _a24)
    _expect(_r[0] == "FAIL" and "Table37#1" in _r[1],
            "Req 24 treats mandatory Table 37 violations as FAIL",
            f"Req 24 Table 37 outcome unexpected: {_r[0]} {_r[1][:200]}")

    _p = _copy68(_ft, "v169_def063_compound.gpkg")
    _cn = sqlite3.connect(_p)
    _cn.execute("ALTER TABLE gpkg_spatial_ref_sys ADD COLUMN definition_12_063 TEXT")
    _cn.execute("UPDATE gpkg_spatial_ref_sys SET definition_12_063=? WHERE srs_id=4326",
                ('COMPOUNDCRS["bad",GEOGCRS["h"],VERTCRS["v",VDATUM["v"]]]',))
    _cn.commit()
    _cn.close()
    _r = _chk68(_p, _a14)
    _expect(_r[0] == "FAIL",
            "Req 14 detects a 2D compound CRS in definition_12_063",
            f"Req 14 definition_12_063 outcome unexpected: {_r[0]} {_r[1][:200]}")

    _compound_wrong = (
        'COMPOUNDCRS["custom",GEOGCRS["WGS 84",ID["EPSG",4326]],'
        'VERTCRS["other height",VDATUM["other"],ID["EPSG",5703]],ID["EPSG",9998]]'
    )
    _db = sqlite3.connect(":memory:")
    _db.executescript("""
        CREATE TABLE gpkg_spatial_ref_sys (
          srs_name TEXT, srs_id INTEGER, definition TEXT, definition_12_063 TEXT);
        CREATE TABLE gpkg_geometry_columns (table_name TEXT, srs_id INTEGER);
        INSERT INTO gpkg_geometry_columns VALUES ('f',9998);
    """)
    _db.execute("INSERT INTO gpkg_spatial_ref_sys VALUES ('custom',9998,'undefined',?)",
                (_compound_wrong,))
    _r = _a15(_db.cursor())
    _db.close()
    _expect(_r[0] == "FAIL" and "EPSG:9518" in _r[1],
            "Req 15 enforces the prescribed EPSG:9518 compound CRS",
            f"Req 15 compound outcome unexpected: {_r[0]} {_r[1][:200]}")

    _legacy_compound = (
        'COMPD_CS["legacy",GEOGCS["horizontal"],'
        'VERT_CS["vertical",VERT_DATUM["datum",2005]]]'
    )
    _db = sqlite3.connect(":memory:")
    _db.executescript("""
        CREATE TABLE gpkg_2d_gridded_coverage_ancillary (tile_matrix_set_name TEXT);
        CREATE TABLE gpkg_tile_matrix_set (table_name TEXT, srs_id INTEGER);
        CREATE TABLE gpkg_spatial_ref_sys (srs_id INTEGER, srs_name TEXT, definition TEXT);
        INSERT INTO gpkg_2d_gridded_coverage_ancillary VALUES ('dem');
        INSERT INTO gpkg_tile_matrix_set VALUES ('dem',100100);
    """)
    _db.execute("INSERT INTO gpkg_spatial_ref_sys VALUES (100100,'legacy',?)", (_legacy_compound,))
    _r = _a16(_db.cursor())
    _db.close()
    _expect(_r[0] == "PASS",
            "Req 16 accepts valid compound WKT from definition when definition_12_063 is absent",
            f"Req 16 legacy-column outcome unexpected: {_r[0]} {_r[1][:200]}")

    _p = _copy68(_gt, "v169_zoom_gap.gpkg")
    _cn = sqlite3.connect(_p)
    _cn.execute("DELETE FROM gpkg_tile_matrix WHERE zoom_level=1")
    _cn.commit()
    _cn.close()
    _r = _chk68(_p, _a28)
    _expect(_r[0] == "FAIL" and "consecutive" in _r[1],
            "Req 28 rejects a non-consecutive TMS subset",
            f"Req 28 gap outcome unexpected: {_r[0]} {_r[1][:200]}")

    _p = _copy68(_gt, "v169_single_zoom.gpkg")
    _cn = sqlite3.connect(_p)
    _cn.execute("DELETE FROM gpkg_tile_matrix WHERE zoom_level>0")
    _cn.execute("DELETE FROM osm_tiles WHERE zoom_level>0")
    _cn.commit()
    _cn.close()
    _r = _chk68(_p, _a29)
    _expect(_r[0] == "PASS",
            "Req 29 validates a single product-scale tile matrix",
            f"Req 29 single-scale outcome unexpected: {_r[0]} {_r[1][:200]}")

    _db = sqlite3.connect(":memory:")
    _db.executescript("""
        CREATE TABLE gpkg_contents (table_name TEXT, data_type TEXT);
        CREATE TABLE gpkg_spatial_ref_sys (srs_id INTEGER, srs_name TEXT);
        CREATE TABLE gpkg_tile_matrix_set (
          table_name TEXT, srs_id INTEGER, min_x REAL, min_y REAL, max_x REAL, max_y REAL);
        INSERT INTO gpkg_contents VALUES ('t','tiles');
        INSERT INTO gpkg_spatial_ref_sys VALUES (9999,'unknown');
        INSERT INTO gpkg_tile_matrix_set VALUES ('t',9999,0,0,1,1);
    """)
    _r = _a30(_db.cursor())
    _db.close()
    _expect(_r[0] == "PASS*" and _r[2] == "EVIDENCE_MISSING",
            "Req 30 blocks a clean verdict when the CRS extent oracle is unavailable",
            f"Req 30 unknown-extent outcome unexpected: {_r}")

    _db = sqlite3.connect(":memory:")
    _db.executescript("""
        CREATE TABLE gpkg_2d_gridded_coverage_ancillary (
          tile_matrix_set_name TEXT, field_name TEXT, quantity_definition TEXT);
        INSERT INTO gpkg_2d_gridded_coverage_ancillary VALUES ('dem','Elevation','height');
    """)
    _r = _a34(_db.cursor())
    _db.close()
    _expect(_r[0] == "FAIL" and "exactly Height" in _r[1],
            "Req 34 enforces field_name=Height",
            f"Req 34 field-name outcome unexpected: {_r}")

    _db = sqlite3.connect(":memory:")
    _db.executescript("""
        CREATE TABLE gpkg_2d_gridded_coverage_ancillary (tile_matrix_set_name TEXT);
        CREATE TABLE gpkg_tile_matrix (
          table_name TEXT, zoom_level INTEGER, pixel_x_size REAL, pixel_y_size REAL);
        INSERT INTO gpkg_2d_gridded_coverage_ancillary VALUES ('dem');
        INSERT INTO gpkg_tile_matrix VALUES ('dem',0,2.0,2.0);
        INSERT INTO gpkg_tile_matrix VALUES ('dem',1,1.00250626566416,1.00250626566416);
    """)
    _r = _a36(_db.cursor())
    _db.close()
    _expect(_r[0] == "FAIL",
            "Req 36 rejects a gridded zoom factor outside the strict tolerance",
            f"Req 36 factor outcome unexpected: {_r}")

    # ─────────────────────────────────────────────────────────────────────────
    # v1.70 REGRESSION TESTS — one per v1.69 audit finding (A-1 .. A-6, B-2)
    # ─────────────────────────────────────────────────────────────────────────
    log("STEP: v1.70 - v1.69 audit regression tests (A-1..A-6)")
    from dgiwg_validator.utils import f32_outward as _f32o, score_results as _score
    from dgiwg_validator.checks import _r2 as _b2, _r22 as _b22
    from dgiwg_validator.evidence import load_manifest as _load_ev, EvidenceError as _EvErr
    from dgiwg_validator.utils import open_gpkg
    from dgiwg_validator import config as _cfg
    import contextlib

    # A-1 unit: the float32 widening covers both SQLite roundings seen in the audit
    _expect(_f32o(169.0613781683317, True) >= 169.0614013671875
            and _f32o(-169.0689099421496, False) <= -169.0689239501953
            and _f32o(79.53164689159871, True) >= 79.53165435791016,
            "A-1: f32_outward covers Windows and Linux R*Tree rounding",
            "A-1: f32_outward too tight for observed R*Tree values")
    _expect(_f32o(10.0, True) < 10.00001 and _f32o(-10.0, False) > -10.00001,
            "A-1: f32_outward still detects an overrun of 1e-5 at 10 deg",
            "A-1: f32_outward is too loose")

    def _features_rtree(path, crs_ext="gpkg_crs_wkt", shift=0.0):
        if os.path.exists(path):
            os.remove(path)
        _cn = sqlite3.connect(path)
        _c = base_schema(_cn, valid_version=True)
        _c.execute("ALTER TABLE gpkg_spatial_ref_sys ADD COLUMN definition_12_063 "
                   "TEXT NOT NULL DEFAULT 'undefined'")
        _c.execute("INSERT INTO gpkg_spatial_ref_sys (srs_name, srs_id, organization, "
                   "organization_coordsys_id, definition, description, definition_12_063) "
                   "VALUES ('http://www.opengis.net/def/crs/EPSG/0/4326', 4326, 'EPSG', 4326, ?, "
                   "'World Geodetic System 1984', ?)", (WKT2_4326, WKT2_4326))
        _c.executescript("""
        CREATE TABLE gpkg_geometry_columns (
          table_name TEXT NOT NULL, column_name TEXT NOT NULL,
          geometry_type_name TEXT NOT NULL, srs_id INTEGER NOT NULL,
          z TINYINT NOT NULL, m TINYINT NOT NULL,
          CONSTRAINT pk_geom_cols PRIMARY KEY (table_name, column_name));
        CREATE TABLE roads (fid INTEGER PRIMARY KEY AUTOINCREMENT, geom POLYGON, name TEXT);
        CREATE VIRTUAL TABLE rtree_roads_geom USING rtree(id, minx, maxx, miny, maxy);
        CREATE TABLE gpkg_extensions (
          table_name TEXT, column_name TEXT, extension_name TEXT NOT NULL,
          definition TEXT NOT NULL, scope TEXT NOT NULL,
          CONSTRAINT ge_tce UNIQUE (table_name, column_name, extension_name));
        CREATE TABLE gpkg_metadata (
          id INTEGER PRIMARY KEY, md_scope TEXT NOT NULL DEFAULT 'dataset',
          md_standard_uri TEXT NOT NULL, mime_type TEXT NOT NULL DEFAULT 'text/xml',
          metadata TEXT NOT NULL DEFAULT '');
        CREATE TABLE gpkg_metadata_reference (
          reference_scope TEXT NOT NULL, table_name TEXT, column_name TEXT,
          row_id_value INTEGER, timestamp DATETIME NOT NULL,
          md_file_id INTEGER NOT NULL, md_parent_id INTEGER);
        """)
        _c.execute("INSERT INTO gpkg_geometry_columns VALUES ('roads','geom','POLYGON',4326,0,0)")
        _pts = [(-169.0689099421496, -79.95188958289233),
                (12.3456789012345, 45.678901234567),
                (169.0513781683317, 79.5216468915987)]
        _xs, _ys = [], []
        for _i, (_x, _y) in enumerate(_pts, 1):
            _ring = [(_x, _y), (_x + 0.01, _y), (_x + 0.01, _y + 0.01), (_x, _y + 0.01), (_x, _y)]
            _c.execute("INSERT INTO roads (fid, geom, name) VALUES (?,?,?)",
                       (_i, gpkg_geom_blob(wkb_polygon([_ring]), 4326), f"r{_i}"))
            _c.execute("INSERT INTO rtree_roads_geom VALUES (?,?,?,?,?)",
                       (_i, _x, _x + 0.01, _y, _y + 0.01))
            _xs += [_x, _x + 0.01]
            _ys += [_y, _y + 0.01]
        _c.execute("INSERT INTO gpkg_contents (table_name, data_type, identifier, description, "
                   "min_x, min_y, max_x, max_y, srs_id, last_change) VALUES "
                   "('roads','features','roads','road polygons',?,?,?,?,4326,"
                   "'2026-08-01T00:00:00Z')",
                   (min(_xs), min(_ys), max(_xs) - shift, max(_ys)))
        _def = ("http://www.geopackage.org/spec/#extension_crs_wkt" if crs_ext == "gpkg_crs_wkt"
                else "http://www.geopackage.org/spec/#extension_crs_wkt_1_1")
        _c.executemany("INSERT INTO gpkg_extensions VALUES (?,?,?,?,?)", [
            ("roads", "geom", "gpkg_rtree_index",
             "http://www.geopackage.org/spec/#extension_rtree", "write-only"),
            ("gpkg_metadata", None, "gpkg_metadata",
             "http://www.geopackage.org/spec/#extension_metadata", "read-write"),
            ("gpkg_metadata_reference", None, "gpkg_metadata",
             "http://www.geopackage.org/spec/#extension_metadata", "read-write"),
            ("gpkg_spatial_ref_sys", "definition_12_063", crs_ext, _def, "read-write"),
        ])
        _c.execute("INSERT INTO gpkg_metadata VALUES (1,'dataset','https://dgiwg.org/std/dmf/2.0',"
                   "'text/xml',?)", (_dmf_xml("dataset"),))
        _c.execute("INSERT INTO gpkg_metadata VALUES (2,'series','https://dgiwg.org/std/dmf/2.0',"
                   "'text/xml',?)", (_dmf_xml("series", "Roads series"),))
        _c.execute("INSERT INTO gpkg_metadata_reference VALUES "
                   "('geopackage',NULL,NULL,NULL,'2026-08-01T00:00:00Z',1,NULL)")
        _c.execute("INSERT INTO gpkg_metadata_reference VALUES "
                   "('table','roads',NULL,NULL,'2026-08-01T00:00:00Z',2,1)")
        _cn.commit()
        _cn.close()
        return path

    def _full(path):
        _cn = open_gpkg(path)
        _prev = _cfg.FULL_SCAN
        _cfg.FULL_SCAN = True
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                _res = _a_all(_cn)
        finally:
            _cfg.FULL_SCAN = _prev
            _cn.close()
        return _res

    _d70 = os.path.join(TEST_ROOT, "v170")
    os.makedirs(_d70, exist_ok=True)
    _pf = _features_rtree(os.path.join(_d70, "features_rtree_good.gpkg"))
    _rf = _full(_pf)
    _cnt, _tot, _vd, _vc = _score(_rf)
    _bad_rows = {k: v["status"] for k, v in _rf.items()
                 if isinstance(k, int) and v["status"] in ("FAIL", "ERROR")}
    _expect(not _bad_rows and _vd == "AUTOMATED CHECKS PASSED — EXTERNAL EVIDENCE REQUIRED",
            "A-1: positive features fixture with a real SQLite R*Tree passes (no FAIL)",
            f"A-1: positive features fixture failed: {_bad_rows} verdict={_vd} "
            f"Req24={str(_rf.get(24, {}).get('detail'))[:300]}")
    _pf_over = _features_rtree(os.path.join(_d70, "features_rtree_overrun.gpkg"), shift=0.001)
    _ro = _full(_pf_over)
    _expect(_ro[24]["status"] == "FAIL" and "bbox MISMATCH" in str(_ro[24]["detail"]),
            "A-1: a real 0.001 deg bbox overrun is still a Req 24 FAIL",
            f"A-1: real overrun not detected: {_ro[24]['status']}")

    _p11 = _features_rtree(os.path.join(_d70, "features_crs_wkt_1_1.gpkg"), crs_ext="gpkg_crs_wkt_1_1")
    _r = _chk68(_p11, _a3)
    _expect(_r[0] == "PASS" and "satisfied by gpkg_crs_wkt_1_1" in _r[1],
            "A-3: gpkg_crs_wkt_1_1 satisfies the F.10 gpkg_crs_wkt requirement (Req 3 PASS)",
            f"A-3: Req 3 with only gpkg_crs_wkt_1_1: {_r[0]} {_r[1][:200]}")

    _pq = _copy68(_gt, "v170_quote.gpkg")
    _cn = sqlite3.connect(_pq)
    _cn.executescript("""
      ALTER TABLE osm_tiles RENAME TO "map""tiles";
      UPDATE gpkg_contents SET table_name='map"tiles';
      UPDATE gpkg_tile_matrix SET table_name='map"tiles';
      UPDATE gpkg_tile_matrix_set SET table_name='map"tiles';
      UPDATE gpkg_metadata_reference SET table_name='map"tiles' WHERE table_name='osm_tiles';
    """)
    _cn.commit()
    _cn.close()
    _r = _chk68(_pq, _b2)
    _expect(_r[0] != "FAIL",
            "A-4: a table name containing a double quote no longer breaks Req 2",
            f"A-4: Req 2 with quoted table name: {_r[0]} {_r[1][:200]}")

    _stub = ("<a><fileIdentifier/><language/><characterSet/><hierarchyLevel/>"
             "<contact/><dateStamp/><identificationInfo/></a>")
    _ps = _copy68(_gt, "v170_stub.gpkg")
    _cn = sqlite3.connect(_ps)
    _cn.execute("UPDATE gpkg_metadata SET metadata=?", (_stub,))
    _cn.commit()
    _cn.close()
    _r19s = _chk68(_ps, _a19)
    _r22s = _chk68(_ps, _b22)
    _expect(_r19s[0] == "FAIL" and _r22s[0] == "FAIL",
            "A-5: a stub non-ISO record fails Req 19 and Req 22",
            f"A-5: stub record: Req 19={_r19s[0]} Req 22={_r22s[0]}")
    _pt = _copy68(_gt, "v170_notitle.gpkg")
    _cn = sqlite3.connect(_pt)
    _cn.execute("UPDATE gpkg_metadata SET metadata=? WHERE id=2",
                (_dmf_xml("series", "").replace("<gco:CharacterString></gco:CharacterString>", ""),))
    _cn.commit()
    _cn.close()
    _r = _chk68(_pt, _b22)
    _expect(_r[0] == "FAIL" and "title" in _r[1],
            "A-5: an empty citation title fails Req 22",
            f"A-5: empty title: {_r[0]} {_r[1][:200]}")

    _pm = _copy68(_gt, "v170_scope_mismatch.gpkg")
    _cn = sqlite3.connect(_pm)
    _cn.execute("UPDATE gpkg_metadata SET metadata=? WHERE id=2", (_dmf_xml("dataset"),))
    _cn.commit()
    _cn.close()
    _r = _chk68(_pm, _b22)
    _expect(_r[0] == "FAIL" and "md_scope is 'series'" in _r[1],
            "A-6: series row whose record says hierarchyLevel=dataset fails Req 22",
            f"A-6: scope mismatch: {_r[0]} {_r[1][:200]}")
    _pd = _copy68(_gt, "v170_dup_id.gpkg")
    _cn = sqlite3.connect(_pd)
    _cn.execute("UPDATE gpkg_metadata SET metadata=? WHERE id=1", (DMF_XML,))
    _cn.execute("UPDATE gpkg_metadata SET metadata=? WHERE id=2",
                (DMF_XML.replace('codeListValue="dataset">dataset', 'codeListValue="series">series'),))
    _cn.commit()
    _cn.close()
    _r = _chk68(_pd, _a19)
    _expect(_r[0] == "FAIL" and "share the record identifier" in _r[1],
            "A-6: duplicate fileIdentifier across records fails Req 19",
            f"A-6: duplicate identifier: {_r[0]} {_r[1][:200]}")

    # B-2: artifact content is read
    _free = os.path.join(_d70, "free_text_artifact.txt")
    with open(_free, "w", encoding="utf-8") as _fh:
        _fh.write("No test suite was run. This file is free text.\n")
    _free_sha = _hashlib.sha256(open(_free, "rb").read()).hexdigest()
    _ev_free = _manifest("ev_free_text.json", [{
        "suite": "OGC_GPKG_1_4", "req": [1, 2], "result": "PASS", "reviewer": "x",
        "date": "2026-11-11", "sha256": _sha, "artifact": _free, "artifact_sha256": _free_sha}])
    try:
        _load_ev(_ev_free)
        _rej = False
    except _EvErr as _e:
        _rej = "TestNG or EARL" in str(_e)
    _expect(_rej, "B-2: free-text artifact rejected for an OGC suite",
            "B-2: free-text artifact accepted for an OGC suite")
    _tn_fail = os.path.join(_d70, "testng-failed.xml")
    with open(_tn_fail, "w", encoding="utf-8") as _fh:
        _fh.write('<testng-results total="10" passed="9" failed="1" skipped="0"/>')
    _tn_fail_sha = _hashlib.sha256(open(_tn_fail, "rb").read()).hexdigest()
    _ev_contra = _manifest("ev_contradiction.json", [{
        "suite": "OGC_GPKG_1_4", "req": [1, 2], "result": "PASS", "reviewer": "x",
        "date": "2026-11-11", "sha256": _sha, "artifact": _tn_fail,
        "artifact_sha256": _tn_fail_sha}])
    try:
        _load_ev(_ev_contra)
        _rej = False
    except _EvErr as _e:
        _rej = "contradicts" in str(_e)
    _expect(_rej, "B-2: PASS entry rejected when the TestNG artifact records a failure",
            "B-2: PASS entry accepted although the artifact records a failure")
    _earl = os.path.join(_d70, "earl-results.rdf")
    with open(_earl, "w", encoding="utf-8") as _fh:
        _fh.write('<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
                  'xmlns:earl="http://www.w3.org/ns/earl#"><earl:Assertion><earl:result>'
                  '<earl:TestResult><earl:outcome rdf:resource="http://www.w3.org/ns/earl#passed"/>'
                  '</earl:TestResult></earl:result></earl:Assertion></rdf:RDF>')
    _earl_sha = _hashlib.sha256(open(_earl, "rb").read()).hexdigest()
    _ents = _load_ev(_manifest("ev_earl.json", [{
        "suite": "OGC_17_066R2", "req": 33, "result": "PASS", "reviewer": "x",
        "date": "2026-11-11", "sha256": _sha, "artifact": _earl, "artifact_sha256": _earl_sha}]))
    _expect(_ents[0]["verification"] == "machine-checked"
            and _ents[0]["artifact_summary"]["format"] == "EARL",
            "B-2: EARL artifact parsed and machine-checked",
            f"B-2: EARL artifact not machine-checked: {_ents[0]}")
    _syn = {1: {"status": "PASS", "evidence": {"applied": True, "verification": "machine-checked"}},
            18: {"status": "PASS", "evidence": {"applied": True, "verification": "attested"}}}
    _syn2 = {1: {"status": "PASS", "evidence": {"applied": True, "verification": "machine-checked"}}}
    _expect(_score(_syn)[2] == "CONFORMANT — EXTERNAL EVIDENCE ATTESTED (not machine-checked)"
            and _score(_syn2)[2] == "CONFORMANT (automated checks + machine-checked external evidence)",
            "B-2: verdict separates attested from machine-checked evidence",
            f"B-2: verdict tiers unexpected: {_score(_syn)[2]} / {_score(_syn2)[2]}")

    checks += nonlocal_checks[0]

    # 30. Summary ----------------------------------------------------------------
    log("=" * 70)
    log(f"RESULT: {checks - len(failures)}/{checks} assertions passed")
    if failures:
        log("FAILURES:")
        for f in failures:
            log(f"  FAIL: {f}")
        log(f"Log file: {LOG_PATH}")
        log("Send this log file back for analysis.")
        sys.exit(1)
    log("ALL TESTS PASSED")
    log(f"Log file: {LOG_PATH}")
    sys.exit(0)


if __name__ == "__main__":
    main()
