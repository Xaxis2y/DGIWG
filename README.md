<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- Copyright (c) 2026 Eui Soo SON -->

# DGIWG GeoPackage Validator v1.72

v1.72 is a production-hardening release candidate for DGIWG STD-DP-19-005
v1.1.1. It is an evidence-producing pre-validator, not a certification
authority. A clean local run is not a formal DGIWG or OGC conformity claim.

## Release decision

Current status: **NO-GO for unrestricted production release**.

v1.72 keeps the v1.70 validation logic unchanged. On Windows, v1.71 passed
186/186 source assertions, 0 of 6 v1.69 audit cases, 0 of 11 v1.67 audit
cases and `.py`/`.exe` parity (M-7 NOT SEEN). Its build record still said FAIL
because the `--version` smoke test hit a transient lock on the freshly written
EXE in the OneDrive folder. v1.72 makes `build_v1_72.py` wait for the EXE and
retry that specific error. A `build_summary.json` with `"status": "PASS"` is
still required for v1.72 before the release candidate is accepted. Production
release still requires:

1. official OGC GeoPackage 1.4, DGIWG DMF, and OGC 17-066r2 ATS artifacts;
2. real QGIS, GDAL, ArcGIS Pro, and DGIWG product corpora with no unexplained
   false positive or false negative;
3. large-file, hostile-input, and long-duration performance gates.

See `RELEASE_NOTES_v1.72.md` for the detailed decision and acceptance criteria.

## Dedicated environment only

Use Anaconda Prompt. Never install project packages into the Conda base
environment.

```bat
conda env create -f environment.yml
conda activate dgiwg
cd /d <your folder>\DGIWG_GeoPackage_Validator_v1.72
python run_local_tests.py
```

## Run the validator

```bat
conda activate dgiwg
python DGIWG_Validator_v1_72.py --offline --no-install C:\Data\example.gpkg
python -m dgiwg_validator --recursive --output-dir C:\QA C:\Data\GeoPackages
```

For a release decision, use `--full-scan`. `--sample-size` intentionally
returns reduced coverage and cannot support the top verdict.

```bat
python -m dgiwg_validator --offline --no-install --full-scan C:\Data\example.gpkg
```

## Result semantics

- `PASS`: the implemented automated scope completed successfully.
- `FAIL`: a tested mandatory rule was violated.
- `PASS* / SAMPLED`: only part of the data was inspected; blocks release.
- `PASS* / EVIDENCE_MISSING`: a local oracle is incomplete; blocks release.
- `PASS* / EXTERNAL_EVIDENCE`: an official external suite result is required.
- `PASS* / ADVISORY`: the automated scope completed; read the note.
- `N/A`: the requirement does not apply to this product.
- `ERROR`: an internal or processing failure; blocks release.

The process exits 1 for non-conformance and 2 for invalid invocation or an
internal validation error. Read the JSON report rather than treating an exit
code alone as a conformity statement.

## v1.72 changes (Windows build of v1.71)

- `build_v1_72.py`: before the EXE smoke tests it waits until the new EXE has
  a stable size and can be read, then retries up to 5 times only when the
  output is the PyInstaller "failed to open archive file / failed to extract"
  error. Every attempt is written to the step log, and `build_summary.json`
  records `attempts` and `waited_s`.
- No change to the validation logic in `dgiwg_validator/`.

## v1.71 changes (first Windows run of v1.70)

- `run_local_tests.py`: the packaging self-test uses a unique temp folder per
  run, does not copy `build`, `build_logs` or run logs, and a scratch folder
  that cannot be deleted is only a note, not a failure.
- `audit_repro_v1_71.py` (v0.13): a missing EXE or a case that cannot run is
  reported as `NOT RUN`, the summary says the result is incomplete, and the
  script exits 1.
- No change to the validation logic in `dgiwg_validator/`.

## v1.70 changes (v1.69 cold audit)

- Req 24: the R*Tree aggregate is compared with the `gpkg_contents` bbox
  widened to the float32 grid (SQLite stores R*Tree bounds as 32-bit floats,
  rounded outward). v1.69 used a fixed 1e-6 tolerance and failed practically
  every real vector file.
- Evidence: `OGC_GPKG_1_4` and `OGC_17_066R2` artifacts must be a TEAM Engine
  TestNG or EARL result and are machine-checked (zero failures, at least one
  pass). `DGIWG_DMF` artifacts cannot be machine-checked and are recorded as
  attested; a file closed with them reads
  `CONFORMANT — EXTERNAL EVIDENCE ATTESTED (not machine-checked)`.
- Req 3: `gpkg_crs_wkt_1_1` satisfies the F.10 `gpkg_crs_wkt` requirement for
  features and tiles (DGIWG Table 8: "replace F.10").
- Req 19: the GeoPackage metadata document must be an ISO 19139 or ISO
  19115-3 `MD_Metadata` record with an identifier and a citation title;
  record identifiers must be unique.
- Req 22: product metadata must be an ISO record whose declared scope
  (hierarchyLevel / metadataScope) equals `gpkg_metadata.md_scope`.
- Table names containing `"` are quoted correctly.
- The release ZIP never contains run logs.

## v1.69 production-hardening changes

- Exact DGIWG Table 36 metadata scope mappings.
- Exact prescribed CRS registered names and EPSG organization binding.
- Both `definition` and `definition_12_063` are inspected.
- EPSG:9518 compound CRS components are enforced for Req 15.
- Mandatory Table 37 violations are failures, not notes.
- Geometry sampling returns blocking `PASS*/SAMPLED`.
- Raster-only Req 25/26 no longer run against gridded coverages.
- Req 28 checks consecutive standardized multiple-zoom subsets.
- Req 29 is conditional on a single-scale product.
- Unknown CRS extent and TMS oracles block a clean verdict.
- Req 34 requires `field_name=Height`; Req 36 uses strict factor tolerance.
- Evidence schema 2 binds a fixed suite, reviewer, date, exact GeoPackage,
  retained result artifact, and both SHA-256 values.

## External evidence schema 2

Only these suite/requirement combinations are accepted:

- `OGC_GPKG_1_4`: Req 1 and Req 2;
- `DGIWG_DMF`: Req 18;
- `OGC_17_066R2`: Req 33.

Start from `evidence_example.json`. The artifact must exist locally when the
manifest is loaded, and its SHA-256 must match. For the two OGC suites the
artifact must be the TEAM Engine `testng-results.xml` or `earl-results.rdf`
(v1.70); a PASS entry is rejected if that file records a failed test.
Machine-checking proves the artifact is a well-formed suite result with zero
failures; it is not a digital signature. Evidence never overrides a native
`FAIL` or `ERROR`.

```bat
certutil -hashfile C:\Data\example.gpkg SHA256
certutil -hashfile C:\QA\earl-results.rdf SHA256
python -m dgiwg_validator --evidence C:\QA\evidence.json C:\Data\example.gpkg
```

## Build and verification

```bat
conda activate dgiwg
python build_v1_72.py
python audit_repro_v1_72.py --src . --exe dist\DGIWG_Validator_v1_72.exe
python field_test_v1_72.py --data C:\Data\RealGpkgs --exe dist\DGIWG_Validator_v1_72.exe
```

`build_v1_72.py` refuses the base environment and requires Python 3.11. It
runs compilation, the source suite, PyInstaller in a lock-resistant unique
work folder, EXE smoke tests, and final release packaging. The ZIP includes
the smoke-tested EXE when PyInstaller is available. Logs are written below
`build_logs`.

## Main files

- `DGIWG_Validator_v1_72.py`: versioned launcher.
- `dgiwg_validator/`: validator implementation.
- `run_local_tests.py`: 186-assertion synthetic and regression suite.
- `audit_repro_v1_72.py`: v1.67 audit regression harness (11 cases + optional .py/.exe parity).
- `field_test_v1_72.py`: real-corpus and source-versus-EXE harness.
- `build_v1_72.py`: controlled release build.
- `package_release.py`: deterministic release ZIP packager; includes the
  current smoke-tested EXE when present and otherwise reports source-only mode.
- `evidence_example.json`: integrity-bound external evidence template.
- `DGIWG_GeoPackage_Validator_User_Manual_v1.72.docx`: operating manual and
  requirement coverage matrix.
- `RELEASE_NOTES_v1.72.md`: audit disposition and remaining release gates.

## License

SPDX-License-Identifier: GPL-2.0-or-later  
Copyright (c) 2026 Eui Soo SON
