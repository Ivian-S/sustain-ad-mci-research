#!/usr/bin/env python3
"""E0.3 T1-only FS stats -> cortical morphology -> individual MSN prototype.

Run on the authorized SuStaIn server without manual path/environment setup:
    conda run --no-capture-output -n sustain-audit python -u \
      results/data_audit/e0_3_fs_msn_probe_private.py --per-group 10

PRIVATE: known server paths below, do not publish this file.
Reads indexed FreeSurfer .stats only; no directory rescans or recon-all jobs.
Writes local-only detailed feature/matrix QC; no pretrained model or diagnosis.
Sample-based feasibility probe, NOT final cohort construction/QC.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import random
import re
import sys
import time
import numpy as np

ROOT = Path("/icislab/volume2/changxukang/projects/SuStaIn")
ADNI_ROOT = Path("/home/icis_cxk/adni_remote/GeXinting/ADNI")
IN_CSV = ROOT / "results" / "data_audit" / "e0_2" / "fs_t1_clinical_candidates.csv"
OUT = ROOT / "results" / "data_audit" / "e0_3_probe"
ROI_34 = (
    "bankssts", "caudalanteriorcingulate", "caudalmiddlefrontal",
    "cuneus", "entorhinal", "fusiform", "inferiorparietal",
    "inferiortemporal", "isthmuscingulate", "lateraloccipital",
    "lateralorbitofrontal", "lingual", "medialorbitofrontal",
    "middletemporal", "parahippocampal", "paracentral",
    "parsopercularis", "parsorbitalis", "parstriangularis",
    "pericalcarine", "postcentral", "posteriorcingulate",
    "precentral", "precuneus", "rostralanteriorcingulate",
    "rostralmiddlefrontal", "superiorfrontal", "superiorparietal",
    "superiortemporal", "supramarginal", "frontalpole",
    "temporalpole", "transversetemporal", "insula"
)
ROI_NAMES = tuple(f"{h}_{r}" for h in ("lh", "rh") for r in ROI_34)
MSN_METRICS = ("ThickAvg", "SurfArea", "GrayVol", "MeanCurv", "GausCurv")
VOLUME_LABELS = (
    "Left-Hippocampus", "Right-Hippocampus",
    "Left-Amygdala", "Right-Amygdala",
    "Left-Lateral-Ventricle", "Right-Lateral-Ventricle",
)
STRONG = {"image_id_path_candidate", "image_id_log_candidate"}

def file_under_allowed_root(p):
    try:
        return os.path.commonpath([str(p.resolve()), str(ADNI_ROOT.resolve())]) == str(ADNI_ROOT.resolve())
    except (OSError, ValueError):
        return False

def truth(value):
    return str(value).lower() in ("1", "true", "yes")

def nonempty(value):
    return str(value or "").strip() not in ("", "nan", "None")

def load_candidates():
    if not IN_CSV.is_file():
        raise RuntimeError("E0.2 candidate file missing")
    with IN_CSV.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return rows

def select_sample(rows, per_group, seed):
    # A small, deliberately non-representative feasibility probe.
    # Prefer traceable scans with baseline scores and MRI files to reduce I/O waste.
    rng = random.Random(seed)
    candidates = [r for r in rows
                  if r.get("diagnosis") in ("CU", "MCI")
                  and r.get("visit_match_status") == "date_window_candidate"
                  and r.get("source_match_level") in STRONG
                  and truth(r.get("fs_complete_triple"))]
    by_ptid = defaultdict(list)
    for r in candidates:
        if not nonempty(r.get("ptid")) or not nonempty(r.get("fs_subject_dir")):
            continue
        by_ptid[r["ptid"]].append(r)
    def row_rank(r):
        return (
            0 if all(truth(r.get(k)) for k in (
                "fs_has_norm", "fs_has_aparc_aseg", "fs_has_lh_white")) else 1,
            0 if nonempty(r.get("MMSE")) else 1,
            0 if truth(r.get("MMSE_followup_ge_6m")) else 1,
            0 if int(r.get("t1_nii_path_count") or "0") > 0 else 1,
            r.get("study_date") or "9999", r.get("image_id") or "",
            r.get("fs_subject_dir") or ""
        )
    # Patient should not appear in two groups in the QC sample.
    chosen = []
    used = set()
    # MCI first, as this is the higher-priority research group.
    for group in ("MCI", "CU"):
        pts = sorted([ptid for ptid, rr in by_ptid.items()
                      if any(r["diagnosis"] == group for r in rr)])
        rng.shuffle(pts)
        n = 0
        for ptid in pts:
            if ptid in used:
                continue
            rr = [r for r in by_ptid[ptid] if r["diagnosis"] == group]
            rr.sort(key=row_rank)
            chosen.append(rr[0])
            used.add(ptid)
            n += 1
            if n >= per_group:
                break
    return chosen, Counter(r["diagnosis"] for r in chosen)

def parse_stats(path):
    if not path.is_file():
        raise ValueError("missing_stats_file")
    header = None
    records = {}
    seen_headers = False
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            s = line.strip()
            if s.startswith("# ColHeaders "):
                header = s.split()[2:]
                seen_headers = True
                continue
            if not s or s.startswith("#"):
                continue
            if header is None:
                continue
            parts = s.split()
            if len(parts) < len(header):
                raise ValueError("stats_short_data_row")
            row = dict(zip(header, parts))
            name = row.get("StructName")
            if name:
                if name in records:
                    raise ValueError("stats_duplicate_struct_name")
                records[name] = row
    if not seen_headers or not records:
        raise ValueError("stats_missing_header_or_data")
    return records, tuple(header)

def get_number(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError("stats_non_numeric")
    if not math.isfinite(f):
        raise ValueError("stats_non_finite")
    return f

def parse_aseg(stats_path):
    rec, names = parse_stats(stats_path)
    if "Volume_mm3" not in names:
        raise ValueError("aseg_volume_column_missing")
    volumes = {}
    for name in VOLUME_LABELS:
        if name not in rec:
            volumes[name] = None
        else:
            v = get_number(rec[name].get("Volume_mm3"))
            volumes[name] = v if v > 0 else None
    etiv = None
    with stats_path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("# Measure "):
                fields = [x.strip() for x in line[len("# Measure "):].split(",")]
                if len(fields) >= 5 and (
                    "EstimatedTotalIntraCranialVol" in fields[:2] or
                    "eTIV" in fields[:2]
                ):
                    try:
                        etiv = get_number(fields[-2])
                    except ValueError:
                        pass
    return volumes, etiv

def parse_cortex(subject_path):
    columns_by_hemi = {}
    all_values = {}
    missing_roi = []
    for hemi in ("lh", "rh"):
        path = subject_path / "stats" / (hemi + ".aparc.stats")
        data, columns = parse_stats(path)
        columns_by_hemi[hemi] = list(columns)
        missing = [r for r in ROI_34 if r not in data]
        missing_roi.extend(hemi + "_" + r for r in missing)
        for roi in ROI_34:
            if roi not in data:
                continue
            for metric in MSN_METRICS:
                if metric not in columns:
                    raise ValueError("missing_metric_" + metric)
                f = get_number(data[roi].get(metric))
                if metric in ("ThickAvg", "SurfArea", "GrayVol") and f <= 0:
                    raise ValueError("nonpositive_" + metric)
                all_values[f"{hemi}_{roi}__{metric}"] = f
    if missing_roi:
        raise ValueError("missing_cortical_regions_count_" + str(len(missing_roi)))
    x = np.asarray([
        [all_values[f"{roi}__{metric}"] for metric in MSN_METRICS]
        for roi in ROI_NAMES
    ], dtype=float)
    if x.shape != (68, 5) or not np.isfinite(x).all():
        raise ValueError("invalid_68x5_features")
    return x, all_values, columns_by_hemi

def construct_msn(x):
    # Across-region z-scoring for EACH morphological metric within subject.
    # Then Pearson correlations of regional 5-feature profiles.
    mu = x.mean(axis=0)
    sd = x.std(axis=0)
    if np.any(sd <= 1e-10):
        raise ValueError("near_constant_feature_over_regions")
    z = (x - mu) / sd
    row_sds = z.std(axis=1)
    if np.any(row_sds <= 1e-10):
        raise ValueError("near_constant_roi_profile")
    corr = np.corrcoef(z)
    if corr.shape != (68, 68) or not np.isfinite(corr).all():
        raise ValueError("msn_nonfinite")
    max_asym = float(np.abs(corr - corr.T).max())
    if max_asym > 1e-9:
        raise ValueError("msn_not_symmetric")
    if np.abs(np.diag(corr) - 1).max() > 1e-9:
        raise ValueError("msn_diagonal_not_one")
    if np.max(np.abs(corr)) > 1 + 1e-7:
        raise ValueError("msn_out_of_range")
    upper = corr[np.triu_indices(68, k=1)]
    stats = {
        "msn_mean_signed_similarity": float(upper.mean()),
        "msn_median_similarity": float(np.median(upper)),
        "msn_fraction_positive": float((upper > 0).mean()),
        "msn_min_similarity": float(upper.min()),
        "msn_max_similarity": float(upper.max()),
        "msn_mean_abs_similarity": float(np.abs(upper).mean()),
        "msn_symmetry_max_err": max_asym,
        "msn_abs_diag_max_err": float(np.abs(np.diag(corr)-1).max())
    }
    return corr.astype(np.float32), stats

def provenance_probe(path, expected_image_id):
    # Read limited logs for *clues*, not a definitive origin assertion.
    log = path / "scripts" / "recon-all.log"
    if not log.is_file():
        return {"log_exists": False, "input_flag_seen": False,
                "expected_id_on_input_line": False}
    hint = False
    id_on_input = False
    try:
        with log.open("r", encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f):
                if i >= 10000:
                    break
                # Reconstructive input command clues; not every FS version
                # records original file paths here.
                if (" -i " in line or "recon-all -i " in line or
                    "mri_convert " in line):
                    hint = True
                    if expected_image_id and re.search(
                        r"(?<!\d)" + re.escape(expected_image_id) + r"(?!\d)",
                        line, flags=re.I
                    ):
                        id_on_input = True
    except OSError:
        return {"log_exists": True, "log_unreadable": True,
                "input_flag_seen": False, "expected_id_on_input_line": False}
    return {"log_exists": True, "input_flag_seen": hint,
            "expected_id_on_input_line": id_on_input}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--per-group",type=int,default=10,
                   help="Per-group sample size; default 10 MCI and 10 CU")
    p.add_argument("--seed",type=int,default=20261120)
    a=p.parse_args()
    if a.per_group < 1 or a.per_group > 100:
        sys.exit("per-group must be in [1,100]. For full extraction, first review probe.")
    if not ROOT.is_dir() or not IN_CSV.is_file():
        sys.exit("Missing project or E0.2 candidate CSV")
    if not ADNI_ROOT.is_dir():
        sys.exit("ADNI root unavailable")
    # Abort if private files could appear in git status.
    import subprocess
    chk = subprocess.run([
        "git", "check-ignore", "-q", "--",
        "results/data_audit/e0_3_probe/selected_subjects_private.csv"
    ],cwd=ROOT, capture_output=True)
    if chk.returncode != 0:
        sys.exit("STOP: results/data_audit/e0_3_probe is not Git-ignored.")
    os.umask(0o077)
    OUT.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    rows = load_candidates()
    selected, groups = select_sample(rows, a.per_group, a.seed)
    if not selected:
        sys.exit("No matching MCI/CU candidates in E0.2 CSV.")

    features_rows = []
    qc_rows = []
    corr_matrices = []
    valid_ids = []
    stat_cols = {"lh":Counter(), "rh":Counter()}
    errors = Counter()
    success_group = Counter()
    orig_mgz_found = 0
    etiv_found = 0
    input_id_hint = 0
    for idx,row in enumerate(selected,1):
        fs_path=Path(row["fs_subject_dir"])
        qc = {
            "ptid": row.get("ptid",""),
            "image_id": row.get("image_id",""),
            "diagnosis": row.get("diagnosis",""),
            "study_date": row.get("study_date",""),
            "fs_subject_dir": str(fs_path),
            "source_match_level": row.get("source_match_level",""),
            "sample_index": idx,
            "status": "fail",
            "reason": "",
        }
        try:
            if not file_under_allowed_root(fs_path):
                raise ValueError("fs_path_outside_adni_root")
            if not fs_path.is_dir():
                raise ValueError("missing_fs_subject_directory")
            x,features,cols=parse_cortex(fs_path)
            for h in ("lh","rh"):
                stat_cols[h].update(cols[h])
            volumes,etiv=parse_aseg(fs_path/"stats"/"aseg.stats")
            corr, graphstats=construct_msn(x)
            # Count presence of core files only; not FreeSurfer segmentation QC.
            qc.update({
                "roi_count":len(ROI_NAMES),
                "feature_count":len(MSN_METRICS),
                "etiv_available":etiv is not None,
                "orig_mgz_exists":(fs_path/"mri"/"orig.mgz").is_file(),
                "orig_001_exists":(fs_path/"mri"/"orig"/"001.mgz").is_file(),
                **provenance_probe(fs_path,row.get("image_id")),
            })
            if qc["etiv_available"]:
                etiv_found+=1
            if qc["orig_mgz_exists"] or qc["orig_001_exists"]:
                orig_mgz_found+=1
            if qc.get("expected_id_on_input_line"):
                input_id_hint+=1
            name = f"probe_{idx:03d}"
            data = {**{k:qc[k] for k in ("ptid","image_id","diagnosis","study_date","fs_subject_dir")},
                    **features,
                    **{"aseg__"+k:volumes.get(k) for k in VOLUME_LABELS},
                    "aseg__eTIV":etiv, **graphstats}
            features_rows.append(data)
            corr_matrices.append(corr)
            valid_ids.append(name)
            qc["status"]="ok"
            qc.update(graphstats)
            success_group[row.get("diagnosis","unknown")]+=1
        except (OSError, ValueError, KeyError, IndexError) as exc:
            qc["reason"]=str(exc).splitlines()[0][:100]
            errors[qc["reason"]]+=1
        qc_rows.append(qc)
        print(f"Processed {idx}/{len(selected)}; success={len(features_rows)}; failed={sum(errors.values())}",
              flush=True)

    def write_csv(file, arr):
        if not arr:
            return
        fields=sorted(set().union(*(r.keys() for r in arr)))
        with (OUT/file).open("w",newline="",encoding="utf-8") as f:
            wr=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore")
            wr.writeheader()
            wr.writerows(arr)

    write_csv("private_qc_probe.csv",qc_rows)
    write_csv("private_roi_features_probe.csv",features_rows)
    if corr_matrices:
        matrices=np.stack(corr_matrices,axis=0)
        np.savez_compressed(
            OUT/"private_msn_probe.npz", matrices=matrices,
            subject_keys=np.array(valid_ids,dtype="U32"),
            roi_names=np.asarray(ROI_NAMES,dtype="U64"),
            morphometric_features=np.asarray(MSN_METRICS,dtype="U32")
        )
    else:
        matrices=np.empty((0,68,68),dtype=np.float32)

    summary = {
        "created_utc":datetime.now(timezone.utc).isoformat(),
        "purpose":"ROI-level FreeSurfer stats parsing and MSN feasibility probe; not cohort QC",
        "selected":len(selected),
        "selected_by_group":dict(groups),
        "successful":len(features_rows),
        "successful_by_group":dict(success_group),
        "failed":sum(errors.values()),
        "failure_reasons":dict(errors),
        "fs_orig_mgz_or_orig_001_found":orig_mgz_found,
        "eTIV_present":etiv_found,
        "input_command_contains_expected_ImageID_hint":input_id_hint,
        "msn_matrix_shape":list(matrices.shape),
        "msn_metrics":list(MSN_METRICS),
        "atlas":"FreeSurfer aparc/Desikan-Killiany, 68 cortical ROIs",
        "fs_stats_available_column_names":{
            hemi:sorted(col_names) for hemi,col_names in stat_cols.items()
        },
        "elapsed_seconds":round(time.monotonic()-start,2),
        "limitations":[
            "Prototype correlation uses 5 ROI-mean morphometric features from aparc.stats; not a vertex-wise MIND network.",
            "No visual segmentation QC, FS version harmonization, or confirmed source recon input.",
            "No cross-person reference adjustment or SuStaIn Z-score abnormality definitions.",
            "Sample selected for feasibility; no unbiased group comparisons or final cohort claims.",
            "MSN off-diagonal negative edges remain signed; no arbitrary graph thresholding."
        ]
    }
    (OUT/"summary.json").write_text(json.dumps(summary,indent=2,ensure_ascii=False),encoding="utf-8")
    share = [
        "E0.3 FreeSurfer morphology / MSN feasibility probe (PRE-QC)",
        "Selected: " + str(summary["selected"]) + " " + str(summary["selected_by_group"]),
        "Successful: " + str(summary["successful"]) + " " + str(summary["successful_by_group"]),
        "Failed: " + str(summary["failed"]) + " " + str(summary["failure_reasons"]),
        "Output MSN matrices (N,ROI,ROI): " + str(summary["msn_matrix_shape"]),
        "eTIV present: " + str(etiv_found),
        "FS orig.mgz/orig/001.mgz found: " + str(orig_mgz_found),
        "Log input line mentions matching Image ID (clue only): " + str(input_id_hint),
        "Observed LH stats columns: " + ", ".join(summary["fs_stats_available_column_names"]["lh"]),
        "Observed RH stats columns: " + ", ".join(summary["fs_stats_available_column_names"]["rh"]),
        "Wall time seconds: " + str(summary["elapsed_seconds"]),
        "Caution: no confirmed FS input provenance, visual QC or final cohort yet.",
    ]
    (OUT/"shareable_summary.txt").write_text("\n".join(share)+"\n",encoding="utf-8")
    print("\n".join(share))

if __name__ == "__main__":
    main()
