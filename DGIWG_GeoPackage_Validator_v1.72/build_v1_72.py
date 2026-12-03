# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026 Eui Soo SON
"""Build, test, package, and optionally smoke-test DGIWG Validator v1.72.

v1.72: the first Windows build of v1.71 failed at the ``--version`` smoke test
with "[PYI-…:ERROR] Failed to extract pyproj\\list.cp311-win_amd64.pyd: failed
to open archive file!" although the same EXE ran cleanly a minute later.  The
one-file EXE had just been written into a OneDrive-synced folder and was still
locked by OneDrive / antivirus scanning.  The smoke tests now wait until the
EXE is stable and readable, and retry (up to 5 attempts) only on that specific
transient extraction error; every attempt is logged.

This script intentionally uses only the Python standard library.  Run it from
an Anaconda Prompt after activating a dedicated environment; it refuses to run
in the Conda ``base`` environment so the test results are reproducible.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from datetime import datetime, timezone


sys.path.insert(0, str(Path(__file__).resolve().parent))
from dgiwg_validator import __version__ as VERSION  # single source of truth
ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
LOG_ROOT = ROOT / "build_logs"
STAMP = datetime.now().strftime("%Y%m%d_%H%M%S")
LOG_DIR = LOG_ROOT / STAMP
SUMMARY_PATH = LOG_DIR / "build_summary.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _run(label: str, command: list[str], *, allow_failure: bool = False) -> dict:
    log_path = LOG_DIR / f"{label}.log"
    print(f"[build] {label}: {' '.join(command)}")
    completed = subprocess.run(
        command,
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
    )
    log_path.write_text(completed.stdout, encoding="utf-8")
    print(f"[build] {label} exit={completed.returncode}; log={log_path}")
    if completed.returncode != 0 and not allow_failure:
        raise RuntimeError(f"{label} failed with exit code {completed.returncode}. See {log_path}")
    return {
        "label": label,
        "command": command,
        "returncode": completed.returncode,
        "log": str(log_path),
    }


_TRANSIENT_EXE_MARKERS = ("failed to open archive file", "failed to extract")


def _wait_until_stable(path: Path, timeout_s: float = 60.0) -> float:
    """(v1.72) Wait until a freshly written file has a stable size and can be
    opened and read to the end (OneDrive / antivirus release their lock).
    Returns the seconds waited."""
    start = time.monotonic()
    last_size = -1
    stable_hits = 0
    while time.monotonic() - start < timeout_s:
        try:
            size = path.stat().st_size
            with path.open("rb") as handle:
                handle.seek(max(0, size - 4096))
                handle.read()
            if size == last_size:
                stable_hits += 1
                if stable_hits >= 2:
                    break
            else:
                stable_hits = 0
            last_size = size
        except OSError:
            stable_hits = 0
        time.sleep(1.0)
    return round(time.monotonic() - start, 1)


def _run_exe_smoke(label: str, command: list[str], attempts: int = 5) -> dict:
    """(v1.72) Run an EXE smoke test, retrying only on the PyInstaller one-file
    extraction error caused by a transient lock on a freshly written EXE."""
    log_path = LOG_DIR / f"{label}.log"
    waited = _wait_until_stable(Path(command[0]))
    lines = [f"[build] waited {waited}s for the executable to become stable"]
    completed = None
    for attempt in range(1, attempts + 1):
        print(f"[build] {label} (attempt {attempt}/{attempts}): {' '.join(command)}")
        completed = subprocess.run(
            command, cwd=ROOT, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
        )
        lines.append(f"--- attempt {attempt}: exit {completed.returncode}")
        lines.append(completed.stdout)
        transient = any(m in (completed.stdout or "").lower() for m in _TRANSIENT_EXE_MARKERS)
        if completed.returncode == 0 or not transient:
            break
        delay = 3 * attempt
        lines.append(f"[build] transient extraction error; retrying in {delay}s")
        time.sleep(delay)
    log_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"[build] {label} exit={completed.returncode} after {attempt} attempt(s); log={log_path}")
    if completed.returncode != 0:
        raise RuntimeError(f"{label} failed with exit code {completed.returncode} after "
                           f"{attempt} attempt(s). See {log_path}")
    return {"label": label, "command": command, "returncode": completed.returncode,
            "attempts": attempt, "waited_s": waited, "log": str(log_path)}


def _require_dedicated_conda_environment() -> None:
    env_name = os.environ.get("CONDA_DEFAULT_ENV", "").strip()
    if not env_name:
        raise RuntimeError(
            "CONDA_DEFAULT_ENV is not set. Open Anaconda Prompt, activate a dedicated "
            "environment, and run this script again."
        )
    if env_name.lower() == "base":
        raise RuntimeError(
            "The base Conda environment is not allowed. Create and activate a dedicated "
            "environment, for example: conda create -n dgiwg python=3.11 -y"
        )
    if sys.version_info[:2] != (3, 11):
        raise RuntimeError(
            f"Python 3.11 is required for the v1.72 verification profile; found {sys.version.split()[0]}."
        )


def main() -> int:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []
    summary = {
        "version": VERSION,
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "project_root": str(ROOT),
        "python": sys.executable,
        "python_version": sys.version,
        "conda_environment": os.environ.get("CONDA_DEFAULT_ENV", ""),
        "logs": str(LOG_DIR),
        "steps": results,
        "artifacts": {},
    }
    try:
        _require_dedicated_conda_environment()
        print(f"[build] dedicated environment: {summary['conda_environment']}")
        results.append(_run("compileall", [sys.executable, "-m", "compileall", "-q", "."]))
        results.append(_run("local_tests", [sys.executable, "run_local_tests.py"]))

        if importlib.util.find_spec("PyInstaller") is not None:
            pyinstaller_work = ROOT / "build" / f"pyinstaller_{STAMP}"
            results.append(_run(
                "pyinstaller",
                [
                    sys.executable,
                    "-m",
                    "PyInstaller",
                    "--clean",
                    "--noconfirm",
                    "--workpath",
                    str(pyinstaller_work),
                    "DGIWG_Validator.spec",
                ],
            ))
            exe_path = DIST / f"DGIWG_Validator_v{VERSION.replace('.', '_')}.exe"
            if not exe_path.is_file():
                raise RuntimeError(f"PyInstaller completed but the executable is missing: {exe_path}")
            results.append(_run_exe_smoke("exe_version", [str(exe_path), "--version"]))
            results.append(_run_exe_smoke("exe_help", [str(exe_path), "--help"]))
            summary["artifacts"]["executable"] = {
                "path": str(exe_path),
                "sha256": _sha256(exe_path),
                "bytes": exe_path.stat().st_size,
            }
        else:
            summary["pyinstaller"] = "not installed; executable smoke test not run"
            print("[build] PyInstaller is not installed; a source-only ZIP will be created.")

        # Package last so a successfully built and smoke-tested executable is
        # included in the same release archive.  If PyInstaller is unavailable,
        # package_release.py still creates an explicit source-only archive.
        results.append(_run("package_release", [sys.executable, "package_release.py"]))
        zip_path = DIST / f"DGIWG_GeoPackage_Validator_v{VERSION}.zip"
        if zip_path.is_file():
            summary["artifacts"]["release_zip"] = {
                "path": str(zip_path),
                "sha256": _sha256(zip_path),
                "bytes": zip_path.stat().st_size,
            }
        else:
            raise RuntimeError(f"Expected release archive was not created: {zip_path}")

        summary["status"] = "PASS"
        return_code = 0
    except Exception as exc:
        summary["status"] = "FAIL"
        summary["error"] = str(exc)
        print(f"[build] ERROR: {exc}")
        return_code = 1
    finally:
        summary["finished_utc"] = datetime.now(timezone.utc).isoformat()
        SUMMARY_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(f"[build] summary={SUMMARY_PATH}")
    return return_code


if __name__ == "__main__":
    raise SystemExit(main())
