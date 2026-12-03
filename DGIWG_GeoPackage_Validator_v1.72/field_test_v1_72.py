# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026 Eui Soo SON
"""Field-test harness for the DGIWG GeoPackage Validator v1.72.   (field_test v0.4)

Purpose
-------
The self-test (run_local_tests.py) uses small synthetic files.  This harness runs the
validator over YOUR real GeoPackages and writes a detailed, step-by-step log plus a CSV so
the items in RELEASE_NOTES_v1.72.md section "What still needs testing" can be verified on
real data, on your machine, with your Python / EXE / GDAL.

For every .gpkg found it records:
  * file size and SHA-256 (so a run can be matched to the exact file version)
  * validator exit code, wall-clock seconds, peak memory (if psutil is installed)
  * verdict, status counts, and the status of every Req 1-37 (from the JSON report)
  * with --exe : the same run with the frozen EXE, and every status that differs
  * with GDAL  : whether GDAL/OGR can open the file and how many layers it sees, compared
                 with gpkg_contents (a validator PASS on a file GDAL cannot open is flagged)
  * anomalies  : ERROR rows, crashes, timeouts, PASS-class verdict with GDAL failure,
                 FAIL with GDAL success (possible false positive - review manually)

It only READS the GeoPackages.  Reports are written to --out.

How to run (Anaconda Prompt, dedicated environment - never "base"):

    conda activate dgiwg
    cd /d <folder that contains dgiwg_validator and this script>
    python field_test_v1_72.py --data "C:\\Data\\RealGpkgs"
    python field_test_v1_72.py --data "C:\\Data\\RealGpkgs" --exe "C:\\...\\dist\\DGIWG_Validator_v1_72.exe"
    python field_test_v1_72.py --data "C:\\Data\\RealGpkgs" --full-scan --timeout 7200

Send the log file and the CSV named at the end of the run back for analysis.
"""
import argparse
import csv
import datetime
import glob
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LOG_PATH = None


def log(msg=""):
    line = "[%s] %s" % (datetime.datetime.now().strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    if LOG_PATH:
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run_cmd(cmd, timeout):
    """Run a command; return (rc, seconds, peak_mb_or_None, stdout, stderr, timed_out)."""
    t0 = time.time()
    peak = None
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding="utf-8", errors="replace")
        ps = None
        try:
            import psutil
            ps = psutil.Process(proc.pid)
        except Exception:
            ps = None
        while True:
            try:
                out, err = proc.communicate(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                if ps is not None:
                    try:
                        rss = ps.memory_info().rss
                        for ch in ps.children(recursive=True):
                            rss += ch.memory_info().rss
                        peak = max(peak or 0, rss)
                    except Exception:
                        pass
                if time.time() - t0 > timeout:
                    proc.kill()
                    out, err = proc.communicate()
                    return proc.returncode, time.time() - t0, peak and peak / 1048576, out, err, True
        return proc.returncode, time.time() - t0, peak and peak / 1048576, out, err, False
    except OSError as exc:
        return -1, time.time() - t0, None, "", "cannot start: %s" % exc, False


def load_json_report(out_dir, stem):
    hits = sorted(glob.glob(os.path.join(out_dir, "%s_*DGIWG_Report*.json" % stem)),
                  key=os.path.getmtime)
    if not hits:
        return None
    with open(hits[-1], encoding="utf-8") as fh:
        return json.load(fh)


def gdal_view(path):
    """Return (opened: bool|None, layer_count|None, note). None = no GDAL binding available."""
    try:
        from osgeo import ogr  # type: ignore
        ds = ogr.Open(path)
        if ds is None:
            return False, None, "GDAL/OGR could not open the file"
        n = ds.GetLayerCount()
        return True, n, "GDAL/OGR %s layers" % n
    except ImportError:
        pass
    try:
        import pyogrio  # type: ignore
        layers = pyogrio.list_layers(path)
        return True, len(layers), "pyogrio sees %d layer(s)" % len(layers)
    except ImportError:
        return None, None, "no GDAL binding (osgeo / pyogrio) installed - GDAL cross-check skipped"
    except Exception as exc:
        return False, None, "pyogrio/GDAL could not open the file: %s" % str(exc)[:160]


def contents_view(path):
    try:
        cn = sqlite3.connect("file:%s?mode=ro" % path.replace("\\", "/"), uri=True)
        rows = cn.execute("SELECT data_type, COUNT(*) FROM gpkg_contents GROUP BY data_type").fetchall()
        cn.close()
        return {r[0]: r[1] for r in rows}
    except Exception as exc:
        return {"_error": str(exc)[:120]}


def statuses(rep):
    return {int(k): v["status"] for k, v in rep.get("requirements", {}).items()}


def validate(kind, base_cmd, gpkg, out_dir, timeout, extra):
    shutil.rmtree(out_dir, ignore_errors=True)
    os.makedirs(out_dir, exist_ok=True)
    cmd = base_cmd + ["--no-install", "--quiet", "--output-dir", out_dir] + extra + [gpkg]
    log("  %s: %s" % (kind, " ".join('"%s"' % c if " " in c else c for c in cmd)))
    rc, secs, peak, out, err, timed_out = run_cmd(cmd, timeout)
    rep = load_json_report(out_dir, os.path.splitext(os.path.basename(gpkg))[0])
    log("  %s: exit=%s secs=%.1f peak_mb=%s timed_out=%s report=%s" % (
        kind, rc, secs, "n/a" if peak is None else "%.0f" % peak, timed_out,
        "yes" if rep else "NO"))
    if err.strip():
        log("  %s stderr (last 600 chars): %s" % (kind, err.strip()[-600:].replace("\n", " | ")))
    return {"rc": rc, "secs": secs, "peak": peak, "out": out, "err": err,
            "timed_out": timed_out, "rep": rep}


def main():
    global LOG_PATH
    ap = argparse.ArgumentParser(description="Run the DGIWG validator over real GeoPackages and log everything")
    ap.add_argument("--data", required=True, help="folder with .gpkg files (searched recursively) or one .gpkg")
    ap.add_argument("--src", default=HERE, help="folder that contains the dgiwg_validator package")
    ap.add_argument("--exe", default=None, help="optional: DGIWG_Validator_v1_72.exe for a .py-vs-.exe comparison")
    ap.add_argument("--out", default=HERE, help="folder for the log and CSV")
    ap.add_argument("--timeout", type=int, default=3600, help="per-file timeout in seconds (default 3600)")
    ap.add_argument("--full-scan", action="store_true", help="pass --full-scan to the validator")
    ap.add_argument("--offline", action="store_true", help="pass --offline to the validator")
    ap.add_argument("--max-files", type=int, default=0, help="stop after N files (0 = all)")
    args = ap.parse_args()

    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    os.makedirs(args.out, exist_ok=True)
    LOG_PATH = os.path.join(args.out, "field_test_log_%s.txt" % stamp)
    csv_path = os.path.join(args.out, "field_test_results_%s.csv" % stamp)
    work = tempfile.mkdtemp(prefix="dgiwg_field_")

    log("=" * 70)
    log("DGIWG Validator field test v0.1 | python %s | platform %s" % (sys.version.split()[0], sys.platform))
    log("conda env: %s" % os.environ.get("CONDA_DEFAULT_ENV", "(none detected)"))
    if os.environ.get("CONDA_DEFAULT_ENV", "") == "base":
        log("STOP: this is the conda BASE environment. Create and activate a dedicated environment first:")
        log("  conda env create -f environment.yml && conda activate dgiwg")
        sys.exit(2)
    log("src=%s  exe=%s  full_scan=%s offline=%s timeout=%ss" % (
        args.src, args.exe, args.full_scan, args.offline, args.timeout))
    if not os.path.isdir(os.path.join(args.src, "dgiwg_validator")):
        log("ERROR: --src must contain the dgiwg_validator package")
        sys.exit(2)

    if os.path.isfile(args.data):
        files = [args.data]
    else:
        files = sorted(glob.glob(os.path.join(args.data, "**", "*.gpkg"), recursive=True))
    if args.max_files:
        files = files[: args.max_files]
    log("found %d GeoPackage file(s)" % len(files))
    if not files:
        sys.exit(2)

    extra = []
    if args.full_scan:
        extra.append("--full-scan")
    if args.offline:
        extra.append("--offline")
    py_cmd = [sys.executable, "-m", "dgiwg_validator"]

    rows = []
    anomalies = []
    cwd0 = os.getcwd()
    os.chdir(args.src)          # so "-m dgiwg_validator" resolves to the package under test
    try:
        for i, gp in enumerate(files, 1):
            log("-" * 70)
            log("FILE %d/%d: %s" % (i, len(files), gp))
            size_mb = os.path.getsize(gp) / 1048576
            digest = sha256(gp)
            log("  size=%.1f MB sha256=%s" % (size_mb, digest))
            contents = contents_view(gp)
            log("  gpkg_contents by data_type: %s" % contents)
            g_ok, g_layers, g_note = gdal_view(gp)
            log("  GDAL cross-check: %s" % g_note)

            res = validate("python", py_cmd, gp, os.path.join(work, "py_%d" % i), args.timeout, extra)
            rep = res["rep"]
            verdict = rep["verdict"] if rep else "NO REPORT"
            counts = rep["counts"] if rep else {}
            st = statuses(rep) if rep else {}
            log("  verdict: %s" % verdict)
            log("  counts : %s" % counts)
            if st:
                log("  per-Req: " + " ".join("%d=%s" % (k, st[k]) for k in sorted(st)))
                for k in sorted(st):
                    if st[k] in ("FAIL", "ERROR"):
                        log("    Req %d %s: %s" % (k, st[k], rep["requirements"][str(k)]["detail"][:300].replace("\n", " | ")))

            flags = []
            if res["timed_out"]:
                flags.append("TIMEOUT")
            if not rep:
                flags.append("NO_REPORT")
            if counts.get("ERROR"):
                flags.append("ERROR_ROWS=%d" % counts["ERROR"])
            nonconf = verdict.startswith("NON-CONFORMANT") or verdict == "VALIDATION ERROR"
            has_vector = bool(contents.get("features") or contents.get("attributes"))
            if g_ok is False and not has_vector:
                log("  note: file has no feature/attribute tables; a vector-only GDAL/pyogrio open "
                    "is expected to fail for raster-only content, so no FALSE_NEGATIVE flag is raised")
                g_ok = None
            if g_ok is False and not nonconf and rep:
                flags.append("FALSE_NEGATIVE?  validator verdict is not a failure but GDAL cannot open the file")
            if g_ok is True and verdict.startswith("NON-CONFORMANT"):
                flags.append("REVIEW_FAILS  GDAL opens it fine - check each FAIL for a false positive")
            if g_ok and g_layers is not None and contents.get("features") is not None:
                n_feat = contents.get("features", 0) + contents.get("attributes", 0)
                if g_layers < n_feat:
                    flags.append("LAYER_COUNT  GDAL sees %d layer(s), gpkg_contents lists %d features/attributes" % (g_layers, n_feat))

            exe_note = ""
            if args.exe:
                ex = validate("exe", [args.exe], gp, os.path.join(work, "exe_%d" % i), args.timeout, extra)
                if ex["rep"] and rep:
                    est = statuses(ex["rep"])
                    diff = {k: (st.get(k), est.get(k)) for k in sorted(set(st) | set(est)) if st.get(k) != est.get(k)}
                    if diff or ex["rep"]["verdict"] != verdict:
                        flags.append("PY_EXE_DIFF %s" % diff)
                        exe_note = "DIFF %s" % diff
                        log("  !! .py and .exe disagree: verdict py=%s exe=%s, statuses %s" % (
                            verdict, ex["rep"]["verdict"], diff))
                    else:
                        exe_note = "identical"
                        log("  .py and .exe agree on the verdict and all 37 statuses")
                else:
                    flags.append("EXE_NO_REPORT")
                    exe_note = "no report"

            for f in flags:
                log("  FLAG: %s" % f)
                anomalies.append("%s: %s" % (os.path.basename(gp), f))
            rows.append({
                "file": gp, "size_mb": "%.1f" % size_mb, "sha256": digest,
                "exit_code": res["rc"], "seconds": "%.1f" % res["secs"],
                "peak_mb": "" if res["peak"] is None else "%.0f" % res["peak"],
                "verdict": verdict,
                "pass": counts.get("PASS", 0), "fail": counts.get("FAIL", 0),
                "error": counts.get("ERROR", 0), "pass_star": counts.get("PASS*", 0),
                "na": counts.get("N/A", 0),
                "gdal_opens": "" if g_ok is None else g_ok,
                "py_vs_exe": exe_note, "flags": " | ".join(flags),
                **{"req%d" % k: st.get(k, "") for k in range(1, 38)},
            })
    finally:
        os.chdir(cwd0)

    fields = list(rows[0].keys())
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

    log("=" * 70)
    log("SUMMARY: %d file(s) processed, %d anomaly flag(s)" % (len(rows), len(anomalies)))
    by_verdict = {}
    for r in rows:
        by_verdict[r["verdict"]] = by_verdict.get(r["verdict"], 0) + 1
    for v, n in sorted(by_verdict.items(), key=lambda kv: -kv[1]):
        log("  %3d x %s" % (n, v))
    for a in anomalies:
        log("  ANOMALY %s" % a)
    slow = sorted(rows, key=lambda r: -float(r["seconds"]))[:3]
    log("slowest: " + "; ".join("%s %ss" % (os.path.basename(r["file"]), r["seconds"]) for r in slow))
    log("Work folder (safe to delete): %s" % work)
    log("Log file: %s" % LOG_PATH)
    log("CSV file: %s" % csv_path)
    log("Send these two files back for analysis.")


if __name__ == "__main__":
    main()
