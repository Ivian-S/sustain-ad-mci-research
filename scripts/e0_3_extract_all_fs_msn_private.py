#!/usr/bin/env python3
"""E0.3 full FreeSurfer ROI morphology + individual MSN extraction.

This script is for the authorized SuStaIn research workstation.
Input:  results/data_audit/e0_2/fs_t1_clinical_candidates.csv
Uses the already tested parser in scripts/e0_3_fs_msn_probe_private.py.
Output: results/data_audit/e0_3_full/ (local, ignored by Git).
No SMB tree walking, recon-all or model fitting. Keeps every FS processing instance;
DO NOT deduplicate to a 'baseline' or interpret raw network metrics as disease stage.

Usage:
  conda run --no-capture-output -n sustain-audit python -u \
      scripts/e0_3_extract_all_fs_msn_private.py --limit-batches 1
  conda run --no-capture-output -n sustain-audit python -u \
      scripts/e0_3_extract_all_fs_msn_private.py
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import numpy as np

ROOT = Path("/icislab/volume2/changxukang/projects/SuStaIn")
ADNI = Path("/home/icis_cxk/adni_remote/GeXinting/ADNI")
SOURCE = ROOT / "results" / "data_audit" / "e0_2" / "fs_t1_clinical_candidates.csv"
OUT = ROOT / "results" / "data_audit" / "e0_3_full"
CHUNKS = OUT / "chunks"
VERSION = "e0_3_full_v1"
SRC_PROBE = ROOT / "scripts" / "e0_3_fs_msn_probe_private.py"

def atomic_json(path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)

def atomic_npz(path, **data):
    tmp = path.with_suffix(".tmp")
    with tmp.open("wb") as f:
        np.savez_compressed(f, **data)
    os.replace(tmp, path)

def file_sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(2 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def load_probe():
    if not SRC_PROBE.is_file():
        raise RuntimeError("Missing scripts/e0_3_fs_msn_probe_private.py")
    spec = importlib.util.spec_from_file_location("e0_3_probe", SRC_PROBE)
    if spec is None or spec.loader is None:
        raise RuntimeError("Cannot import E0.3 probe parser")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def fskey(path):
    # A stable local join key; does not expose subject path in filenames.
    return hashlib.sha256(path.encode("utf-8")).hexdigest()[:20]

def read_candidates():
    if not SOURCE.is_file():
        raise RuntimeError("Missing E0.2 candidate CSV")
    with SOURCE.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows or "fs_subject_dir" not in rows[0]:
        raise RuntimeError("Empty or incompatible E0.2 candidate CSV")
    linkage = defaultdict(list)
    for row in rows:
        folder = row.get("fs_subject_dir", "").strip()
        if folder:
            linkage[folder].append(row)
    unique_folders = sorted(linkage)
    return rows, linkage, unique_folders

def check_fs_root(folder):
    p = Path(folder)
    if not p.is_absolute():
        return False
    # Pure lexical check, not an SMB recursive filesystem operation.
    return p == ADNI or ADNI in p.parents

def safe_reason(exc):
    # Do not emit arbitrary error messages/path data into shareable summaries.
    if isinstance(exc, ValueError):
        s = str(exc)
        if s.startswith(("missing_", "stats_", "nonpositive_", "nonfinite_",
                         "near_constant_", "msn_", "invalid_", "aseg_")):
            return s[:100]
    return "error_" + type(exc).__name__

def process_folder(folder, probe):
    if not check_fs_root(folder):
        raise ValueError("invalid_fs_root")
    base = Path(folder)
    x, features, columns = probe.parse_cortex(base)
    vols, etiv = probe.parse_aseg(base / "stats" / "aseg.stats")
    matrix, net = probe.construct_msn(x)
    # Very lightweight evidence checks; a claim of provenance needs
    # comparing actual recon-all input declarations with original T1.
    orig = (
        (base / "mri" / "orig.mgz").is_file() or
        (base / "mri" / "orig" / "001.mgz").is_file()
    )
    return {
        "x": x.astype(np.float32),
        "msn": matrix.astype(np.float32),
        "raw_roi_features": features,
        "volumes": vols,
        "etiv": etiv,
        "network_summary": net,
        "fs_orig_present": orig,
        "columns_lh": sorted(columns["lh"]),
        "columns_rh": sorted(columns["rh"]),
    }

def load_or_initialize_config(batch_size, folders):
    config_path = OUT / "run_config.json"
    config = {
        "version": VERSION,
        "source_sha256": file_sha256(SOURCE),
        "parser_sha256": file_sha256(SRC_PROBE),
        "script_sha256": file_sha256(Path(__file__)),
        "batch_size": batch_size,
        "total_unique_fs_folders": len(folders),
        "index_hash": hashlib.sha256(
            "\n".join(folders).encode("utf-8")).hexdigest(),
    }
    if config_path.is_file():
        old = json.loads(config_path.read_text(encoding="utf-8"))
        if old != config:
            raise RuntimeError(
                "Input, parser, code or batch size changed. "
                "Inspect existing e0_3_full/run_config.json before starting a NEW output run.")
    else:
        atomic_json(config_path, config)
    return config

def rows_to_csv(path, rows, columns):
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    os.replace(temp, path)

def one_batch(index, folders, probe):
    success, failure = [], []
    cortices, matrices, asegs, etivs, keys = [], [], [], [], []
    started = time.monotonic()
    for folder in folders:
        key = fskey(folder)
        try:
            r = process_folder(folder, probe)
            data = {
                "fs_key": key, "fs_subject_dir": folder,
                "etiv": r["etiv"],
                "fs_orig_present": r["fs_orig_present"],
                **{"aseg__" + name: v for name, v in r["volumes"].items()},
                **r["network_summary"],
                **{"roi__" + name: value
                   for name, value in r["raw_roi_features"].items()},
            }
            success.append(data)
            cortices.append(r["x"])
            matrices.append(r["msn"])
            asegs.append([r["volumes"].get(label) or np.nan
                          for label in probe.VOLUME_LABELS])
            etivs.append(r["etiv"] if r["etiv"] is not None else np.nan)
            keys.append(key)
        except (OSError, ValueError, KeyError, IndexError) as e:
            failure.append({
                "fs_key": key, "fs_subject_dir": folder,
                "reason": safe_reason(e)
            })
    array = {
        "fs_keys": np.asarray(keys, dtype="U20"),
        "morphometry": np.stack(cortices) if cortices else
                        np.empty((0, 68, 5), dtype=np.float32),
        "msn": np.stack(matrices) if matrices else
               np.empty((0, 68, 68), dtype=np.float32),
        "aseg_volumes": np.asarray(asegs, dtype=np.float32).reshape((-1, 6)),
        "etiv": np.asarray(etivs, dtype=np.float32),
        "roi_names": np.asarray(probe.ROI_NAMES),
        "metric_names": np.asarray(probe.MSN_METRICS),
        "volume_names": np.asarray(probe.VOLUME_LABELS),
    }
    name = f"batch_{index:05d}"
    # Save numeric values before marking batch completed in JSON.
    atomic_npz(CHUNKS / (name + ".npz"), **array)
    atomic_json(CHUNKS / (name + ".json"), {
        "batch_index": index,
        "requested": len(folders),
        "success": success,
        "failure": failure,
        "elapsed_seconds": round(time.monotonic() - started, 2),
    })
    return len(success), len(failure), time.monotonic() - started

def batch_valid(index, size):
    name = f"batch_{index:05d}"
    jpath = CHUNKS / (name + ".json")
    npath = CHUNKS / (name + ".npz")
    if not (jpath.is_file() and npath.is_file()):
        return False
    try:
        j = json.loads(jpath.read_text(encoding="utf-8"))
        if j.get("batch_index") != index or j.get("requested") != size:
            return False
        if len(j["success"]) + len(j["failure"]) != size:
            return False
        with np.load(npath, allow_pickle=False) as d:
            if len(d["fs_keys"]) != len(j["success"]):
                return False
            if d["msn"].shape != (len(j["success"]), 68, 68):
                return False
            if d["morphometry"].shape != (len(j["success"]), 68, 5):
                return False
    except (OSError, ValueError, KeyError, json.JSONDecodeError, EOFError):
        return False
    return True

def aggregate(rows, linkage, folders, batch_size, probe):
    expected_batches = (len(folders) + batch_size - 1) // batch_size
    complete_batch_indices = []
    success, failure = [], []
    per_group = defaultdict(set)
    for i in range(expected_batches):
        this_batch = folders[i*batch_size:(i+1)*batch_size]
        if not batch_valid(i, len(this_batch)):
            continue
        complete_batch_indices.append(i)
        jpath = CHUNKS / f"batch_{i:05d}.json"
        j = json.loads(jpath.read_text(encoding="utf-8"))
        success.extend(j["success"])
        failure.extend(j["failure"])

    mapping = {r["fs_subject_dir"]: r["fs_key"] for r in success}
    key_ok = set(mapping.values())
    linked = []
    for row in rows:
        folder = row.get("fs_subject_dir", "").strip()
        key = fskey(folder) if folder else ""
        new_row = dict(row)
        new_row["fs_key"] = key
        new_row["feature_extraction_ok"] = int(key in key_ok)
        linked.append(new_row)
        if key in key_ok and row.get("visit_match_status") == "date_window_candidate":
            group = row.get("diagnosis")
            if group in ("CU", "MCI", "Dementia"):
                per_group[group].add(row.get("ptid") or "")

    feature_columns = [
        "fs_key", "fs_subject_dir", "etiv", "fs_orig_present",
        *["aseg__" + v for v in probe.VOLUME_LABELS],
        "msn_mean_signed_similarity", "msn_median_similarity",
        "msn_fraction_positive", "msn_min_similarity",
        "msn_max_similarity", "msn_mean_abs_similarity",
        "msn_symmetry_max_err", "msn_abs_diag_max_err",
        *[f"roi__{roi}__{m}" for roi in probe.ROI_NAMES for m in probe.MSN_METRICS],
    ]
    rows_to_csv(OUT / "fs_features_wide_private.csv", success, feature_columns)
    if linked:
        rows_to_csv(
            OUT / "fs_clinical_linkage_private.csv",
            linked,
            list(rows[0].keys()) + ["fs_key", "feature_extraction_ok"],
        )

    errors = Counter(r["reason"] for r in failure)
    fs_scan_links = Counter(
        (r.get("ptid", ""), r.get("image_id", ""))
        for r in rows
        if r.get("ptid") and r.get("image_id")
    )
    distinct_scans_with_duplicate_fs = sum(n > 1 for n in fs_scan_links.values())
    summary = {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "source_e0_2_candidate_rows": len(rows),
        "unique_FS_folders": len(folders),
        "batches_complete": len(complete_batch_indices),
        "batches_total": expected_batches,
        "all_batches_complete": len(complete_batch_indices) == expected_batches,
        "feature_success_unique_FS": len(success),
        "feature_failure_unique_FS": len(failure),
        "unprocessed_unique_FS": len(folders) - len(success) - len(failure),
        "failure_reasons": dict(errors),
        "image_id_scan_pairs_with_multiple_link_rows": distinct_scans_with_duplicate_fs,
        "date_window_subjects_by_group_with_success_FS": {
            g: len({p for p in people if p})
            for g, people in per_group.items()
        },
        "msn_shape_per_subject": [68, 68],
        "morphometry_shape_per_subject": [68, 5],
        "protocol": "per-subject per-metric across-ROI standardization; 5-feature ROI profile Pearson correlation",
        "warning": [
            "MSN is exploratory ROI morphometric similarity, not a structural connectome.",
            "No cross-validation split or CU reference z-scoring was performed.",
            "FS parser success does not imply visually acceptable segmentation.",
            "Image ID path/log clue is not proven reconstruction source.",
            "One FS processing folder per feature row; repeated images/visits kept in separate clinical linkage.",
            "No participant should enter multiple train/test partitions.",
        ],
    }
    atomic_json(OUT / "aggregate_summary.json", summary)
    lines = [
        "E0.3 FULL FreeSurfer/MSN extraction (PRE-QC)",
        f"Unique FS folders: {len(folders)}",
        f"Completed batches: {summary['batches_complete']}/{expected_batches}",
        f"All batches complete: {summary['all_batches_complete']}",
        f"FS success: {len(success)}",
        f"FS failure: {len(failure)}",
        f"Unprocessed: {summary['unprocessed_unique_FS']}",
        f"Failure reasons: {dict(errors)}",
        f"Repeated FS link rows for PTID/Image ID: {distinct_scans_with_duplicate_fs}",
        "Subjects with successful FS and dated diagnosis/cognition: "
        + str(summary["date_window_subjects_by_group_with_success_FS"]),
        "Not a final QC-passed, deduplicated patient cohort.",
    ]
    (OUT / "shareable_summary.txt").write_text("\n".join(lines)+"\n", encoding="utf-8")
    print("\n".join(lines), flush=True)
    return summary

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--batch-size", type=int, default=128)
    p.add_argument("--limit-batches", type=int, default=0,
                   help="Stop after at most this many NEW batches; 0=all")
    a = p.parse_args()
    if not 1 <= a.batch_size <= 1024 or a.limit_batches < 0:
        p.error("batch-size must be 1-1024 and limit-batches must be nonnegative")
    if not ROOT.is_dir() or not SOURCE.is_file():
        sys.exit("Missing project root or E0.2 candidate CSV")
    ignore = subprocess.run(
        ["git", "check-ignore", "-q", "--",
         "results/data_audit/e0_3_full/fs_features_wide_private.csv"],
        cwd=ROOT, capture_output=True,
    )
    if ignore.returncode:
        sys.exit("Output is not in .gitignore; abort.")
    os.umask(0o077)
    OUT.mkdir(parents=True, exist_ok=True)
    CHUNKS.mkdir(parents=True, exist_ok=True)
    probe = load_probe()
    rows, linkage, folders = read_candidates()
    config = load_or_initialize_config(a.batch_size, folders)
    n_total = (len(folders) + a.batch_size - 1) // a.batch_size
    print(
        f"Start full E0.3: {len(rows)} clinical candidate rows, "
        f"{len(folders)} unique FreeSurfer folders, {n_total} batches.", flush=True)
    new_batches = 0
    total_start = time.monotonic()
    for i in range(n_total):
        chunk = folders[i*a.batch_size:(i+1)*a.batch_size]
        if batch_valid(i, len(chunk)):
            continue
        suc, fail, elapsed = one_batch(i, chunk, probe)
        new_batches += 1
        print(
            f"Batch {i+1}/{n_total}: {suc} success, {fail} failed "
            f"({elapsed:.1f}s); new_batches={new_batches}",
            flush=True,
        )
        if a.limit_batches and new_batches >= a.limit_batches:
            break
    aggregate(rows, linkage, folders, a.batch_size, probe)
    print(f"Wall time this invocation: {time.monotonic()-total_start:.1f}s", flush=True)

if __name__ == "__main__":
    main()
