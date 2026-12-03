<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- Copyright (c) 2026 Eui Soo SON -->

# DGIWG GeoPackage Validator v1.72 Release Notes

Release date: 11 November 2026
Status: **release candidate — production NO-GO pending a PASS build record and the P1 gates**
Standard: DGIWG STD-DP-19-005 v1.1.1 (Corrigendum, 24 March 2026)

## Decision

v1.72 contains the same validation logic as v1.70 and v1.71. The Windows run
of v1.71 (11 November 2026, Python 3.11.18, `dgiwg` environment) passed every
verification gate except one build step. v1.72 fixes that step only.

## v1.71 Windows results

| Gate | Result |
|---|---|
| `run_local_tests.py` | **186/186**, ALL TESTS PASSED (twice: standalone and inside the build) |
| `audit_findings_v1_69.py` | **0 of 6** reproduce |
| `audit_repro_v1_71.py --exe dist\DGIWG_Validator_v1_71.exe` | **0 of 11** reproduce; **M-7 NOT SEEN** (`.py` and `.exe` gave identical statuses and verdict) |
| `build_v1_71.py` | compileall, local tests and PyInstaller passed; **`exe_version` FAILED** with `[PYI-…:ERROR] Failed to extract pyproj\list.cp311-win_amd64.pyd: failed to open archive file!`. The same EXE ran cleanly in the parity test about a minute later, so the release ZIP with the EXE was not produced. |

Cause: the one-file EXE had just been written into the OneDrive-synced
project folder, and OneDrive / antivirus still held it when the smoke test
started. This is an environment race, not a validator defect.

## Changes

| Area | v1.72 behaviour |
|---|---|
| `build_v1_72.py` | Before each EXE smoke test it waits (up to 60 s) until the EXE has a stable size and can be read to the end. If the output contains the PyInstaller transient error ("failed to open archive file" / "failed to extract"), it retries up to 5 times with 3, 6, 9, 12 s back-off. Any other failure stops the build immediately. Every attempt is written to the step log; `build_summary.json` records `attempts` and `waited_s`. |
| `dgiwg_validator/` | Version stamp only (1.72). |

## Open items that do not block the release candidate

- PyInstaller still warns "Datas for pyproj not found" and "ffi.dll not
  found". The `.exe` matched the `.py` on the tile parity fixture, but the
  3D / compound-CRS path (which uses pyproj most) has not been compared.
  Add a gridded 3D fixture to the M-7 parity check in a later version.

## Required before the decision changes to GO

1. `python build_v1_72.py` ends with `build_summary.json` `"status": "PASS"`
   and a release ZIP that contains `DGIWG_Validator_v1_72.exe`.
2. `audit_repro_v1_72.py --src . --exe dist\DGIWG_Validator_v1_72.exe`:
   `0 of 11` and `M-7 (.py versus .exe): NOT SEEN`, with no `NOT RUN` line.
3. The P1 gates carried over from v1.69: official OGC GeoPackage 1.4 CITE,
   DGIWG DMF and OGC 17-066r2 ATS artifacts; a real-producer corpus;
   large-scale runs; hostile inputs against the final EXE.
4. Verify Tables 15–40 (Table 31, 36, 37) against the standard text.

## Commands

Run only in the Anaconda Prompt with the dedicated environment. Never install
into the base environment.

```bat
conda activate dgiwg
cd /d <your folder>\DGIWG_GeoPackage_Validator_v1.72
set PYTHONUTF8=1
python build_v1_72.py
python audit_repro_v1_72.py --src . --exe dist\DGIWG_Validator_v1_72.exe
```

`build_v1_72.py` already runs compileall and the full self-test; running
`run_local_tests.py` separately first is optional.

## License

SPDX-License-Identifier: GPL-2.0-or-later
Copyright (c) 2026 Eui Soo SON
