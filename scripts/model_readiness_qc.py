#!/usr/bin/env python3
"""Model-readiness / E0 cohort+feature QC for the SuStaIn AD/MCI project.

Place this script in scripts/. It reuses E0.3 and E0.4 outputs only, plus the
header of data/all.xlsx. No SMB scan, FreeSurfer, subject exclusion, or model fit.
Output is descriptive, NOT a finalized imaging-QC-approved model dataset.

Run:
  conda run --no-capture-output -n sustain-audit python -u scripts/model_readiness_qc.py
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import time

import numpy as np
import pandas as pd

ROOT = Path("/icislab/volume2/changxukang/projects/SuStaIn")
BASE = ROOT / "results/data_audit"
E03 = BASE / "e0_3_full"
E04 = BASE / "e0_4"
OUT = BASE / "model_readiness"
CLINICAL_XLSX = ROOT / "data/all.xlsx"
GROUPS = ["CU", "MCI", "Dementia"]
ROIS = ("entorhinal", "parahippocampal", "inferiortemporal",
        "middletemporal", "fusiform", "precuneus",
        "posteriorcingulate", "inferiorparietal")
M1_INPUTS = [f"morph_bilateral_{roi}_thickness_mm" for roi in ROIS] + [
    "morph_left_hippocampus_fraction_etiv",
    "morph_right_hippocampus_fraction_etiv"
]
MSN_INPUTS = [
    "msn_mean_abs_similarity", "msn_negative_edge_fraction",
    "msn_within_hemisphere_abs_mean", "msn_between_hemisphere_abs_mean",
    "msn_positive_node_strength_cv",
]
COG_INPUTS = ["baseline_MMSE", "baseline_ADAS13", "baseline_CDRSB"]
SCORE_NAMES = ("MMSE", "ADAS13", "CDRSB")
QC_GROUPS = ("MCI", "CU")

def save_json(path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)

def save_csv(path, df):
    tmp = path.with_suffix(path.suffix + ".tmp")
    df.to_csv(tmp, index=False, encoding="utf-8")
    os.replace(tmp, path)

def required_csv(path, columns):
    if not path.is_file():
        raise RuntimeError(f"Missing required local E0 file: {path.name}")
    df = pd.read_csv(path, dtype=str, keep_default_na=False, low_memory=False)
    missing = set(columns) - set(df.columns)
    if missing:
        raise RuntimeError(
            path.name + " missing columns " + ", ".join(sorted(missing))
        )
    return df

def is_yes(series):
    return series.astype(str).str.lower().isin(["1", "true", "yes"])

def number(series):
    return pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan)

def describe_numbers(vals):
    arr = np.asarray(vals, dtype=float)
    arr = arr[np.isfinite(arr)]
    if len(arr) == 0:
        return {"n": 0}
    return {
        "n": int(arr.size), "median": round(float(np.median(arr)), 5),
        "p05": round(float(np.percentile(arr, 5)), 5),
        "p95": round(float(np.percentile(arr, 95)), 5),
        "min": round(float(np.min(arr)), 5),
        "max": round(float(np.max(arr)), 5),
    }

def read_header_covariates():
    try:
        from openpyxl import load_workbook
        w = load_workbook(CLINICAL_XLSX, read_only=True, data_only=True)
        ws = w.worksheets[0]
        ws.reset_dimensions()
        header = next(ws.iter_rows(min_row=1, max_row=1, values_only=True))
        w.close()
    except (OSError, ImportError, StopIteration, ValueError) as exc:
        return {"status": "unavailable_" + type(exc).__name__, "candidates": []}
    regex = re.compile(r"(?i)(age|gender|sex|scanner|manufacturer|site|"
                       r"field.?strength|pteducat|imaging.?center|ptdob)")
    names = [str(x).strip() for x in header if x is not None]
    hits = [x for x in names if regex.search(x)]
    return {"status": "header_inspected",
            "candidate_column_names": hits[:60],
            "candidates_truncated": len(hits) > 60}

def load_inputs():
    baseline = required_csv(E04 / "selected_baseline_private.csv",
                            ("ptid", "rid", "fs_key", "fs_subject_dir",
                             "diagnosis", "study_date", "index_date"))
    follow = required_csv(E04 / "followup_by_subject_private.csv",
                          ("ptid", "rid", "baseline_MMSE",
                           "baseline_MMSE_verified", "MMSE_future_6m"))
    features = required_csv(E03 / "fs_features_wide_private.csv",
                            ("fs_key", "fs_subject_dir", "etiv",
                             "aseg__Left-Hippocampus",
                             "aseg__Right-Hippocampus"))
    long = required_csv(E04 / "longitudinal_cognition_private.csv",
                        ("ptid", "instrument", "visit_date",
                         "days_from_index", "time_role", "value"))
    if baseline["ptid"].duplicated().any():
        raise RuntimeError("E0.4 baseline has duplicated PTIDs; stop before join.")
    if follow["ptid"].duplicated().any():
        raise RuntimeError("E0.4 follow-up table has duplicated PTIDs.")
    if features["fs_key"].duplicated().any():
        raise RuntimeError("E0.3 FS feature table has duplicated fs_key.")
    if baseline["fs_key"].eq("").any():
        raise RuntimeError("Baseline includes empty FS processing IDs.")
    # No silent loss from joins.
    merged = baseline.merge(follow, on=["ptid", "rid"],
                            how="left", validate="one_to_one",
                            suffixes=("", "_follow"), indicator="follow_join")
    if (merged["follow_join"] != "both").any():
        raise RuntimeError("Some baselines have no matching follow-up source row.")
    merged.drop(columns="follow_join", inplace=True)
    merged = merged.merge(features, on="fs_key", how="left",
                          validate="many_to_one", suffixes=("", "_feature"),
                          indicator="feature_join")
    if (merged["feature_join"] != "both").any():
        raise RuntimeError("Selected baseline lacks E0.3 feature row(s).")
    merged.drop(columns="feature_join", inplace=True)
    if "fs_subject_dir_feature" in merged.columns:
        bad = merged["fs_subject_dir"] != merged["fs_subject_dir_feature"]
        if bad.any():
            raise RuntimeError("FS key/path mismatch between E0.4 and E0.3.")
    return merged, long, baseline, follow, features

def add_morph_inputs(df):
    etiv = number(df["etiv"])
    for roi in ROIS:
        l = f"roi__lh_{roi}__ThickAvg"
        r = f"roi__rh_{roi}__ThickAvg"
        if l not in df.columns or r not in df.columns:
            raise RuntimeError("Missing expected cortical feature for ROI: " + roi)
        df[f"morph_bilateral_{roi}_thickness_mm"] = (
            number(df[l]) + number(df[r])) / 2
    for hemi in ("Left", "Right"):
        vol = number(df["aseg__" + hemi + "-Hippocampus"])
        df[f"morph_{hemi.lower()}_hippocampus_fraction_etiv"] = (
            vol / etiv.where(etiv > 0)
        )
    df["diagnosis"] = df["diagnosis"].where(df["diagnosis"].isin(GROUPS), "")
    return df

def msn_features_from_matrix(matrix):
    a = np.asarray(matrix, dtype=np.float64)
    if a.shape != (68,68) or not np.isfinite(a).all():
        raise ValueError("invalid_shape_or_nonfinite")
    if np.abs(a-a.T).max() > 1e-5:
        raise ValueError("nonsymmetric_matrix")
    if np.abs(np.diag(a)-1).max() > 1e-5:
        raise ValueError("diagonal_not_one")
    if np.abs(a).max() > 1.0001:
        raise ValueError("out_of_range")
    tri = np.triu_indices(68,1)
    edge = a[tri]
    positive = np.clip(a, 0, None)
    np.fill_diagonal(positive, 0)
    strength = positive.sum(axis=1)/67.0
    eps = 1e-12
    cv = (float(strength.std()) / max(float(strength.mean()),eps))
    lh = np.abs(a[:34,:34][np.triu_indices(34,1)])
    rh = np.abs(a[34:,34:][np.triu_indices(34,1)])
    between = np.abs(a[:34,34:]).ravel()
    return {
        "msn_mean_abs_similarity": float(np.mean(np.abs(edge))),
        "msn_negative_edge_fraction": float(np.mean(edge<0)),
        "msn_within_hemisphere_abs_mean": float(np.mean(np.r_[lh,rh])),
        "msn_between_hemisphere_abs_mean": float(np.mean(between)),
        "msn_positive_node_strength_cv": cv,
    }

def load_msn_for_selected(keys):
    result = {}
    stats = Counter()
    errors = Counter()
    batches = sorted((E03 / "chunks").glob("batch_*.npz"))
    for index, file in enumerate(batches, 1):
        try:
            with np.load(file, allow_pickle=False) as d:
                batch_keys = [str(x) for x in d["fs_keys"].tolist()]
                matrices = d["msn"]
                if len(batch_keys) != len(matrices):
                    raise ValueError("key_matrix_length_mismatch")
                for key, matrix in zip(batch_keys, matrices):
                    if key not in keys:
                        continue
                    if key in result:
                        errors["duplicate_key_across_batches"] += 1
                        continue
                    try:
                        result[key] = msn_features_from_matrix(matrix)
                        stats["valid_selected_msn"] += 1
                    except ValueError as exc:
                        errors[str(exc)] += 1
        except (OSError, ValueError, KeyError, EOFError) as exc:
            errors["chunk_unreadable_" + type(exc).__name__] += 1
        if index % 10 == 0:
            print(f"MSN batches inspected {index}/{len(batches)}", flush=True)
    return result, stats, errors, len(batches)

def check_longitudinal(df, long):
    valid_ids = set(df["ptid"])
    long = long[long["ptid"].isin(valid_ids)].copy()
    long["days"] = number(long["days_from_index"])
    long["score"] = number(long["value"])
    invalid = long["days"].isna() | long["score"].isna()
    long = long[~invalid].copy()
    duplicated = int(long.duplicated(
        ["ptid","instrument","visit_date"], keep=False).sum())
    future = long[(long["days"] >= 180)].copy()
    n_visits = future.groupby(["ptid","instrument"])["visit_date"].nunique()
    mmse_future_2plus = set(
        n_visits[n_visits.index.get_level_values("instrument") == "MMSE"]
        [lambda v:v >= 2].index.get_level_values("ptid")
    )
    follow_mmse_ids = set(future[future["instrument"]=="MMSE"]["ptid"])
    # Count distinct future visits; a 12m or 24m window is broad in current E0.4.
    per_group = {}
    for group in GROUPS:
        subset = df[df["diagnosis"]==group]
        subj = set(subset["ptid"])
        with_base = set(subset[
            is_yes(subset["baseline_MMSE_verified"])
        ]["ptid"])
        per_group[group] = {
            "selected":len(subset),
            "baseline_MMSE_verified":len(with_base),
            "baseline_ADAS13_verified":int(is_yes(
                subset.get("baseline_ADAS13_verified",
                           pd.Series(index=subset.index,dtype=str))).sum()),
            "baseline_CDRSB_verified":int(is_yes(
                subset.get("baseline_CDRSB_verified",
                           pd.Series(index=subset.index,dtype=str))).sum()),
            "all_three_baseline_scores_verified":int((
                is_yes(subset["baseline_MMSE_verified"]) &
                is_yes(subset.get("baseline_ADAS13_verified",
                                  pd.Series(index=subset.index,dtype=str))) &
                is_yes(subset.get("baseline_CDRSB_verified",
                                  pd.Series(index=subset.index,dtype=str)))
            ).sum()),
            "baseline_MMSE_and_future_6m":len(subj & with_base & follow_mmse_ids),
            "baseline_MMSE_and_two_future_visits":len(
                subj & with_base & mmse_future_2plus
            ),
            "baseline_MMSE_and_12m_window":len(set(
                future[(future["instrument"]=="MMSE") &
                       future["days"].between(180,545)]["ptid"]
            ) & subj & with_base),
            "baseline_MMSE_and_24m_window":len(set(
                future[(future["instrument"]=="MMSE") &
                       future["days"].between(550,910)]["ptid"]
            ) & subj & with_base),
        }
    return per_group, {
        "longitudinal_rows_valid":len(long),
        "duplicate_ptid_instrument_visit_date_rows":duplicated,
        "future_mmse_distinct_ptids":len(follow_mmse_ids),
        "future_mmse_days_distribution":describe_numbers(
            future[future["instrument"]=="MMSE"]["days"]),
        "future_mmse_distinct_visits_by_subject":describe_numbers([
            int(v) for (ptid,metric),v in n_visits.items() if metric=="MMSE"
        ]),
        "invalid_days_or_values":int(invalid.sum()),
    }

def robust_outlier_score(series):
    x = number(series)
    a = x.to_numpy(dtype=float)
    finite = np.isfinite(a)
    z = np.zeros(len(a), dtype=float)
    if finite.sum() < 10:
        return z
    med = np.median(a[finite])
    mad = np.median(np.abs(a[finite] - med))
    if mad > 1e-12:
        z[finite] = 0.67448975*np.abs(a[finite]-med)/mad
    else:
        sd = np.std(a[finite])
        if sd > 1e-12:
            z[finite] = np.abs(a[finite]-med)/sd
    z[~finite] = 8.0
    return z

def prepare_qc(df):
    df["etiv_number"] = number(df["etiv"])
    df["morph_mean_cortex_thickness"] = df[
        [c for c in M1_INPUTS if "thickness" in c]].apply(
            pd.to_numeric,errors="coerce").mean(axis=1)
    df["morph_total_hippo_fraction_etiv"] = (
        number(df["morph_left_hippocampus_fraction_etiv"]) +
        number(df["morph_right_hippocampus_fraction_etiv"])
    )
    signals = ["etiv_number","morph_mean_cortex_thickness",
               "morph_total_hippo_fraction_etiv",
               "msn_negative_edge_fraction"]
    score = np.zeros(len(df),dtype=float)
    for signal in signals:
        score = np.maximum(score, robust_outlier_score(df[signal]))
    df["qc_descriptive_robust_max_z"] = np.round(score, 3)
    df["qc_flag_high_descriptive_outlier"] = (score >= 3.5).astype(int)
    # This flags observations for review, NEVER drops them from a model.
    rng = random.Random(20261123)
    selections = {}
    for group in QC_GROUPS:
        gr = df[df["diagnosis"]==group]
        random_ids = sorted(gr["ptid"].tolist())
        rng.shuffle(random_ids)
        for ptid in random_ids[:10]:
            selections[ptid] = "random_" + group
        extreme = gr.sort_values(["qc_descriptive_robust_max_z","ptid"],
                                 ascending=[False, True])
        for _,row in extreme.head(10).iterrows():
            r = "high_descriptive_outlier_" + group
            ptid = row["ptid"]
            selections[ptid] = (selections[ptid]+"|"+r
                                 if ptid in selections else r)
    keep = df[df["ptid"].isin(selections)].copy()
    keep["qc_selection_reason"] = keep["ptid"].map(selections)
    qccols = ["ptid","rid","diagnosis","image_id","study_date",
              "fs_key","fs_subject_dir","qc_selection_reason",
              "qc_descriptive_robust_max_z","qc_flag_high_descriptive_outlier",
              "etiv_number","morph_mean_cortex_thickness",
              "morph_total_hippo_fraction_etiv",
              "msn_negative_edge_fraction"]
    return keep[qccols], {
        "descriptive_outlier_subjects_all_groups":int(
            df["qc_flag_high_descriptive_outlier"].sum()
        ),
        "qc_priority_rows":len(keep),
        "these_flags_are_not_exclusions":True,
    }

def main():
    start = time.monotonic()
    needed = [
        E04 / "selected_baseline_private.csv",
        E04 / "followup_by_subject_private.csv",
        E04 / "longitudinal_cognition_private.csv",
        E03 / "fs_features_wide_private.csv"
    ]
    if any(not p.is_file() for p in needed):
        raise SystemExit("Missing E0.3/E0.4 output; no rescan will be attempted.")
    ck = subprocess.run(["git","check-ignore","-q","--",
                         "results/data_audit/model_readiness/shareable_summary.txt"],
                        cwd=ROOT,capture_output=True)
    if ck.returncode != 0:
        raise SystemExit("Output folder not Git-ignored.")
    os.umask(0o077)
    OUT.mkdir(parents=True,exist_ok=True)
    print("Joining E0.4 selected subjects and extracted FreeSurfer features ...",
          flush=True)
    df,long,baseline,follow,features=load_inputs()
    df=add_morph_inputs(df)
    unique_fs = set(df["fs_key"])
    print(f"{len(df)} unique subjects; reading MSN batches for selected FS keys ...",
          flush=True)
    net, nstats, nerrors, batches=load_msn_for_selected(unique_fs)
    msndf = pd.DataFrame([{"fs_key":key,**v} for key,v in net.items()])
    if msndf.empty:
        raise RuntimeError("No selected MSN matrices were matched.")
    if msndf["fs_key"].duplicated().any():
        raise RuntimeError("Duplicate MSN matrix key.")
    # Recomputed MSN descriptors should replace preliminary E0.3 summaries.
    df = df.drop(columns=[c for c in MSN_INPUTS if c in df.columns])
    df=df.merge(msndf, on="fs_key", how="left", validate="many_to_one",
                indicator="msn_join")
    missing_network=int((df["msn_join"]!="both").sum())
    df.drop(columns="msn_join",inplace=True)
    if df["ptid"].duplicated().any():
        raise RuntimeError("Unexpected PTID duplication after merging MSN.")
    groups, long_summary = check_longitudinal(df,long)
    mri_dates = pd.to_datetime(df["study_date"], errors="coerce")
    index_dates = pd.to_datetime(df["index_date"], errors="coerce")
    scan_to_index = (index_dates - mri_dates).dt.days
    timeline = {
        "scan_to_index_days": describe_numbers(scan_to_index),
        "scan_to_index_over_90_days": int((scan_to_index > 90).sum()),
        "scan_to_index_over_180_days": int((scan_to_index > 180).sum()),
        "negative_or_unparseable_scan_to_index": int(
            (scan_to_index.isna() | (scan_to_index < 0)).sum()
        ),
    }

    # Descriptive audit only. No imputation, CU-reference normalization,
    # baseline-specific residualization, model training or feature selection.
    models = {
        "M1_raw_morphology": M1_INPUTS,
        "M2_raw_morphology_and_MSN": M1_INPUTS+MSN_INPUTS,
        "M3_raw_morphology_and_baseline_MMSE": M1_INPUTS+["baseline_MMSE"],
        "M4_raw_morphology_MSN_baseline_MMSE": M1_INPUTS+MSN_INPUTS+["baseline_MMSE"],
        "M3_all_three_cognition_sensitivity": M1_INPUTS+COG_INPUTS,
        "M4_all_three_cognition_sensitivity": M1_INPUTS+MSN_INPUTS+COG_INPUTS,
    }
    # The baseline score must have a validated original clinical visit.
    for score in SCORE_NAMES:
        verified_key = score + "_verified"
        val_col = "baseline_"+score
        if verified_key in df.columns and val_col in df.columns:
            df.loc[~is_yes(df[verified_key]), val_col] = ""
    model_missing = {}
    for label,cols in models.items():
        values = df[cols].apply(pd.to_numeric, errors="coerce")
        mask = values.notna().all(axis=1)
        model_missing[label] = {
            "all_groups":int(mask.sum()),
            "per_group":{
                g:int((mask & (df["diagnosis"]==g)).sum()) for g in GROUPS
            },
            "longitudinal_MCI_baseline_MMSE_and_6m":int((
                mask & (df["diagnosis"]=="MCI") &
                is_yes(df["baseline_MMSE_verified"]) &
                is_yes(df["MMSE_future_6m"])
            ).sum())
        }
    numeric_input = df[M1_INPUTS+MSN_INPUTS].apply(pd.to_numeric,errors="coerce")
    cols_nonfinite = {
        col:int(numeric_input[col].isna().sum())
        for col in numeric_input if numeric_input[col].isna().sum()
    }
    qc, qcstats = prepare_qc(df)

    output_cols = ["ptid","rid","diagnosis","image_id","study_date",
                   "index_date","fs_key","fs_subject_dir",
                   "baseline_MMSE","baseline_ADAS13","baseline_CDRSB",
                   "baseline_MMSE_verified","baseline_ADAS13_verified",
                   "baseline_CDRSB_verified","MMSE_future_6m",
                   "MMSE_first_followup_value","MMSE_first_followup_days_from_index",
                   "etiv","qc_descriptive_robust_max_z",
                   "qc_flag_high_descriptive_outlier"]+M1_INPUTS+MSN_INPUTS
    output_cols=[c for c in output_cols if c in df.columns]
    save_csv(OUT/"candidate_raw_model_inputs_private.csv",df[output_cols])
    save_csv(OUT/"visual_qc_priority_private.csv",qc)
    covariates = read_header_covariates()
    summary={
        "version":"model_readiness_v1",
        "created_utc":datetime.now(timezone.utc).isoformat(),
        "source_counts":{
            "selected_ptids":len(df),
            "baseline_fs_key_reused_by_multiple_patients":int(
                df["fs_key"].duplicated(keep=False).sum()
            ),
            "selected_fs_msn_matrix_matched":len(df)-missing_network,
            "selected_fs_msn_matrix_missing":missing_network,
            "inspected_msn_npz_batches":batches,
            "msn_validation_errors":dict(nerrors),
            "msn_valid_entries":int(nstats["valid_selected_msn"])
        },
        "model_input_intersections":model_missing,
        "longitudinal":long_summary,
        "MRI_to_prediction_index":timeline,
        "per_group":groups,
        "pilot_feature_missing_columns":cols_nonfinite,
        "feature_distributions":{
            "bilateral_entorhinal_thickness":describe_numbers(
                df["morph_bilateral_entorhinal_thickness_mm"]),
            "left_hippocampus_fraction_etiv":describe_numbers(
                df["morph_left_hippocampus_fraction_etiv"]),
            "msn_mean_abs_similarity":describe_numbers(
                df["msn_mean_abs_similarity"]),
            "msn_negative_edge_fraction":describe_numbers(
                df["msn_negative_edge_fraction"]),
            "msn_positive_node_strength_cv":describe_numbers(
                df["msn_positive_node_strength_cv"])
        },
        "qc_priority":qcstats,
        "clinical_header_covariate_candidates":covariates,
        "interpretation_limits":[
            "M1-M4 are provisional feature-availability comparisons, not trained models.",
            "Candidate morphology/ROI features are unscaled raw values, not SuStaIn input Z-scores.",
            "MSN topology descriptors are exploratory; threshold sensitivity and monotonicity are untested.",
            "MSN is built from the same T1 morphology; it is not an independent imaging modality.",
            "Reference CU adjustment, age/sex/site effects, dataset split and feature selection must be performed inside training folds.",
            "No FreeSurfer image-level visual QC or confirmed scan provenance; outliers only prioritize manual QC.",
            "Wide 12/24-month windows reflect current E0.4 conventions, not exact appointment times.",
            "Preclinical AD requires biomarker confirmation; CU/MCI alone does not establish A+.",
        ],
        "elapsed_seconds":round(time.monotonic()-start,2),
    }
    save_json(OUT/"aggregate_summary.json",summary)
    lines=[
        "MODEL READINESS: candidate cohort and morphology/MSN QC (PRE-QC)",
        f"Selected one-baseline PTIDs: {len(df)}",
        f"Matched 68x68 individual MSN: {len(df)-missing_network} "
          f"(missing={missing_network})",
        f"MSN NPZ batches: {batches} validation errors: {dict(nerrors)}",
        f"Reused FS key across selected patients (rows): "
          f"{summary['source_counts']['baseline_fs_key_reused_by_multiple_patients']}",
        "M1-M4 exploratory input availability:"
    ]
    for label,item in model_missing.items():
        lines.append(f"  {label}: {item['all_groups']} "
                     f"{item['per_group']}; MCI baseline+6m={item['longitudinal_MCI_baseline_MMSE_and_6m']}")
    lines.append("Longitudinal per baseline diagnosis:")
    for g,record in groups.items():
        lines.append("  "+g+": "+json.dumps(record,ensure_ascii=False))
    lines += [
        "Longitudinal duplicate dated score rows (must review if >0): "
           +str(long_summary["duplicate_ptid_instrument_visit_date_rows"]),
        "MRI-to-index lag: "+json.dumps(timeline,ensure_ascii=False),
        "Feature missing counts: "+str(cols_nonfinite),
        "MSN negative edge fraction: "+
           str(summary["feature_distributions"]["msn_negative_edge_fraction"]),
        "QC priority list rows: "+str(qcstats["qc_priority_rows"]),
        "Clinical covariate header candidates: "+
           json.dumps(covariates,ensure_ascii=False),
        "No training performed. PRE-QC cohort only.",
        "Wall time seconds: "+str(summary["elapsed_seconds"]),
    ]
    (OUT/"shareable_summary.txt").write_text("\n".join(lines)+"\n",
                                            encoding="utf-8")
    print("\n".join(lines),flush=True)

if __name__=="__main__":
    main()
