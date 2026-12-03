# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026 Eui Soo SON
"""Utility helpers for the DGIWG validator (v1.69).

Library probing, SQLite/GeoPackage helpers, file profile collection,
result scoring, and the interactive file-picker dialog.
"""
import os
import sys
import re
import sqlite3
import subprocess
import tempfile
import datetime
import math
import struct
import urllib.request
import urllib.error
from pathlib import Path
from collections import defaultdict
from xml.etree import ElementTree as ET
from .constants import NET_TIMEOUT, STATUS_ICON, TILE_SIZE, TILE_W, TILE_H
from .constants import PASSSTAR_BLOCKING_REASONS, PASSSTAR_DEFAULT_REASON
from .constants import PASSSTAR_EXTERNAL_REASONS, PASSSTAR_LOCAL_REASONS
LIBRARY_STATUS: dict = {}

def _try_import(pkg_name: str) -> bool:
    """Return True if the package can be imported successfully.

    Handles special cases where the pip package name differs from the
    import name (e.g. Pillow is installed as 'Pillow' but imported as 'PIL').

    Catches ImportError AND OSError/Exception broadly — some packages on Windows
    raise OSError at import time when required system DLLs are absent.
    """
    import importlib
    # Explicit import-name overrides (pip name → actual import name)
    _IMPORT_NAME_MAP = {
        "pillow": "PIL",
        "PIL":    "PIL",
        "scikit-learn": "sklearn",
    }
    actual = _IMPORT_NAME_MAP.get(pkg_name, _IMPORT_NAME_MAP.get(
        pkg_name.lower(), pkg_name.replace("-", "_")
    ))
    try:
        importlib.import_module(actual)
        return True
    except ImportError:
        return False
    except Exception:
        # Catches OSError (missing system DLLs e.g. weasyprint/GTK on Windows),
        # AttributeError, and any other failure that can occur at import time.
        return False


def _pip_install(pkg_name: str) -> tuple:
    """
    Attempt to install pkg_name via pip.
    Returns (success: bool, output: str).

    Platform behaviour:
      - Linux/Mac: passes --break-system-packages (needed on Debian/Ubuntu
        where the system Python is managed by apt).
      - Windows: omits --break-system-packages (flag is unrecognised and
        causes pip to exit with an error on Windows Python installs).

    Already-installed packages: pip returns exit code 0 with
    "Requirement already satisfied" — treated as success.
    """
    is_windows = sys.platform.startswith("win")

    base_cmd = [pkg_name]
    flags = [] if is_windows else ["--break-system-packages"]

    pip_cmds = [
        [sys.executable, "-m", "pip", "install"] + base_cmd + flags,
        (["pip3", "install"] + base_cmd + flags) if not is_windows else None,
        (["pip",  "install"] + base_cmd + flags) if not is_windows else None,
    ]
    pip_cmds = [c for c in pip_cmds if c]  # drop None entries

    last_out = ""
    for cmd in pip_cmds:
        try:
            result = subprocess.run(
                cmd,
                capture_output=True, text=True, timeout=120
            )
            last_out = (result.stdout + result.stderr).strip()
            if result.returncode == 0:
                return True, last_out
            # On Windows, pip may return non-zero for --break-system-packages
            # even though install succeeded — check output for success signal
            if "Successfully installed" in last_out or \
               "already satisfied" in last_out.lower():
                return True, last_out
        except (FileNotFoundError, subprocess.TimeoutExpired) as e:
            last_out = str(e)
            continue
    return False, last_out

def _check_and_offer_install(import_name: str, pip_name: str, description: str,
                              interactive_mode: bool = False) -> bool:
    """
    Check whether import_name is importable. If not, prompt the user to
    install pip_name. Return True if the library is available (either already
    installed or successfully installed after the prompt).

    Behaviour:
      - If already installed → return True immediately, no prompt.
      - CLI mode (interactive_mode=False): print a Y/N prompt to stdout.
      - Interactive mode (interactive_mode=True): show a tkinter messagebox.
      - If user declines OR install fails → return False (fallback will be used).
    """
    if _try_import(import_name):
        return True  # already available

    # (v1.69) A frozen (PyInstaller) build cannot pip-install into itself; offering to
    # do so only produced a misleading prompt.
    if getattr(sys, "frozen", False):
        return False

    pkg_label = f"{pip_name} ({description})"

    # ── CLI prompt ────────────────────────────────────────────────────────────
    if not interactive_mode:
        print()
        print(f"  ┌─ Optional library missing ─────────────────────────────┐")
        print(f"  │  {pkg_label:<54} │")
        print(f"  │  This library improves validation accuracy.            │")
        print(f"  │  Install it now? (Y to install / N to skip)            │")
        print(f"  └────────────────────────────────────────────────────────┘")
        try:
            answer = input("  Install now? [y/N]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            answer = "n"
        if answer not in ("y", "yes"):   # (v1.69) default is now No: Enter skips the install
            print(f"  Skipped. {pip_name} checks will use structural fallback.\n")
            return False
        print(f"  Installing {pip_name} …")
        ok, out = _pip_install(pip_name)
        if ok:
            print(f"  ✅ {pip_name} installed successfully.")
            # Clear any cached ImportError so Python re-scans sys.path.
            # Use the actual import name (not lowercased) — PIL ≠ pil.
            for mod_key in list(sys.modules.keys()):
                if mod_key == import_name or mod_key.startswith(import_name + "."):
                    del sys.modules[mod_key]
            if _try_import(import_name):
                print(f"  ✅ {import_name} imported OK — full checks enabled.\n")
                return True
            else:
                print(f"  ⚠  pip reported success but import still failed.")
                print(f"     You may need to restart the script.")
                print(f"     Falling back to structural check for {pip_name}.\n")
                return False
        else:
            print(f"  ❌ Install failed. Output:")
            for line in out.splitlines()[-6:]:
                print(f"     {line}")
            print(f"  Falling back to structural check for {pip_name}.\n")
            return False

    # ── Tkinter / interactive prompt ──────────────────────────────────────────
    try:
        import tkinter as tk
        from tkinter import messagebox
    except ImportError:
        # No tkinter — fall through to a non-interactive skip
        return False

    root = tk.Tk()
    root.withdraw()
    msg = (
        f"Optional library missing: {pkg_label}\n\n"
        f"This library improves validation accuracy.\n\n"
        f"Install it now using pip?\n"
        f"(Clicking 'No' will use the structural fallback for this check.)"
    )
    answer = messagebox.askyesno("Install Optional Library?", msg)
    root.destroy()

    if not answer:
        return False

    # Show progress window
    prog_root = tk.Tk()
    prog_root.title(f"Installing {pip_name}…")
    prog_root.geometry("420x120")
    prog_root.resizable(False, False)
    tk.Label(prog_root, text=f"Installing {pkg_label}…",
             font=("Arial", 11), wraplength=390, pady=20).pack()
    status_var = tk.StringVar(value="Please wait…")
    tk.Label(prog_root, textvariable=status_var, font=("Arial", 9),
             fg="#555").pack()
    prog_root.update()

    ok, out = _pip_install(pip_name)
    prog_root.destroy()

    if ok and _try_import(import_name):
        try:
            import tkinter as _tk2
            from tkinter import messagebox as _mb2
            r2 = _tk2.Tk(); r2.withdraw()
            _mb2.showinfo("Install Successful",
                          f"✅ {pip_name} installed and imported successfully.\n"
                          f"Full checks for this requirement are now enabled.")
            r2.destroy()
        except Exception:
            pass
        return True
    else:
        try:
            import tkinter as _tk2
            from tkinter import messagebox as _mb2
            r2 = _tk2.Tk(); r2.withdraw()
            is_windows = sys.platform.startswith("win")
            manual_cmd = (f"  pip install {pip_name}" if is_windows
                          else f"  pip install {pip_name} --break-system-packages")
            _mb2.showwarning("Install Failed",
                             f"❌ Could not install {pip_name}.\n\n"
                             f"The structural fallback check will be used instead.\n\n"
                             f"To install manually:\n{manual_cmd}")
            r2.destroy()
        except Exception:
            pass
        return False


def _probe_optional_libraries(
    interactive_mode: bool = False,
    skip_install: bool = False,
) -> None:
    """
    Called once at startup. Checks pyproj, shapely, Pillow and lxml.
    Populates LIBRARY_STATUS with the result for each.

    Args:
        interactive_mode: True in GUI/Tkinter flow (uses dialog boxes);
                          False in CLI flow (prints Y/N prompts to stdout).
        skip_install:     When True (--no-install flag), suppress all install
                          prompts. Libraries already present are still used;
                          missing ones silently become PASS* fallbacks.
    """
    # v1.59 fix: lxml added to the probe.  _r18() uses lxml.etree.XMLSchema to
    # run the bundled DMF XSD against each metadata document, and silently
    # skips that validation when lxml is absent (`except ImportError: pass`).
    # Because lxml was not in this list, the user was never told the deepest
    # Req 18 check had been skipped, was never offered the install, and
    # LIBRARY_STATUS carried no entry for it — a metadata document with wrong
    # element order would report as clean on a machine without lxml and dirty
    # on a machine with it, with nothing in the report to explain why.
    libs = [
        ("pyproj",     "pyproj",      "Req 13 — datum name EPSG cross-check (offline)"),
        ("shapely",    "shapely",     "Req 24 — OGC geometry validity (WKB decode)"),
        ("PIL",        "Pillow",      "Req 26 — tile BLOB pixel dimension decode"),
        ("lxml",       "lxml",        "Req 18 — DMF metadata XSD structural validation"),
    ]
    any_missing = any(not _try_import(imp) for imp, _, _ in libs)

    if any_missing:
        if not interactive_mode:
            print()
            print("  ─── Optional library check ───────────────────────────────")
        if skip_install and any_missing:
            print("  [--no-install] Install prompts suppressed.")

    for import_name, pip_name, desc in libs:
        if _try_import(import_name):
            LIBRARY_STATUS[pip_name] = True
            if not interactive_mode and any_missing:
                print(f"  ✅ {pip_name:<10} already installed")
        else:
            if skip_install:
                LIBRARY_STATUS[pip_name] = False
                if not interactive_mode:
                    print(f"  ⚠  {pip_name:<10} not available — structural fallback will be used")
            else:
                result = _check_and_offer_install(
                    import_name, pip_name, desc, interactive_mode=interactive_mode
                )
                LIBRARY_STATUS[pip_name] = result
                if not interactive_mode and not result:
                    print(f"  ⚠  {pip_name:<10} not available — structural fallback will be used")

    if any_missing and not interactive_mode:
        print("  ──────────────────────────────────────────────────────────")
        print()


# ──────────────────────────────────────────────────────────────────────────────
# INTERNET CHECK HELPERS
# ──────────────────────────────────────────────────────────────────────────────

# Default network timeout in seconds for all HTTP checks (Req 7, 20, 21, 35–37).
# Override at runtime via --timeout N on the command line.
# Set lower on slow networks; increase if EPSG lookups time out.
def open_gpkg(path: str) -> sqlite3.Connection:
    """Open a GeoPackage as a SQLite connection.

    Raises:
        ValueError  — if the file is not a valid SQLite database, is
                      encrypted/locked, or fails SQLite's own integrity check.
    """
    try:
        # Open read-only via URI to prevent any accidental writes and avoid
        # SQLite creating a WAL journal file alongside the GeoPackage.
        uri = "file:{}?mode=ro".format(
            urllib.request.pathname2url(os.path.abspath(path))
        )
        conn = sqlite3.connect(uri, uri=True)
        conn.text_factory = lambda b: b.decode("utf-8", errors="replace") \
            if isinstance(b, (bytes, bytearray)) else b
    except sqlite3.DatabaseError as exc:
        raise ValueError(f"Cannot open '{os.path.basename(path)}' as SQLite: {exc}") from exc

    # Quick structural sanity check — catches truncated / encrypted / non-SQLite files
    # before any requirement check tries to query tables.
    try:
        row = conn.execute("PRAGMA integrity_check(1)").fetchone()
        if row is None or row[0] != "ok":
            conn.close()
            raise ValueError(
                f"SQLite integrity_check failed for '{os.path.basename(path)}': "
                f"{row[0] if row else 'no result'}"
            )
    except sqlite3.DatabaseError as exc:
        conn.close()
        raise ValueError(
            f"'{os.path.basename(path)}' is not a valid SQLite/GeoPackage file: {exc}"
        ) from exc

    return conn


def table_exists(cursor, name):
    cursor.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,))
    return cursor.fetchone() is not None


def column_exists(cursor, table, col):
    # (v1.70, audit A-4) quote the identifier properly; v1.69 interpolated it
    # inside "...", so a table name containing a double quote broke the PRAGMA
    # and every column looked missing (false Req 2 FAIL).
    try:
        cursor.execute(f"PRAGMA table_info({_quote_ident(table)})")
        return any(r[1] == col for r in cursor.fetchall())
    except Exception:
        return False


def _quote_ident(name: str) -> str:
    """
    Return a safely double-quoted SQLite identifier.

    SQLite allows any characters in identifiers when double-quoted.
    The only character that needs escaping inside double-quoted identifiers
    is the double-quote itself, which is escaped by doubling it ("").

    This replaces the old _sql_safe() regex guard (which only allowed
    ASCII letters, digits, and underscores) with a proper quoting strategy
    that handles spaces, hyphens, Korean/Unicode characters, and other
    valid-but-unusual table/column names that GeoPackage producers may use.

    Usage:
        qi = _quote_ident(tname)
        cursor.execute(f"SELECT 1 FROM {qi}")
    """
    escaped = name.replace('"', '""')
    return f'"{escaped}"'


def _f32_bits(value: float) -> int:
    return struct.unpack("<I", struct.pack("<f", value))[0]


def _f32_from_bits(bits: int) -> float:
    return struct.unpack("<f", struct.pack("<I", bits & 0xFFFFFFFF))[0]


def _f32_step(value: float, toward_positive: bool) -> float:
    """Return the adjacent float32 value of a float32-representable `value`."""
    if value == 0.0:
        tiny = _f32_from_bits(1)
        return tiny if toward_positive else -tiny
    bits = _f32_bits(value)
    if (value > 0) == toward_positive:
        bits += 1        # magnitude grows
    else:
        bits -= 1        # magnitude shrinks
    return _f32_from_bits(bits)


def f32_outward(value: float, upper: bool, ulps: int = 2) -> float:
    """(v1.70, audit B-1) Widen a double-precision bound to the float32 grid.

    SQLite's R*Tree module stores coordinates as 32-bit floats and rounds
    them *outward* (min down, max up).  How far outward depends on the SQLite
    build: the audit saw Windows and Linux builds store different float32
    values for the same coordinate (SQLite's rtreeValueUp/Down multiply by
    1 +/- 2**-23, which can land one or two float32 steps beyond the nearest
    outward value).  This returns `value` rounded outward to float32 and then
    moved a further `ulps` float32 steps outward (default 2), so an R*Tree
    envelope written by any conforming SQLite build is accepted while a real
    overrun of more than about three float32 steps (relative 3.6e-7) is still
    detected.
    Non-finite or out-of-float32-range input is returned unchanged.
    """
    if value is None or not math.isfinite(value) or abs(value) > 3.0e38:
        return value
    f = struct.unpack("<f", struct.pack("<f", value))[0]   # nearest float32
    if upper and f < value:
        f = _f32_step(f, True)
    elif not upper and f > value:
        f = _f32_step(f, False)
    for _ in range(max(0, int(ulps))):
        f = _f32_step(f, upper)
    return f


def get_data_categories(cursor):
    """Return set of: 'features', 'tiles', 'gridded' present in the file.

    Queries ``gpkg_contents.data_type`` and buckets distinct values into the
    three DGIWG-relevant categories.  If ``gpkg_contents`` is missing or the
    database is locked/corrupt, a ``sqlite3.Error`` is caught and a warning
    is printed — callers receive an empty set but at least have visibility
    that category detection failed rather than silently assuming the file
    contains no data.  Non-sqlite errors intentionally propagate so real
    bugs surface during development.
    """
    cats = set()
    try:
        cursor.execute("SELECT DISTINCT data_type FROM gpkg_contents")
        for (dt,) in cursor.fetchall():
            dt = (dt or "").lower()
            if "gridded" in dt or "coverage" in dt:
                cats.add("gridded")
            elif dt == "features":
                cats.add("features")
            elif dt == "tiles":
                cats.add("tiles")
    except sqlite3.Error as _cat_err:
        # v1.52: narrowed from bare Exception — surface DB-level failures so
        # downstream requirement checks do not proceed on a misleading empty set.
        print(f"  [warn] get_data_categories: {_cat_err} — returning empty category set")
    return cats


# ──────────────────────────────────────────────────────────────────────────────
# STANDALONE HELPER FUNCTIONS (called by individual requirement checks)
# ──────────────────────────────────────────────────────────────────────────────

def _check_xml_xsd(xml_text, xsd_schema):
    """Validate XML text against a pre-compiled ``lxml.etree.XMLSchema``.

    This is where the script feeds the metadata BLOB into the ``lxml`` schema
    validator.  It encapsulates the XSD validation path used by Req 18 so that
    the logic is testable in isolation and the call site in ``_r18()`` remains
    concise.

    Parameters
    ----------
    xml_text : str
        Raw XML string — the ``metadata`` field from ``gpkg_metadata``.
    xsd_schema : lxml.etree.XMLSchema or None
        A compiled schema object returned by ``lxml.etree.XMLSchema()``.
        When *None* (lxml not installed or XSD compilation failed) the
        function returns gracefully with ``(True, "XSD validation skipped …")``.

    Returns
    -------
    tuple[bool, str]
        ``(is_valid, message)`` where *message* summarises the outcome.
        On XSD failure the first five error lines are concatenated into
        *message*.  ``is_valid`` is always ``True`` when the check is
        skipped so that callers can safely append *message* to their
        ``ok`` list rather than their ``issues`` list.
    """
    if xsd_schema is None:
        return (True, "XSD validation skipped — no schema provided")
    try:
        from lxml import etree as _lxml_etree
        _lxml_root = _lxml_etree.fromstring(xml_text.strip().encode("utf-8"))
        valid = xsd_schema.validate(_lxml_root)
        if valid:
            return (True, "XSD structural validation ✓")
        msgs = [f"line {e.line}: {e.message}" for e in xsd_schema.error_log]
        return (False, "XSD structural validation FAILED — " + "; ".join(msgs[:5]))
    except Exception as exc:
        return (True, f"XSD validation skipped: {exc}")


# Envelope indicator (flags byte bits 1-3) -> envelope byte length.
# Codes 5-7 are reserved/invalid per OGC 12-128r15 Table 6.
_GPKG_ENVELOPE_SIZES = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}


def _wkb_zm_flags(wkb_data):
    """Derive (has_z, has_m, type_code) from the WKB geometry type field.

    v1.60 fix: Z and M presence is encoded in the WKB geometry *type code*,
    not in the GeoPackage header flags byte.  See ``_decode_gpkg_geom_header``
    for why the previous flags-byte reading was wrong.

    Encodings handled:

    * ISO / OGC 06-103r4 WKB — the type code carries a thousands offset:
      ``0xxx`` = XY, ``1xxx`` = XYZ, ``2xxx`` = XYM, ``3xxx`` = XYZM.
    * PostGIS EWKB — high bits on the type code: ``0x80000000`` = Z,
      ``0x40000000`` = M.  GeoPackage mandates ISO WKB, but some producers
      write EWKB, so it is decoded rather than misread.

    Parameters
    ----------
    wkb_data : bytes
        The WKB payload (byte-order byte first), i.e. the slice returned in
        ``_decode_gpkg_geom_header()["wkb_data"]``.

    Returns
    -------
    tuple[bool | None, bool | None, int | None]
        ``(has_z, has_m, type_code)``.  All three are ``None`` when the
        payload is too short or the byte-order byte is not 0/1 — callers
        must treat ``None`` as "unknown", never as "absent".
    """
    if wkb_data is None or len(wkb_data) < 5:
        return (None, None, None)
    bo = wkb_data[0]
    if bo == 1:
        endian = "little"
    elif bo == 0:
        endian = "big"
    else:
        return (None, None, None)
    code = int.from_bytes(wkb_data[1:5], endian)

    # PostGIS EWKB high-bit dimension flags
    if code & 0x80000000 or code & 0x40000000:
        return (bool(code & 0x80000000), bool(code & 0x40000000), code)

    band = code // 1000
    if band == 0:
        return (False, False, code)
    if band == 1:
        return (True, False, code)
    if band == 2:
        return (False, True, code)
    if band == 3:
        return (True, True, code)
    return (None, None, code)


def _decode_gpkg_geom_header(blob):
    """Decode the GeoPackage binary geometry header from a geometry BLOB.

    Implements the header layout defined in OGC 12-128r15 \u00a72.1.3 and is
    called by ``_r24()`` for every sampled geometry BLOB.

    Header layout::

        bytes 0-1  : magic  (``GP``)
        byte  2    : version
        byte  3    : flags
        bytes 4-7  : srs_id  (int32, byte order per flags bit 0)
        bytes 8-N  : optional envelope  (0 / 32 / 48 / 64 bytes)

    Flags byte (byte 3) bit layout::

        bit  0 (mask 0x01) : byte order of the header  (1 = little-endian)
        bits 1-3 (mask 0x0E) : envelope indicator
                                 0 = no envelope        (0 bytes)
                                 1 = XY                 (32 bytes)
                                 2 = XYZ                (48 bytes)
                                 3 = XYM                (48 bytes)
                                 4 = XYZM               (64 bytes)
                                 5-7 = invalid / reserved
        bit  4 (mask 0x10) : empty-geometry flag
        bit  5 (mask 0x20) : ExtendedGeoPackageBinary marker

    v1.60 fix (critical): this function previously reported
    ``has_z = flags & 0x02`` and ``has_m = flags & 0x04``.  There are no Z or
    M flags in the GeoPackage header \u2014 bits 1-3 are the *envelope indicator*,
    so those masks were reading envelope bits.  The practical effect was a
    false Req 24 "Z/M consistency" failure on ordinary files: any 2D geometry
    written with an XY envelope (envelope code 1, which GDAL and QGIS write
    for every non-point layer) has bit 1 set and was reported as
    "declared z=0 (prohibited) but header Z-flag=1", while a genuine 3D
    geometry stored without an envelope was reported as having no Z.  Z/M is
    now derived from the WKB geometry type code via ``_wkb_zm_flags()``.

    Parameters
    ----------
    blob : bytes-like
        Raw geometry BLOB as returned by SQLite.

    Returns
    -------
    dict or None
        On success, a dict with keys:

        * ``magic_ok``       - True when bytes 0-1 are ``GP``
        * ``version``        - header version byte
        * ``flags``          - raw flags byte (int)
        * ``byte_order``     - 1 = little-endian header, 0 = big-endian
        * ``srs_id``         - signed int32 CRS identifier from the header
        * ``envelope_code``  - envelope indicator value (0-7)
        * ``envelope_valid`` - False when the indicator is a reserved value
        * ``is_empty``       - True when the empty-geometry flag is set
        * ``extended``       - True when the ExtendedGeoPackageBinary bit is set
        * ``header_size``    - total header length in bytes
        * ``has_z``          - True / False / None (None = could not decode)
        * ``has_m``          - True / False / None (None = could not decode)
        * ``wkb_type``       - raw WKB geometry type code, or None
        * ``wkb_data``       - bytes slice beginning at the WKB payload

        Returns *None* when the blob contains fewer than 8 bytes and
        therefore cannot hold a valid GeoPackage geometry header.
    """
    raw = bytes(blob)
    if len(raw) < 8:
        return None
    flags          = raw[3]
    byte_order     = flags & 0x01
    srs_id         = struct.unpack("<i" if byte_order else ">i", raw[4:8])[0]
    envelope_code  = (flags >> 1) & 0x07
    envelope_size  = _GPKG_ENVELOPE_SIZES.get(envelope_code)
    envelope_valid = envelope_size is not None
    if not envelope_valid:
        # Reserved indicator - the payload offset is unknowable.  Fall back to
        # the no-envelope offset and let the caller report it via
        # envelope_valid rather than silently decoding garbage as geometry.
        envelope_size = 0
    header_size = 8 + envelope_size
    wkb_data    = raw[header_size:]
    has_z, has_m, wkb_type = _wkb_zm_flags(wkb_data)
    return {
        "magic_ok":       raw[:2] == b"GP",
        "version":        raw[2],
        "flags":          flags,
        "byte_order":     byte_order,
        "srs_id":         srs_id,
        "envelope_code":  envelope_code,
        "envelope_valid": envelope_valid,
        "is_empty":       bool(flags & 0x10),
        "extended":       bool(flags & 0x20),
        "header_size":    header_size,
        "has_z":          has_z,
        "has_m":          has_m,
        "wkb_type":       wkb_type,
        "wkb_data":       wkb_data,
    }


def _parse_wkt_structural(wkt, srs_id, pyproj_crs_class):
    """Parse a WKT1 or WKT2 CRS string and cross-check it against EPSG.

    This uses ``pyproj`` to ensure the internal math of the CRS matches the
    DGIWG-mandated EPSG codes.  It performs three structural checks:

    1. **CRS type consistency** — ``type_name`` of the parsed WKT CRS must
       match the ``type_name`` of the EPSG CRS loaded for *srs_id*
       (e.g., "Geographic 2D CRS", "Projected CRS").
    2. **Axis count** — axis count of the WKT CRS must equal that of the
       EPSG reference CRS (catches 2-D WKT being registered as a 3-D code).
    3. **AUTHORITY/ID binding** — the authority code embedded in the WKT
       must equal *srs_id* (catches copy-paste errors in the definition).

    Parameters
    ----------
    wkt : str
        WKT1 or WKT2 CRS definition string from ``gpkg_spatial_ref_sys``.
    srs_id : int
        EPSG code declared in ``gpkg_spatial_ref_sys.srs_id``.
    pyproj_crs_class
        The ``pyproj.CRS`` class passed in by the caller.  Accepting the
        class as a parameter keeps this function importable and testable
        without requiring pyproj to be installed at module level.

    Returns
    -------
    tuple[list, list, object]
        ``(issues, warnings, epsg_crs)`` where:

        * *issues*   – hard failures (should propagate to FAIL);
        * *warnings* – informational notes (propagate to PASS*);
        * *epsg_crs* – the ``pyproj.CRS`` object loaded from *srs_id*, or
          ``None`` when ``from_wkt()`` raised an exception before
          ``from_epsg()`` could be called.  The caller uses *epsg_crs*
          for the subsequent datum name cross-check; when it is ``None``
          the caller must call ``pyproj_crs_class.from_epsg(srs_id)``
          directly.
    """
    issues     = []
    warnings   = []
    epsg_crs   = None
    math_equiv = None   # True / False / None (None = check could not run)
    try:
        wkt_parsed_crs = pyproj_crs_class.from_wkt(wkt)
        epsg_crs       = pyproj_crs_class.from_epsg(srs_id)

        # Check 1: CRS type consistency
        wkt_type  = wkt_parsed_crs.type_name.lower()
        epsg_type = epsg_crs.type_name.lower()
        if wkt_type != epsg_type:
            issues.append(
                f"WKT CRS type '{wkt_type}' does not match EPSG:{srs_id} "
                f"expected type '{epsg_type}' — WKT may encode a different CRS"
            )
        else:
            warnings.append(f"WKT CRS type='{wkt_type}' matches EPSG:{srs_id} ✓")

        # Check 2: Axis count consistency
        wkt_axes  = wkt_parsed_crs.axis_info
        epsg_axes = epsg_crs.axis_info
        if len(wkt_axes) != len(epsg_axes):
            issues.append(
                f"WKT axis count ({len(wkt_axes)}) ≠ EPSG:{srs_id} "
                f"expected ({len(epsg_axes)}) — dimension mismatch"
            )

        # Check 3: AUTHORITY/ID code binding
        try:
            auth_list = wkt_parsed_crs.to_authority()
            if auth_list:
                auth_name, auth_code = auth_list
                if str(auth_code) != str(srs_id):
                    issues.append(
                        f"WKT AUTHORITY/ID code {auth_code} ≠ declared srs_id={srs_id}"
                    )
                else:
                    warnings.append(
                        f"WKT AUTHORITY/ID={auth_name}:{auth_code} matches srs_id ✓"
                    )
        except Exception:
            warnings.append("WKT carries no AUTHORITY/ID — cannot verify code binding")

        # ── Check 4 (v1.55): Mathematical / logical equivalence ───────────────
        # Compares actual CRS parameters (datum ellipsoid, prime meridian,
        # projection math) instead of names or string formatting.
        # "WGS 84", "WGS_1984", "World Geodetic System 1984" all pass here if
        # the semi-major axis and inverse flattening match EPSG:{srs_id}.
        try:
            if wkt_parsed_crs.equals(epsg_crs):
                math_equiv = True
                warnings.append(
                    f"WKT CRS is mathematically equivalent to EPSG:{srs_id} ✓ "
                    f"(name/format variations are acceptable)"
                )
            elif wkt_parsed_crs.equals(epsg_crs, ignore_axis_order=True):
                # Parameters match but axis order is wrong — already caught by
                # Check 1/axis-order rule; record equiv=True so datum name
                # variations are not double-penalised.
                math_equiv = True
                issues.append(
                    f"WKT CRS parameters match EPSG:{srs_id} but axis order "
                    f"differs — DGIWG Tables 15/16 require Latitude (NORTH) first"
                )
            else:
                math_equiv = False
                issues.append(
                    f"WKT CRS is NOT mathematically equivalent to EPSG:{srs_id} "
                    f"— datum, ellipsoid, or projection parameters mismatch"
                )
        except Exception as _eq_err:
            math_equiv = None
            warnings.append(
                f"CRS mathematical equivalence check could not be completed: {_eq_err}"
            )

    except Exception as _wkt_parse_err:
        issues.append(
            f"pyproj.CRS.from_wkt() failed — WKT may be malformed: "
            f"{_wkt_parse_err}"
        )

    return issues, warnings, epsg_crs, math_equiv


# ──────────────────────────────────────────────────────────────────────────────
# INDIVIDUAL REQUIREMENT CHECKS
# ──────────────────────────────────────────────────────────────────────────────

# v1.58 fix: dead duplicate of checks.check_req() removed.  It referenced
# _CHECK_DISPATCH, which is defined only in checks.py — calling this copy
# raised NameError (masked as a FAIL result).  The live implementation is
# dgiwg_validator.checks.check_req().


def collect_file_profile(conn: sqlite3.Connection, gpkg_path: str) -> dict[str, str]:
    c = conn.cursor()
    profile = {}
    profile["filename"] = os.path.basename(gpkg_path)
    profile["filesize"] = f"{os.path.getsize(gpkg_path) / 1_048_576:.1f} MB"
    profile["generated_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # Data types
    try:
        c.execute("SELECT DISTINCT data_type FROM gpkg_contents")
        profile["data_types"] = ", ".join(r[0] for r in c.fetchall()) or "—"
    except Exception:
        profile["data_types"] = "Unknown"

    # Table names
    try:
        c.execute("SELECT table_name FROM gpkg_contents")
        profile["table_names"] = ", ".join(r[0] for r in c.fetchall()) or "—"
    except Exception:
        profile["table_names"] = "Unknown"

    # CRS
    try:
        c.execute("SELECT srs_id, srs_name, organization FROM gpkg_tile_matrix_set tms JOIN gpkg_spatial_ref_sys srs ON tms.srs_id=srs.srs_id LIMIT 1")
        row = c.fetchone()
        if row:
            profile["crs"] = f"EPSG:{row[0]} — {row[1]}"
        else:
            profile["crs"] = "—"
    except Exception:
        profile["crs"] = "—"

    # Zoom levels
    try:
        c.execute("SELECT MIN(zoom_level), MAX(zoom_level), COUNT(*) FROM gpkg_tile_matrix")
        row = c.fetchone()
        if row and row[0] is not None:
            profile["zoom_levels"] = f"{row[0]}–{row[1]} ({row[2]} levels)"
        else:
            profile["zoom_levels"] = "—"
    except Exception:
        profile["zoom_levels"] = "—"

    # Tile count
    try:
        c.execute("SELECT table_name FROM gpkg_contents WHERE data_type LIKE '%gridded%' OR data_type='tiles' LIMIT 1")
        row = c.fetchone()
        if row:
            c.execute(f'SELECT COUNT(*) FROM {_quote_ident(row[0])}')
            profile["tile_count"] = str(c.fetchone()[0])
        else:
            profile["tile_count"] = "—"
    except Exception:
        profile["tile_count"] = "—"

    # Tile size
    try:
        c.execute("SELECT tile_width, tile_height FROM gpkg_tile_matrix LIMIT 1")
        row = c.fetchone()
        profile["tile_size"] = f"{row[0]}×{row[1]}" if row else "—"
    except Exception:
        profile["tile_size"] = "—"

    # Zoom factor
    try:
        c.execute("SELECT zoom_level, pixel_x_size FROM gpkg_tile_matrix ORDER BY zoom_level LIMIT 2")
        rows = c.fetchall()
        if len(rows) == 2 and rows[1][1]:
            factor = rows[0][1] / rows[1][1]
            profile["zoom_factor"] = f"{factor:.2f}"
        else:
            profile["zoom_factor"] = "—"
    except Exception:
        profile["zoom_factor"] = "—"

    # Extensions
    try:
        c.execute("SELECT DISTINCT extension_name FROM gpkg_extensions")
        profile["extensions"] = ", ".join(r[0] for r in c.fetchall()) or "None"
    except Exception:
        profile["extensions"] = "—"

    # Metadata URI
    try:
        c.execute("SELECT md_standard_uri FROM gpkg_metadata LIMIT 1")
        row = c.fetchone()
        profile["metadata_uri"] = row[0] if row else "—"
    except Exception:
        profile["metadata_uri"] = "—"

    # Gridded field info
    try:
        c.execute("SELECT field_name, quantity_definition, grid_cell_encoding FROM gpkg_2d_gridded_coverage_ancillary LIMIT 1")
        row = c.fetchone()
        if row:
            profile["gridded_field"] = row[0] or "—"
            profile["quantity_definition"] = row[1] or "—"
            profile["grid_cell_encoding"] = row[2] or "—"
        else:
            profile["gridded_field"] = "—"
            profile["quantity_definition"] = "—"
            profile["grid_cell_encoding"] = "—"
    except Exception:
        profile["gridded_field"] = "—"
        profile["quantity_definition"] = "—"
        profile["grid_cell_encoding"] = "—"

    return profile


# ──────────────────────────────────────────────────────────────────────────────
# FORENSIC SOURCE SOFTWARE DETECTION
# Identifies the likely authoring tool (QGIS/GDAL, ArcGIS, or UNKNOWN) by
# inspecting structural fingerprints in the GeoPackage schema.
# Returns a dict:
#   {
#     "software":  "QGIS/GDAL" | "ArcGIS" | "UNKNOWN",
#     "confidence": "High" | "Medium" | "Low",
#     "signals":   [list of detected evidence strings],
#     "hints":     {req_num: hint_string, ...}   # audit hints per requirement
#   }
# ──────────────────────────────────────────────────────────────────────────────

def coverage_gaps(
    results: dict,
) -> list[tuple[int, str]]:
    """Return the PASS* rows whose reason means the tool could not fully check.

    (v1.61) A PASS* row carries a `reason` code (see constants.PASSSTAR_*).
    Some reasons (SAMPLED, EVIDENCE_MISSING) mean the automated check did not
    have complete evidence — these are genuine coverage gaps and should block
    a clean "CONFORMANT" verdict. Others (ADVISORY) mean the check completed
    fully and is just leaving an informational note — those do NOT block.

    Returns a sorted list of (req_num, reason) tuples for the blocking rows.
    An empty list means every PASS* in `results` (if any) was advisory-only,
    i.e. the automated check achieved full coverage everywhere it passed.
    """
    out = []
    for k, v in results.items():
        if not isinstance(k, int):
            continue
        if v.get("status") != "PASS*":
            continue
        reason = v.get("reason") or PASSSTAR_DEFAULT_REASON
        if reason in PASSSTAR_BLOCKING_REASONS:
            out.append((k, reason))
    return sorted(out)


def advisory_reqs(results: dict) -> list[int]:
    """Return the requirement numbers whose PASS* is advisory-only (v1.61).

    These are PASS* rows where the automated check is complete (no coverage
    gap) but is leaving an informational note or asking for a quick manual
    confirmation of something the tool cannot judge automatically. They do
    not affect the CONFORMANT verdict.
    """
    return sorted(
        k for k, v in results.items()
        if isinstance(k, int) and v.get("status") == "PASS*"
        and (v.get("reason") or PASSSTAR_DEFAULT_REASON) not in PASSSTAR_BLOCKING_REASONS
    )


def local_gaps(results: dict) -> list[tuple[int, str]]:
    """(v1.66) Blocking PASS* rows this tool itself could close (SAMPLED,
    EVIDENCE_MISSING): a full scan, an optional library, or missing data."""
    return [(n, r) for n, r in coverage_gaps(results) if r in PASSSTAR_LOCAL_REASONS]


def external_gaps(results: dict) -> list[tuple[int, str]]:
    """(v1.66) Blocking PASS* rows whose native subset passed but which are
    formally closed only by an external ATS result supplied with --evidence."""
    return [(n, r) for n, r in coverage_gaps(results) if r in PASSSTAR_EXTERNAL_REASONS]


def attested_evidence_reqs(results: dict) -> list[int]:
    """(v1.70, audit B-2) Requirement numbers closed by evidence whose artifact
    content could not be machine-checked (reviewer attestation only)."""
    return sorted(
        k for k, v in results.items()
        if isinstance(k, int) and isinstance(v.get("evidence"), dict)
        and v["evidence"].get("applied")
        and v["evidence"].get("verification") != "machine-checked"
    )


def evidence_reqs(results: dict) -> list[int]:
    """(v1.66) Requirement numbers whose final status came from --evidence."""
    return sorted(
        k for k, v in results.items()
        if isinstance(k, int) and isinstance(v.get("evidence"), dict)
        and v["evidence"].get("applied")
    )


VERDICT_ERROR        = "VALIDATION ERROR"
VERDICT_NONCONFORM   = "NON-CONFORMANT (automated checks)"
VERDICT_REDUCED      = "PRE-VALIDATION PASSED — REDUCED COVERAGE"
VERDICT_EXTERNAL     = "AUTOMATED CHECKS PASSED — EXTERNAL EVIDENCE REQUIRED"
VERDICT_CONFORM_EVID = "CONFORMANT (automated checks + machine-checked external evidence)"
# (v1.70, audit B-2) at least one row was closed by a reviewer attestation whose
# artifact the tool could not read (DGIWG DMF), so the strongest wording is not used.
VERDICT_CONFORM_ATTEST = "CONFORMANT — EXTERNAL EVIDENCE ATTESTED (not machine-checked)"
VERDICT_CONFORM_AUTO = "CONFORMANT (automated scope)"


def score_results(
    results: dict[int, dict[str, object]],
) -> tuple[dict[str, int], int, str, str]:
    """Score a results dict into (counts, total, verdict, verdict_colour).

    (v1.66) Verdict ladder.  Statuses: PASS, FAIL, ERROR, PASS* (with a reason
    code), N/A (requirement does not apply to the data in this file) and
    SKIPPED (applicable but not checked — reserved; no v1.66 check emits it).

      VALIDATION ERROR      — a check raised an exception.
      NON-CONFORMANT        — at least one requirement FAILed.
      PRE-VALIDATION PASSED — REDUCED COVERAGE
                            — no FAIL/ERROR, but a LOCAL coverage gap remains
                              (PASS* SAMPLED / EVIDENCE_MISSING) or an
                              applicable requirement was SKIPPED.  This tool
                              can close these itself (full scan, optional
                              library, missing data).
      AUTOMATED CHECKS PASSED — EXTERNAL EVIDENCE REQUIRED
                            — every automated check is complete and clean;
                              the only open items are requirements whose
                              formal closure needs an external ATS result
                              (PASS* EXTERNAL_EVIDENCE: Req 1, 2, 18, 33).
      CONFORMANT — EXTERNAL EVIDENCE ATTESTED (not machine-checked)
                            — (v1.70) nothing open, but at least one row was
                              closed by evidence whose artifact could not be
                              machine-checked (reviewer attestation only).
      CONFORMANT (automated checks + machine-checked external evidence)
                            — nothing open; every row closed by --evidence
                              rests on a TEAM Engine TestNG/EARL artifact with
                              zero failures.
      CONFORMANT (automated scope)
                            — nothing open and no evidence was needed.

    N/A never affects the verdict.  v1.65 counted not-applicable
    requirements as SKIPPED, which made the top tier unreachable for every
    file (Req 1/2/6 were always SKIPPED as well); both causes are removed.
    """
    counts = {"PASS": 0, "FAIL": 0, "ERROR": 0, "PASS*": 0, "SKIPPED": 0, "N/A": 0, "WARNING": 0}
    # v1.59 fix: select requirement rows by key TYPE (requirement keys are ints).
    for k, v in results.items():
        if not isinstance(k, int):
            continue
        counts[v["status"]] = counts.get(v["status"], 0) + 1
    total = sum(counts.values())

    if counts["ERROR"]:
        return counts, total, VERDICT_ERROR, "#8e0000"
    if counts["FAIL"]:
        return counts, total, VERDICT_NONCONFORM, "#e74c3c"
    if local_gaps(results) or counts["SKIPPED"]:
        return counts, total, VERDICT_REDUCED, "#f39c12"
    if external_gaps(results):
        return counts, total, VERDICT_EXTERNAL, "#2980b9"
    if attested_evidence_reqs(results):
        return counts, total, VERDICT_CONFORM_ATTEST, "#7d8b2e"
    if evidence_reqs(results):
        return counts, total, VERDICT_CONFORM_EVID, "#27ae60"
    return counts, total, VERDICT_CONFORM_AUTO, "#27ae60"


# ──────────────────────────────────────────────────────────────────────────────
# HTML REPORT
# ──────────────────────────────────────────────────────────────────────────────

def apply_launcher_options(full_scan: bool, offline: bool,
                           evidence_path: str | None) -> str | None:
    """(v1.67) Apply the options chosen in the launcher window to the runtime
    config — the GUI equivalent of --full-scan, --offline and --evidence.

    Returns None on success, or an error message (nothing is changed for the
    evidence manifest when it cannot be loaded).
    """
    from . import config as _cfg
    from .evidence import load_manifest, EvidenceError
    if evidence_path:
        try:
            entries = load_manifest(evidence_path)
        except EvidenceError as exc:
            return str(exc)
        _cfg.EVIDENCE = entries
        _cfg.EVIDENCE_PATH = os.path.abspath(evidence_path)
    _cfg.FULL_SCAN = bool(full_scan)
    if full_scan:
        _cfg.SAMPLE_SIZE = None          # --full-scan and --sample-size are exclusive
    _cfg.OFFLINE = bool(offline) or _cfg.OFFLINE
    return None


def pick_files_dialog() -> list[str]:
    """
    Show a small tkinter launcher window with two buttons:
      • Select Files   — standard multi-file picker (Ctrl/Shift+click)
      • Select Folder  — folder picker that finds all .gpkg files inside

    Returns a sorted list of .gpkg paths, or [] if the user cancels.
    """
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox
    except ImportError:
        # v1.60 fix: this hint named "DGIWG_Report_Generator.py", a file that
        # does not exist in the distribution — the same stale-filename problem
        # v1.59 fixed in the --help epilog.  Show the real entry points.
        print("  ⚠  tkinter is not available on this system.")
        print("     Install it or pass a file/folder path as a command-line argument:")
        print("     python -m dgiwg_validator your_file.gpkg")
        print("     python -m dgiwg_validator \"C:\\data\\gpkg_folder\"")
        print("     python DGIWG_Validator_v1_69.py your_file.gpkg")
        return []

    selected_paths = []   # filled by the button callbacks
    from . import config as _cfg

    root = tk.Tk()
    root.title("DGIWG Report Generator")
    root.resizable(False, False)
    root.attributes("-topmost", True)

    # ── Header ────────────────────────────────────────────────────────────────────────────
    header = tk.Frame(root, bg="#2c3e50", pady=14, padx=20)
    header.pack(fill="x")
    tk.Label(header, text="🛡  DGIWG GeoPackage Compliance Report Generator",
             bg="#2c3e50", fg="white",
             font=("Arial", 13, "bold")).pack(anchor="w")
    tk.Label(header, text="STD-DP-19-005 v1.1.1  —  Select files or a folder to validate",
             bg="#2c3e50", fg="#aab7c4",
             font=("Arial", 9)).pack(anchor="w", pady=(2, 0))

    # ── Body ──────────────────────────────────────────────────────────────────────────────
    body = tk.Frame(root, bg="#f0f2f5", padx=24, pady=20)
    body.pack(fill="both", expand=True)

    tk.Label(body, text="How do you want to select your GeoPackage(s)?",
             bg="#f0f2f5", font=("Arial", 10)).pack(anchor="w", pady=(0, 12))

    btn_frame = tk.Frame(body, bg="#f0f2f5")
    btn_frame.pack(fill="x")

    def choose_files():
        paths = filedialog.askopenfilenames(
            parent=root,
            title="Select one or more GeoPackage files",
            filetypes=[("GeoPackage files", "*.gpkg"), ("All files", "*.*")],
        )
        if paths and _commit_options():
            selected_paths.extend(paths)
            root.quit()

    def choose_folder():
        folder = filedialog.askdirectory(
            parent=root,
            title="Select folder containing GeoPackage files",
            mustexist=True,
        )
        if folder:
            # v1.50 fix: exclude double-extension .gpkg.gpkg files (Bug #1)
            found = sorted(
                p for p in Path(folder).glob("*.gpkg")
                if not p.name.endswith(".gpkg.gpkg")
            )
            if not found:
                messagebox.showwarning(
                    "No GeoPackages found",
                    f"No .gpkg files were found in:\n{folder}",
                    parent=root,
                )
                return
            if not _commit_options():
                return
            selected_paths.extend(str(p) for p in found)
            root.quit()

    # File button
    f_btn = tk.Button(
        btn_frame,
        text="📄  Select Files",
        command=choose_files,
        bg="#3498db", fg="white", activebackground="#2980b9", activeforeground="white",
        font=("Arial", 10, "bold"), relief="flat",
        padx=18, pady=10, cursor="hand2",
    )
    f_btn.pack(side="left", padx=(0, 12))

    tk.Label(btn_frame,
             text="Pick individual files.\nCtrl+click or Shift+click\nfor multiple.",
             bg="#f0f2f5", fg="#555", font=("Arial", 8),
             justify="left").pack(side="left", padx=(0, 30))

    # Folder button
    d_btn = tk.Button(
        btn_frame,
        text="📁  Select Folder",
        command=choose_folder,
        bg="#27ae60", fg="white", activebackground="#219a52", activeforeground="white",
        font=("Arial", 10, "bold"), relief="flat",
        padx=18, pady=10, cursor="hand2",
    )
    d_btn.pack(side="left", padx=(0, 12))

    tk.Label(btn_frame,
             text="Pick a folder and ALL\n.gpkg files inside will\nbe validated at once.",
             bg="#f0f2f5", fg="#555", font=("Arial", 8),
             justify="left").pack(side="left")

    # ── v1.67: validation options (GUI equivalent of CLI flags) ──────────────
    opt = tk.LabelFrame(body, text=" Options ", bg="#f0f2f5", fg="#2c3e50",
                        font=("Arial", 9, "bold"), padx=12, pady=8)
    opt.pack(fill="x", pady=(18, 0))
    v_full = tk.BooleanVar(value=bool(_cfg.FULL_SCAN))
    v_off = tk.BooleanVar(value=bool(_cfg.OFFLINE))
    v_ev = tk.StringVar(value=_cfg.EVIDENCE_PATH or "")
    tk.Checkbutton(opt, variable=v_full, bg="#f0f2f5", font=("Arial", 9),
                   text="Full scan — check EVERY geometry for Req 24 "
                        "(no 25-row sample; slower on large feature tables)"
                   ).pack(anchor="w")
    tk.Checkbutton(opt, variable=v_off, bg="#f0f2f5", font=("Arial", 9),
                   text="Offline — no internet checks (air-gapped networks)"
                   ).pack(anchor="w")
    ev_row = tk.Frame(opt, bg="#f0f2f5")
    ev_row.pack(fill="x", pady=(6, 0))
    tk.Label(ev_row, text="Evidence file (optional):", bg="#f0f2f5",
             font=("Arial", 9)).pack(side="left")
    tk.Entry(ev_row, textvariable=v_ev, width=42,
             font=("Arial", 8)).pack(side="left", padx=6)

    def _browse_evidence():
        path = filedialog.askopenfilename(
            parent=root, title="Select evidence manifest (evidence.json)",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")])
        if path:
            v_ev.set(path)

    tk.Button(ev_row, text="Browse…", command=_browse_evidence,
              font=("Arial", 8), relief="groove", cursor="hand2").pack(side="left")
    tk.Button(ev_row, text="Clear", command=lambda: v_ev.set(""),
              font=("Arial", 8), relief="groove", cursor="hand2").pack(side="left", padx=(4, 0))

    def _commit_options() -> bool:
        err = apply_launcher_options(v_full.get(), v_off.get(), v_ev.get().strip() or None)
        if err:
            messagebox.showerror("Evidence file not usable", err, parent=root)
            return False
        chosen = [n for n, on in (("Full scan", v_full.get()), ("Offline", v_off.get()),
                                  ("Evidence", bool(v_ev.get().strip()))) if on]
        print("  Options: " + (", ".join(chosen) if chosen else "defaults"))
        return True

    # ── Cancel / footer ────────────────────────────────────────────────────────────────────────
    footer = tk.Frame(root, bg="#e8ecef", pady=8, padx=24)
    footer.pack(fill="x")
    tk.Button(
        footer, text="Cancel", command=root.destroy,
        bg="#e8ecef", fg="#666", relief="flat",
        font=("Arial", 9), cursor="hand2",
    ).pack(side="right")

    root.update_idletasks()
    root.mainloop()
    try:
        root.destroy()
    except Exception:
        pass

    return sorted(set(selected_paths))
