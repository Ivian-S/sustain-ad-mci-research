#!/usr/bin/env python3
# E0.1 focused audit for the authorized SuStaIn AD/MCI workstation.
# Local-only file: contains research-lab absolute paths; do not git add.
# Reads old audit artifacts, clinical workbook schema, code, CIFS mount status.
# Does not modify ADNI source data, scan entire SMB trees, or fit models.
from __future__ import annotations

import ast
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from datetime import datetime, timezone

ROOT = Path('/icislab/volume2/changxukang/projects/SuStaIn')
ADNI = Path('/home/icis_cxk/adni_remote/GeXinting/ADNI')
XLSX = Path('/icislab/volume2/changxukang/projects/SuStaIn/data/all.xlsx')
AUDITS = ROOT / "results" / "data_audit"
OUT = AUDITS / "e0_1"
EXPECTED = [
    "01_overview.json", "02_processed_data.json",
    "03_recon_all_new.json", "04_data.json",
    "07_schema_v2.json", "08_cohort_v2.json",
    "09_matched_feasibility_v3.json",
]
ESSENTIAL = {"RID_reg", "MMSCORE_MMSE", "TOTAL13_ADAS",
             "CDRSB_CDR", "DIAGNOSIS_DXSUM",
             "Subject ID_T1", "Image ID_T1"}
SCRIPT_PAT = re.compile(
    r"os\.walk|scandir|rglob|deadline|timeout|scan_complete|"
    r"PTID|VISCODE|Image ID|DXSUM|EXAMDATE|EXAMDT|ACQDATE|"
    r"date_diff|days|tolerance|diagnosis|match|stats", re.I
)

def cmd(*args, timeout=12):
    try:
        p = subprocess.run(args, cwd=ROOT, capture_output=True,
                           text=True, timeout=timeout, check=False)
        return (p.returncode, p.stdout.strip())
    except (OSError, subprocess.TimeoutExpired):
        return (-1, "")

def hash_file(p):
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(2 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def file_check(p, json_parse=False):
    result = {"exists": p.is_file()}
    if not result["exists"]:
        return result
    st = p.stat()
    result.update({"bytes": st.st_size,
                   "sha256": hash_file(p),
                   "mtime_utc": datetime.fromtimestamp(
                       st.st_mtime, timezone.utc).isoformat()})
    if json_parse:
        if st.st_size > 40 * 1024 * 1024:
            result["json"] = "not_parsed_over_40MB"
        else:
            try:
                with p.open(encoding="utf-8") as f:
                    j = json.load(f)
                result["json"] = "valid"
                result["root_type"] = type(j).__name__
                if isinstance(j, dict):
                    result["top_keys"] = list(j.keys())[:80]
                elif isinstance(j, list):
                    result["list_length"] = len(j)
            except (ValueError, UnicodeError, OSError) as e:
                result["json"] = "invalid_" + type(e).__name__
    return result

def clinical_check():
    result = file_check(XLSX)
    if not result["exists"]:
        return result
    try:
        from openpyxl import load_workbook
    except ImportError:
        result["workbook"] = "openpyxl_not_installed"
        return result
    try:
        w = load_workbook(XLSX, read_only=True, data_only=True)
        sheet = w.worksheets[0]
        hdr = list(next(sheet.iter_rows(min_row=1, max_row=1,
                                        values_only=True)))
        names = [str(v).strip() for v in hdr if v is not None]
        name_set = set(names)
        result.update({
            "workbook": "readable",
            "sheet_count": len(w.worksheets),
            "declared_data_rows": max(0, (sheet.max_row or 1) - 1),
            "declared_columns": sheet.max_column,
            "duplicate_header_count": len(names) - len(name_set),
            "missing_essential": sorted(ESSENTIAL - name_set),
            "suffix_counts": {
                s: sum(n.endswith("_" + s) for n in names)
                for s in ("T1", "reg", "MMSE", "ADAS",
                          "CDR", "DXSUM", "UCBERKELEY")
            },
            "t1_date_candidates": [
                n for n in names
                if n.endswith("_T1") and
                re.search(r"DATE|EXAM|ACQ|VISCODE", n, re.I)
            ][:25],
            "diagnosis_date_candidates": [
                n for n in names
                if n.endswith("_DXSUM") and
                re.search(r"DATE|EXAM|VISCODE", n, re.I)
            ][:25]
        })
        w.close()
    except Exception as e:
        result["workbook"] = "error_" + type(e).__name__
    return result

def inspect_scripts():
    d = ROOT / "scripts"
    if not d.is_dir():
        return {"exists": False, "files": [], "syntax_errors": 0}
    files, logic_hits, errors = [], [], 0
    paths = sorted(p for p in d.rglob("*.py") if p.is_file())[:500]
    for p in paths:
        rel = p.relative_to(ROOT).as_posix()
        meta = file_check(p)
        try:
            source = p.read_text(encoding="utf-8")
            ast.parse(source, filename=rel)
            meta["syntax"] = "ok"
            for lineno, line in enumerate(source.splitlines(), 1):
                if SCRIPT_PAT.search(line) and len(logic_hits) < 250:
                    logic_hits.append(f"{rel}:{lineno}: {line[:220]}")
        except (SyntaxError, UnicodeError) as e:
            errors += 1
            meta["syntax"] = "invalid_" + type(e).__name__
        files.append({"relative_path": rel, **meta})
    (OUT / "script_review_hits.txt").write_text(
        "\n".join(logic_hits) + "\n", encoding="utf-8")
    return {"exists": True, "count": len(files),
            "truncated": len(paths) == 500,
            "syntax_errors": errors, "files": files}

def inspect_mount():
    # findmnt returns mountpoint info without contacting distant data files.
    code, result = cmd(
        "findmnt", "-n", "-T", str(ADNI),
        "-o", "FSTYPE,OPTIONS", timeout=15)
    if code or not result:
        return {"detected": False, "read_only_cifs": False}
    first = result.splitlines()[0].split(maxsplit=1)
    fstype = first[0]
    flags = set(first[1].split(",")) if len(first) > 1 else set()
    record = {
        "detected": True,
        "fstype": fstype,
        "flags": sorted(flags & {"ro", "rw", "nosuid", "nodev", "noexec"}),
        "read_only_cifs": fstype == "cifs" and "ro" in flags,
    }
    if record["read_only_cifs"]:
        # Check only four known immediate directories; no recursive SMB walk.
        record["adni_root_accessible"] = ADNI.is_dir()
        record["directories"] = {
            d: (ADNI / d).is_dir()
            for d in ("data", "processed_data",
                      "raw_data", "recon_all_new")
        }
    return record

def inspect_v4():
    # V4 logs are known to exist historically but not necessarily at one path.
    dirs = [AUDITS, ROOT / "results", ROOT]
    found = {}
    for d in dirs:
        for p in ([d / "command_out.txt"] +
                  list(d.glob("*v4*.json"))):
            if p.is_file():
                found[p.relative_to(ROOT).as_posix()] = file_check(
                    p, json_parse=p.suffix.lower() == ".json")
    return found

def local_git_ignore_check():
    # Existing .gitignore already excludes results/data_audit;
    # fail rather than writing a private report to a tracked location.
    code, _ = cmd(
        "git", "check-ignore", "-q", "--",
        "results/data_audit/e0_1/private_manifest.json")
    return code == 0

def main():
    if not (ROOT / "docs" / "EXPERIMENT_PLAN.md").is_file():
        sys.exit("STOP: project directory or docs are missing.")
    if not local_git_ignore_check():
        sys.exit("STOP: output is not excluded by repository .gitignore.")
    os.umask(0o077)
    OUT.mkdir(parents=True, exist_ok=True)
    code, sha = cmd("git", "rev-parse", "HEAD")
    _, branch = cmd("git", "branch", "--show-current")
    _, state = cmd("git", "status", "--porcelain", "--untracked-files=normal")
    pkgs = {}
    for package in ("openpyxl", "pandas", "numpy", "nibabel",
                    "nilearn", "pySuStaIn"):
        try:
            pkgs[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            pkgs[package] = "not_installed"
    gcode, gout = cmd("nvidia-smi",
                      "--query-gpu=name",
                      "--format=csv,noheader", timeout=12)

    audits = {
        name: file_check(AUDITS / name, json_parse=True)
        for name in EXPECTED
    }
    record = {
        "run_utc": datetime.now(timezone.utc).isoformat(),
        "git": {"commit": sha if code == 0 else "unknown",
                "branch": branch,
                "working_tree_changed_lines": len(state.splitlines())},
        "env": {"python": sys.version.split()[0],
                "conda_env": os.environ.get("CONDA_DEFAULT_ENV", "unknown"),
                "logical_cpus": os.cpu_count(),
                "gpu_count": len(gout.splitlines()) if gcode == 0 else None,
                "packages": pkgs},
        "mount": inspect_mount(),
        "clinical": clinical_check(),
        "audits": audits,
        "v4": inspect_v4(),
        "scripts": inspect_scripts()
    }
    (OUT / "private_manifest.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    a = record["audits"]
    c = record["clinical"]
    m = record["mount"]
    s = record["scripts"]
    expected_ok = sum(a[n]["exists"] for n in EXPECTED)
    json_bad = [n for n in EXPECTED
                if a[n].get("json", "missing") != "valid"]
    v4found = len(record["v4"])
    eligibility = (
        m.get("read_only_cifs", False) and
        c.get("workbook") == "readable" and
        not c.get("missing_essential", ["unknown"]) and
        a["08_cohort_v2.json"].get("json") == "valid" and
        a["09_matched_feasibility_v3.json"].get("json") == "valid" and
        s["count"] > 0 and v4found > 0
    )
    lines = [
        "E0.1 FOCUSED AUDIT: Shareable summary (no patient IDs or absolute paths)",
        "Run UTC: " + record["run_utc"],
        "Git commit: " + record["git"]["commit"],
        "Git changed/untracked lines: " +
           str(record["git"]["working_tree_changed_lines"]),
        "Python / conda: " + record["env"]["python"] +
           " / " + record["env"]["conda_env"],
        "CPU logical / GPU count: " +
           str(record["env"]["logical_cpus"]) + " / " +
           str(record["env"]["gpu_count"]),
        "Mount CIFS read-only: " + str(m.get("read_only_cifs", False)),
        "ADNI expected folders: " +
           str(m.get("directories", "not_checked")),
        "Excel readable: " + str(c.get("workbook", "not_checked")),
        "Excel declared rows/columns: " +
           str(c.get("declared_data_rows", "?")) + " / " +
           str(c.get("declared_columns", "?")),
        "Excel missing essential columns: " +
           str(c.get("missing_essential", "unknown")),
        "Excel T1 date candidate columns: " +
           str(c.get("t1_date_candidates", "unknown")),
        "Excel diagnosis date candidate columns: " +
           str(c.get("diagnosis_date_candidates", "unknown")),
        "Audit files present: " + str(expected_ok) +
           "/" + str(len(EXPECTED)),
        "Invalid/missing audit JSON: " + str(json_bad),
        "V4 evidence artifact count: " + str(v4found),
        "Python audit scripts / syntax errors: " +
           str(s.get("count", 0)) + " / " +
           str(s.get("syntax_errors", "?")),
        "READY_FOR_TARGETED_MATCHING: " + str(bool(eligibility)),
        "NOTE: READY means prerequisites exist, not that scans or QC were matched."
    ]
    shareable = OUT / "shareable_summary.txt"
    shareable.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print("Outputs saved in ignored results/data_audit/e0_1/")

if __name__ == "__main__":
    main()
