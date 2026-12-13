#!/usr/bin/env python3
"""E0.4: provisional one-baseline-per-subject cohort + real cognitive visit audit.

For the authorized SuStaIn AD/MCI research workstation.
Install into scripts/ (not results/). Uses existing local paths and E0.3 outputs.
Does not scan shared MRI trees, rerun FreeSurfer, or train SuStaIn.

Inputs:
  results/data_audit/e0_3_full/fs_clinical_linkage_private.csv
  results/data_audit/e0_3_full/fs_features_wide_private.csv
  data/all.xlsx

Outputs, all private and Git-ignored:
  results/data_audit/e0_4/selected_baseline_private.csv
  results/data_audit/e0_4/eligible_candidates_private.csv
  results/data_audit/e0_4/longitudinal_cognition_private.csv
  results/data_audit/e0_4/followup_by_subject_private.csv
  results/data_audit/e0_4/conflicting_visits_private.csv
  results/data_audit/e0_4/visual_qc_sample_private.csv
  results/data_audit/e0_4/aggregate_summary.json
  results/data_audit/e0_4/shareable_summary.txt

Selection does NOT use follow-up outcomes:
  earliest T1 scan with parseable FS morphology, image-ID candidate evidence,
  identity mapping, and date-window diagnosis plus >=1 baseline cognition.
  Same-scan technical duplicates are deterministically broken by baseline-only
  source/structural evidence, then by FS key.
This is a CANDIDATE selection, NOT finalized medical imaging QC.

Real clinical follow-up scores are rebuilt independently by RID and
source-specific examination date, not by aligned XLSX row number.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from datetime import date, datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import time

ROOT = Path("/icislab/volume2/changxukang/projects/SuStaIn")
LINK = ROOT / "results/data_audit/e0_3_full/fs_clinical_linkage_private.csv"
FEATURES = ROOT / "results/data_audit/e0_3_full/fs_features_wide_private.csv"
XLSX = ROOT / "data/all.xlsx"
OUT = ROOT / "results/data_audit/e0_4"
VERSION = "e0_4_v1.0"
GROUPS = ("CU", "MCI", "Dementia")
SOURCE_LEVELS = {"image_id_path_candidate", "image_id_log_candidate"}
METRICS = {
    "MMSE": ("RID_MMSE", "VISDATE_MMSE", "MMSCORE_MMSE", 0.0, 30.0),
    "ADAS13": ("RID_ADAS", "VISDATE_ADAS", "TOTAL13_ADAS", 0.0, 85.0),
    "CDRSB": ("RID_CDR", "VISDATE_CDR", "CDRSB_CDR", 0.0, 18.0),
}
MRI_THICKNESS_SOFT_RANGE = (0.5, 6.0)
ETIV_SOFT_RANGE = (650000.0, 2500000.0)
SCAN_FIELDS = [
    "ptid", "rid", "image_id", "study_date", "index_date",
    "diagnosis", "diagnosis_date", "diagnosis_source",
    "MMSE", "MMSE_date", "ADAS13", "ADAS13_date", "CDRSB", "CDRSB_date",
    "image_id_other_dates", "source_match_level", "t1_nii_path_count",
    "fs_subject_dir", "fs_key", "feature_extraction_ok",
    "fs_has_norm", "fs_has_aparc_aseg", "fs_has_lh_white",
    "candidate_rows_for_ptid", "distinct_scans_for_ptid",
    "distinct_fs_dirs_for_ptid", "diagnosis_groups_for_ptid",
    "same_scan_diagnosis_disagreement", "candidate_technical_duplicates",
    "feature_soft_qc_flags", "feature_eTIV",
    "MMSE_followup_ge_6m",
]
FOLLOWUP_FIELDS = [
    "ptid", "rid", "diagnosis", "image_id", "study_date", "index_date",
    "baseline_MMSE", "baseline_MMSE_date", "baseline_MMSE_verified",
    "baseline_ADAS13", "baseline_ADAS13_verified",
    "baseline_CDRSB", "baseline_CDRSB_verified",
    "baseline_source_mismatch_count",
    "MMSE_valid_visit_dates", "MMSE_future_6m", "MMSE_12m_window",
    "MMSE_24m_window", "MMSE_first_followup_date",
    "MMSE_first_followup_value", "MMSE_first_followup_delta",
    "MMSE_first_followup_days_from_index",
    "ADAS13_valid_visit_dates", "ADAS13_future_6m",
    "CDRSB_valid_visit_dates", "CDRSB_future_6m",
    "original_E0_2_MMSE_future_flag", "future_flag_disagrees",
]
LONG_FIELDS = [
    "ptid", "rid", "diagnosis", "baseline_image_id", "index_date",
    "instrument", "visit_date", "days_from_index", "value",
    "time_role",
]

def now_utc():
    return datetime.now(timezone.utc).isoformat()

def normalize_rid(value):
    if value is None:
        return None
    try:
        s = str(value).strip()
        if not re.fullmatch(r"\d{1,8}(?:\.0)?", s):
            return None
        n = int(float(s))
        return str(n) if n > 0 else None
    except (TypeError, ValueError):
        return None

def parse_date(value, epoch=None):
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)) and epoch is not None:
        try:
            from openpyxl.utils.datetime import from_excel
            d = from_excel(value, epoch=epoch)
            return d.date() if isinstance(d, datetime) else d
        except (ValueError, OverflowError, TypeError):
            return None
    s = str(value).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y",
                "%Y-%m-%d %H:%M:%S", "%m/%d/%Y %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None

def is_true(value):
    return str(value).strip().lower() in {"1", "yes", "true"}

def number(value):
    if value is None or str(value).strip() == "":
        return None
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (ValueError, TypeError):
        return None

def write_csv(filename, rows, columns):
    tmp = OUT / (filename + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp, OUT / filename)

def write_json(filename, obj):
    path = OUT / filename
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)

def count_people(rows, key="ptid"):
    return len({r.get(key) for r in rows if r.get(key)})

def check_fs_feature_table():
    table = {}
    counts = Counter()
    roi_by_metric = defaultdict(set)
    with FEATURES.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        cols = reader.fieldnames or []
        for col in cols:
            matched = re.fullmatch(
                r"roi__(lh_.+|rh_.+)__(ThickAvg|SurfArea|GrayVol|MeanCurv|GausCurv)", col)
            if matched:
                roi_by_metric[matched.group(2)].add(matched.group(1))
        if any(len(roi_by_metric[k]) != 68 for k in
               ("ThickAvg", "SurfArea", "GrayVol", "MeanCurv", "GausCurv")):
            raise RuntimeError(
                "Expected 68 cortical ROIs x five metrics in E0.3 feature table")
        roi_cols = [c for c in cols if c.startswith("roi__")]
        if len(roi_cols) != 340:
            raise RuntimeError("Expected exactly 340 ROI feature columns")
        thickness_cols = [c for c in roi_cols if c.endswith("__ThickAvg")]
        for rec in reader:
            k = (rec.get("fs_key") or "").strip()
            if not k or k in table:
                counts["blank_or_duplicate_fs_key"] += 1
                continue
            soft_flags = set()
            all_numeric = True
            for col in roi_cols:
                v = number(rec.get(col))
                if v is None:
                    all_numeric = False
                elif col in thickness_cols:
                    if not MRI_THICKNESS_SOFT_RANGE[0] <= v <= MRI_THICKNESS_SOFT_RANGE[1]:
                        soft_flags.add("atypical_roi_thickness")
            etiv = number(rec.get("etiv"))
            if etiv is None:
                soft_flags.add("missing_eTIV")
            elif not ETIV_SOFT_RANGE[0] <= etiv <= ETIV_SOFT_RANGE[1]:
                soft_flags.add("atypical_eTIV")
            if not is_true(rec.get("fs_orig_present")):
                soft_flags.add("missing_fs_orig_mgz")
            net = number(rec.get("msn_mean_abs_similarity"))
            if net is None or net < 0 or net > 1.00001:
                all_numeric = False
            if not all_numeric:
                soft_flags.add("nonfinite_or_missing_roi_or_msn_summary")
                counts["numeric_issue"] += 1
            counts.update(soft_flags)
            table[k] = {
                "fs_dir": rec.get("fs_subject_dir", ""),
                "good_numeric": all_numeric,
                "eTIV": etiv,
                "soft_flags": sorted(soft_flags),
                "mean_abs_msn": net,
            }
    return table, counts

def read_linkage():
    with LINK.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        cols = reader.fieldnames or []
        req = {"ptid", "rid", "image_id", "study_date", "index_date",
               "fs_key", "fs_subject_dir", "diagnosis",
               "feature_extraction_ok", "visit_match_status"}
        missing = req - set(cols)
        if missing:
            raise RuntimeError("Missing E0.3 linkage columns: " + ", ".join(sorted(missing)))
        return list(reader)

def baseline_candidates(linkage, feature_meta):
    eligible, rejected = [], Counter()
    for r in linkage:
        key = (r.get("fs_key") or "").strip()
        meta = feature_meta.get(key)
        reasons = []
        if not is_true(r.get("feature_extraction_ok")) or meta is None:
            reasons.append("feature_extraction_not_successful")
        elif not meta["good_numeric"]:
            reasons.append("feature_numeric_issue")
        elif meta["fs_dir"] != r.get("fs_subject_dir"):
            reasons.append("fs_key_directory_mismatch")
        if r.get("source_match_level") not in SOURCE_LEVELS:
            reasons.append("no_image_id_candidate_match")
        if r.get("visit_match_status") != "date_window_candidate":
            reasons.append("clinical_date_window_not_matched")
        if r.get("diagnosis") not in GROUPS:
            reasons.append("missing_or_unknown_diagnosis")
        if not r.get("ptid") or not r.get("image_id") or not normalize_rid(r.get("rid")):
            reasons.append("missing_identity_or_scan_id")
        d = parse_date(r.get("study_date"))
        idx = parse_date(r.get("index_date"))
        if d is None or idx is None or idx < d:
            reasons.append("invalid_MRI_or_index_date")
        if reasons:
            rejected.update(reasons)
            continue
        obj = {k: r.get(k, "") for k in SCAN_FIELDS}
        obj["rid"] = normalize_rid(r.get("rid"))
        obj["feature_soft_qc_flags"] = "|".join(meta["soft_flags"])
        obj["feature_eTIV"] = meta["eTIV"]
        eligible.append(obj)
    return eligible, rejected

def choose_baselines(eligible):
    by_ptid = defaultdict(list)
    for r in eligible:
        by_ptid[r["ptid"]].append(r)
    rows_selected = []
    conflicts = {
        "ptids_with_multiple_dated_diagnoses": 0,
        "scan_dates_with_conflicting_diagnosis": 0,
        "same_scan_multiple_linkage_rows": 0,
        "same_scan_multiple_distinct_FS_folders": 0,
        "ptids_with_more_than_one_eligible_scan": 0,
    }
    for ptid, rows in sorted(by_ptid.items()):
        labels = {r["diagnosis"] for r in rows}
        if len(labels) > 1:
            conflicts["ptids_with_multiple_dated_diagnoses"] += 1
        distinct_scans = {
            (r["study_date"], r["image_id"]) for r in rows
        }
        if len(distinct_scans) > 1:
            conflicts["ptids_with_more_than_one_eligible_scan"] += 1
        by_scan = defaultdict(list)
        for r in rows:
            by_scan[(r["study_date"], r["image_id"])].append(r)
        # Same T1 identified by date+ID but two disagreeing clinical labels:
        # avoid choosing that scan until the source diagnosis is inspected.
        usable = []
        for _, arr in by_scan.items():
            if len({r["diagnosis"] for r in arr}) > 1:
                conflicts["scan_dates_with_conflicting_diagnosis"] += 1
                continue
            if len(arr) > 1:
                conflicts["same_scan_multiple_linkage_rows"] += 1
            if len({r["fs_key"] for r in arr}) > 1:
                conflicts["same_scan_multiple_distinct_FS_folders"] += 1
            # Rank only by baseline-time evidence, never by future outcomes.
            def fs_rank(rec):
                soft = rec.get("feature_soft_qc_flags", "")
                soft_n = len([x for x in soft.split("|") if x])
                return (
                    soft_n,
                    0 if is_true(rec.get("fs_has_norm")) and
                          is_true(rec.get("fs_has_aparc_aseg")) else 1,
                    0 if number(rec.get("t1_nii_path_count")) and
                          number(rec.get("t1_nii_path_count")) > 0 else 1,
                    rec["fs_key"]
                )
            usable.append(sorted(arr, key=fs_rank)[0])
        if not usable:
            continue
        # Earliest index-qualified T1. Do not use MMSE future availability.
        usable.sort(key=lambda r: (r["study_date"], r["image_id"], r["fs_key"]))
        r = dict(usable[0])
        r["candidate_rows_for_ptid"] = len(rows)
        r["distinct_scans_for_ptid"] = len(distinct_scans)
        r["distinct_fs_dirs_for_ptid"] = len({q["fs_key"] for q in rows})
        r["diagnosis_groups_for_ptid"] = "|".join(sorted(labels))
        r["same_scan_diagnosis_disagreement"] = 0
        r["candidate_technical_duplicates"] = sum(
            len(arr) > 1 for arr in by_scan.values()
        )
        rows_selected.append(r)
    return rows_selected, conflicts

def read_actual_visits(selected, progress_every=3000):
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise RuntimeError("openpyxl required in sustain-audit")
    rids = {r["rid"] for r in selected if r.get("rid")}
    wb = load_workbook(XLSX, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    # Some large exported workbooks have inaccurate dimensions.
    ws.reset_dimensions()
    iterator = ws.iter_rows(values_only=True)
    headers = [str(x).strip() if x is not None else "" for x in next(iterator)]
    indices = {x:i for i,x in enumerate(headers)}
    required = {field for info in METRICS.values() for field in info[:3]}
    missing = required - set(indices)
    if missing:
        wb.close()
        raise RuntimeError("Clinical table missing source fields: " + ", ".join(sorted(missing)))
    values = defaultdict(set)  # (rid, instrument, visit_date) -> distinct valid scores
    stats = Counter()
    for i,row in enumerate(iterator, 1):
        stats["xlsx_rows_read"] += 1
        def get(name):
            j=indices[name]
            return row[j] if j < len(row) else None
        for metric,(ridfield,datefield,valuefield,low,high) in METRICS.items():
            rid = normalize_rid(get(ridfield))
            if rid not in rids:
                continue
            d = parse_date(get(datefield), wb.epoch)
            score = number(get(valuefield))
            if d is None or score is None:
                continue
            if not (low <= score <= high):
                stats["out_of_range_" + metric] += 1
                continue
            values[(rid,metric,d)].add(round(score,6))
        if progress_every and i % progress_every == 0:
            print(f"Clinical table processed {i} rows",flush=True)
    wb.close()
    visits = defaultdict(list)
    conflicts = []
    for (rid,metric,d), vals in sorted(values.items()):
        if len(vals) > 1:
            conflicts.append({
                "rid":rid,"instrument":metric,"visit_date":d.isoformat(),
                "distinct_values": "|".join(str(x) for x in sorted(vals)),
                "reason":"same_day_conflicting_values"
            })
            continue
        visits[(rid,metric)].append((d, next(iter(vals))))
    stats["conflicting_visit_days"] = len(conflicts)
    stats["unique_resolved_visit_records"] = sum(map(len,visits.values()))
    return visits, conflicts, stats

def collect_followups(selected, visits):
    rows, long_rows = [], []
    diff_count = 0
    for r in selected:
        idx = parse_date(r["index_date"])
        if idx is None:
            raise RuntimeError("Unexpected missing index date after selection")
        rid = r["rid"]
        rec = {k:r.get(k) for k in ("ptid","rid","diagnosis","image_id","study_date","index_date")}
        mismatch_count = 0
        for metric in METRICS:
            valids = visits.get((rid,metric), [])
            base_val = number(r.get(metric))
            base_date = parse_date(r.get(metric + "_date"))
            matching = [
                v for d,v in valids if base_date is not None and d == base_date
            ]
            verified = (base_val is not None and len(matching) == 1
                        and abs(matching[0] - base_val) < 0.0001)
            if base_val is not None and not verified:
                mismatch_count += 1
            rec["baseline_" + metric] = base_val if verified else ""
            rec["baseline_" + metric + "_verified"] = int(verified)
            if metric == "MMSE":
                rec["baseline_MMSE_date"] = (base_date.isoformat()
                    if verified else "")
            future = [((d-idx).days,d,v) for d,v in valids
                      if (d-idx).days >= 180]
            rec[metric+"_valid_visit_dates"] = len(valids)
            rec[metric+"_future_6m"] = int(bool(future))
            if metric == "MMSE":
                rec["MMSE_12m_window"] = int(any(180 <= days <= 545
                                                 for days,_,_ in future))
                rec["MMSE_24m_window"] = int(any(550 <= days <= 910
                                                 for days,_,_ in future))
                if future:
                    days,d,v = min(future, key=lambda a:(a[0],a[1]))
                    rec["MMSE_first_followup_date"] = d.isoformat()
                    rec["MMSE_first_followup_value"] = v
                    rec["MMSE_first_followup_days_from_index"] = days
                    rec["MMSE_first_followup_delta"] = (
                        round(v-base_val,4) if verified else "")
            for d,v in valids:
                days=(d-idx).days
                long_rows.append({
                    "ptid":r["ptid"], "rid":rid,
                    "diagnosis":r["diagnosis"],
                    "baseline_image_id":r["image_id"],
                    "index_date":r["index_date"],
                    "instrument":metric,
                    "visit_date":d.isoformat(),
                    "days_from_index":days,
                    "value":v,
                    "time_role":"followup_ge_6m" if days>=180 else (
                        "post_index_under_6m" if days>0 else
                        "at_index" if days==0 else "pre_index")
                })
        rec["baseline_source_mismatch_count"] = mismatch_count
        orig = is_true(r.get("MMSE_followup_ge_6m"))
        new = bool(rec.get("MMSE_future_6m"))
        rec["original_E0_2_MMSE_future_flag"] = int(orig)
        rec["future_flag_disagrees"] = int(orig != new)
        if orig != new:
            diff_count += 1
        rows.append(rec)
    return rows, long_rows, diff_count


def summarize(selected, eligible, rejected, feature_table,
              feature_counter, linkage, baseline_conflicts, follow, long_rows,
              ambiguous, stats, elapsed):
    by_group = {}
    for group in GROUPS:
        subset = [r for r in selected if r["diagnosis"] == group]
        fs_soft = Counter()
        for rec in subset:
            fs_soft.update([x for x in rec.get("feature_soft_qc_flags","").split("|") if x])
        fups = [r for r in follow if r["diagnosis"] == group]
        by_group[group] = {
            "selected_unique_ptids":len(subset),
            "selected_baseline_MMSE":sum(number(r.get("MMSE")) is not None for r in subset),
            "selected_baseline_ADAS13":sum(number(r.get("ADAS13")) is not None for r in subset),
            "selected_baseline_CDRSB":sum(number(r.get("CDRSB")) is not None for r in subset),
            "baseline_MMSE_verified_from_source":sum(
                is_true(r.get("baseline_MMSE_verified")) for r in fups),
            "baseline_MMSE_and_observed_6m_future_MMSE":sum(
                is_true(r.get("baseline_MMSE_verified")) and
                is_true(r.get("MMSE_future_6m")) for r in fups),
            "baseline_MMSE_and_12m_window":sum(
                is_true(r.get("baseline_MMSE_verified")) and
                is_true(r.get("MMSE_12m_window")) for r in fups),
            "baseline_MMSE_and_24m_window":sum(
                is_true(r.get("baseline_MMSE_verified")) and
                is_true(r.get("MMSE_24m_window")) for r in fups),
            "soft_qc_flag_counts_not_exclusions":dict(fs_soft),
        }
    groups_any = defaultdict(set)
    for r in eligible:
        groups_any[r["ptid"]].add(r["diagnosis"])
    out = {
        "version":VERSION,
        "created_utc":now_utc(),
        "elapsed_seconds":round(elapsed,2),
        "source": {
            "linked_candidate_rows":len(linkage),
            "feature_table_unique_fs_keys":len(feature_table),
            "eligible_candidate_rows":len(eligible),
            "eligible_distinct_ptids":count_people(eligible),
            "ineligibility_reasons_not_exclusive":dict(rejected),
            "feature_table_soft_flags":dict(feature_counter)
        },
        "selection": {
            "rule":"earliest qualifying T1 scan per PTID; no future outcome used for selection",
            "selected_subjects":len(selected),
            "selected_groups":by_group,
            "eligible_ptids_with_multiple_diagnosis_groups":
                sum(len(g)>1 for g in groups_any.values()),
            **baseline_conflicts,
        },
        "clinical": {
            "longitudinal_rows_written":len(long_rows),
            "ambiguous_same_day_visits_excluded":len(ambiguous),
            "future_flag_disagreement_with_E0_2":sum(
                is_true(r.get("future_flag_disagrees")) for r in follow),
            "subjects_with_any_baseline_score_mismatch":sum(
                int(r.get("baseline_source_mismatch_count") or 0)>0 for r in follow),
            **dict(stats),
        },
        "warnings":[
            "Provisional one-baseline-per-PTID selection: no MRI visual QC or confirmed scanner/FS input provenance.",
            "FS morphology success does not imply the results are clinically suitable.",
            "Soft FS QC flags are review signals; no arbitrary threshold-based exclusions.",
            "Only patient-specific dated clinical records counted; conflicting same-day values excluded.",
            "ADAS13/MMSE/CDRSB baseline measurements may have different dates; index_date is the latest known baseline input/diagnosis date.",
            "Actual future scores now measured relative to index_date; missing visits and potential informative attrition require later analysis.",
            "ADAS/Cognitive-derived SuStaIn models require explicit separation from independent future outcome evaluation.",
            "No SuStaIn model has been fitted; no final cohort or cross-validation split is declared."
        ]
    }
    return out

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--progress-every",type=int,default=3000,
                    help="Progress interval in Excel rows (0=silent)")
    ap.add_argument("--seed",type=int,default=20261123)
    a=ap.parse_args()
    if not (LINK.is_file() and FEATURES.is_file() and XLSX.is_file()):
        sys.exit("STOP: Missing E0.3 linkage, features or clinical Excel.")
    ck=subprocess.run(["git","check-ignore","-q","--",
                       "results/data_audit/e0_4/selected_baseline_private.csv"],
                      cwd=ROOT,capture_output=True)
    if ck.returncode:
        sys.exit("STOP: E0.4 result folder not excluded from Git.")
    os.umask(0o077)
    OUT.mkdir(parents=True, exist_ok=True)
    start=time.monotonic()

    print("Reading E0.3 FS features and candidate linkage ...",flush=True)
    feature_table,feature_counts=check_fs_feature_table()
    linked=read_linkage()
    eligible,rejected=baseline_candidates(linked,feature_table)
    selected,conflicts=choose_baselines(eligible)
    rid_map = defaultdict(set)
    for r in selected:
        rid_map[r["rid"]].add(r["ptid"])
    duplicated_rids = [rid for rid,pts in rid_map.items() if len(pts)>1]
    if duplicated_rids:
        raise RuntimeError(
            "STOP: selected multiple PTIDs for the same RID; review identity mapping "
            "before joining source-specific clinical visits. Affected RID count: "
            + str(len(duplicated_rids)))
    write_csv("eligible_candidates_private.csv", eligible, SCAN_FIELDS)
    write_csv("selected_baseline_private.csv", selected, SCAN_FIELDS)
    print(f"FS features={len(feature_table)}, eligible rows={len(eligible)}, "
          f"selected subjects={len(selected)}",flush=True)
    print("Reading real source-specific clinical visit dates/values once ...",flush=True)
    visits,ambiguous,stats=read_actual_visits(selected,a.progress_every)
    follow,long_rows,_=collect_followups(selected,visits)
    write_csv("followup_by_subject_private.csv",follow,FOLLOWUP_FIELDS)
    write_csv("longitudinal_cognition_private.csv",long_rows,LONG_FIELDS)
    write_csv("conflicting_visits_private.csv",ambiguous,
              ["rid","instrument","visit_date","distinct_values","reason"])

    rand=random.Random(a.seed)
    qc=[]
    for g in ("MCI","CU"):
        rows=[r for r in selected if r["diagnosis"]==g]
        rand.shuffle(rows)
        qc.extend(rows[:10])
    extras=[r for r in selected if r.get("feature_soft_qc_flags")]
    rand.shuffle(extras)
    seen={r["ptid"] for r in qc}
    qc.extend([r for r in extras if r["ptid"] not in seen][:10])
    write_csv("visual_qc_sample_private.csv",qc,SCAN_FIELDS)
    summary=summarize(selected,eligible,rejected,feature_table,
                      feature_counts,linked,conflicts,follow,long_rows,
                      ambiguous,stats,time.monotonic()-start)
    write_json("aggregate_summary.json",summary)
    lines=[
        "E0.4 PROVISIONAL BASELINES + ACTUAL COGNITIVE VISITS",
        "FS feature records: "+str(len(feature_table)),
        "E0.3 linkage rows: "+str(len(linked)),
        "Eligible pre-QC candidate rows: "+str(len(eligible)),
        "Eligible distinct PTIDs: "+str(count_people(eligible)),
        "Selected earliest baseline per PTID: "+str(len(selected)),
        "Rejected reasons (not mutually exclusive): "+str(dict(rejected)),
        "Multiple diagnosis groups across eligible visits: "+
        str(summary["selection"]["eligible_ptids_with_multiple_diagnosis_groups"]),
        "Same-scan multiple linkage rows: "+
        str(conflicts["same_scan_multiple_linkage_rows"]),
        "Same-scan multiple distinct FS folders: "+
        str(conflicts["same_scan_multiple_distinct_FS_folders"]),
        "Same-scan conflicting diagnosis groups (not selected): "+
        str(conflicts["scan_dates_with_conflicting_diagnosis"]),
        "Actual distinct dated cognitive visit rows: "+str(len(long_rows)),
        "Same-day conflicting scored visits excluded: "+str(len(ambiguous)),
        "E0.2 vs reconstructed 6m MMSE future flag disagreements: "+
        str(summary["clinical"]["future_flag_disagreement_with_E0_2"]),
        "Subjects with baseline score mismatches on original visit dates: "+
        str(summary["clinical"]["subjects_with_any_baseline_score_mismatch"]),
    ]
    for g in GROUPS:
        lines.append(g+": "+json.dumps(
            summary["selection"]["selected_groups"][g],ensure_ascii=False))
    lines += [
        "Soft QC flags are not automatic exclusions.",
        "NOT FINAL: no visual QC, no confirmed FS provenance, no model training.",
        "Wall time seconds: "+str(summary["elapsed_seconds"]),
    ]
    (OUT/"shareable_summary.txt").write_text(
        "\n".join(lines)+"\n",encoding="utf-8")
    print("\n".join(lines),flush=True)

if __name__=="__main__":
    main()
